"""Saved configurations: the tab listing them, one « Lancer » per line, and the
bar telling, above the period, which one the selection comes from."""
from __future__ import annotations

from datetime import datetime, timezone

from qgis.core import QgsApplication
from qgis.PyQt.QtCore import Qt, pyqtSignal
from qgis.PyQt.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QScrollArea,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ..core import saved_config

# The action a screen is made for. Palette colours follow the theme of QGIS.
PRIMARY = (
    "QPushButton { background: palette(highlight); color: palette(highlighted-text); border: none;"
    " border-radius: 4px; padding: 6px 16px; font-weight: bold; }"
    "QPushButton:disabled { background: palette(mid); }"
)


def _plain(text: str) -> QLabel:
    """Names and labels come from files and from the platform: never markup."""
    label = QLabel(text)
    label.setTextFormat(Qt.TextFormat.PlainText)
    return label


class _Details(QWidget):
    """The unfolded part of a card: settings, then what is queried."""

    def __init__(self, config):
        super().__init__()
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 8, 0, 0)

        settings = QGridLayout()
        settings.setHorizontalSpacing(16)
        for line, (name, value) in enumerate(
                saved_config.described_settings(config, datetime.now(timezone.utc))):
            settings.addWidget(self._head(name), line, 0, Qt.AlignmentFlag.AlignTop)
            settings.addWidget(self._cell(value), line, 1)
        settings.setColumnStretch(1, 1)
        root.addLayout(settings)

        table = QGridLayout()
        table.setContentsMargins(0, 8, 0, 0)
        table.setHorizontalSpacing(16)
        table.setVerticalSpacing(4)
        self.rows = saved_config.described_objects(config)
        for column, title in enumerate(("Nature", "Nom", "Service", "Données concernées")):
            table.addWidget(self._head(title), 0, column)
        for line, values in enumerate(self.rows, start=1):
            for column, value in enumerate(values):
                table.addWidget(self._cell(value), line, column, Qt.AlignmentFlag.AlignTop)
        for column, stretch in enumerate((0, 2, 1, 4)):
            table.setColumnStretch(column, stretch)
        root.addLayout(table)

    @staticmethod
    def _head(text: str) -> QLabel:
        label = _plain(text)
        font = label.font()
        font.setBold(True)
        label.setFont(font)
        return label

    @staticmethod
    def _cell(text: str) -> QLabel:
        label = _plain(text)
        label.setWordWrap(True)
        label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        return label


class _Row(QFrame):
    """One configuration: what it is, then what can be done with it."""

    def __init__(self, config, tab: "ConfigTab"):
        super().__init__()
        self.name = config.name
        self._tab = tab
        self.setObjectName("configRow")
        self.setStyleSheet("#configRow { border: 1px solid palette(mid); border-radius: 6px; }")
        card = QVBoxLayout(self)
        card.setContentsMargins(14, 10, 14, 10)
        row = QHBoxLayout()
        card.addLayout(row)
        self._config = config
        self.details = None  # built when first unfolded

        self.btn_unfold = QToolButton()
        self.btn_unfold.setAutoRaise(True)
        self.btn_unfold.setArrowType(Qt.ArrowType.RightArrow)
        self.btn_unfold.setToolTip("Afficher les services et les données concernés")
        self.btn_unfold.clicked.connect(self.toggle)
        row.addWidget(self.btn_unfold, 0, Qt.AlignmentFlag.AlignVCenter)

        text = QVBoxLayout()
        self.title = _plain(config.name)
        font = self.title.font()
        font.setBold(True)
        font.setPointSizeF(font.pointSizeF() + 1)
        self.title.setFont(font)
        self.summary = _plain(saved_config.summary_text(config))
        self.summary.setWordWrap(True)
        for label in (self.title, self.summary):
            text.addWidget(label)
        row.addLayout(text, 1)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        self.btn_run = QPushButton("Lancer")
        self.btn_run.setIcon(QgsApplication.getThemeIcon("/mActionStart.svg"))
        self.btn_run.setStyleSheet(PRIMARY)
        self.btn_run.setToolTip("Recharge tous les paramètres et interroge la plateforme.")
        self.btn_run.clicked.connect(lambda: tab.runRequested.emit(self.name))
        self.btn_edit = QPushButton("Modifier")
        self.btn_edit.setToolTip("Recharge tous les paramètres sans interroger, pour les ajuster.")
        self.btn_edit.clicked.connect(lambda: tab.editRequested.emit(self.name))

        self.btn_more = QToolButton()
        self.btn_more.setText("⋯")
        self.btn_more.setToolTip("Exporter, renommer, dupliquer, supprimer")
        self.btn_more.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.btn_more.setStyleSheet("QToolButton { padding: 4px 10px; } QToolButton::menu-indicator { image: none; }")
        menu = QMenu(self.btn_more)
        self.actions_by_key = {}
        for key, label, signal in (
            ("export", "Exporter le fichier à partager…", tab.exportRequested),
            ("model", "Exporter en modèle Processing (.model3)…", tab.modelRequested),
            (None, "", None),
            ("rename", "Renommer…", tab.renameRequested),
            ("duplicate", "Dupliquer", tab.duplicateRequested),
            ("delete", "Supprimer…", tab.deleteRequested),
        ):
            if key is None:
                menu.addSeparator()
                continue
            action = menu.addAction(label)
            action.triggered.connect(lambda _checked=False, s=signal: s.emit(self.name))
            self.actions_by_key[key] = action
        self.btn_more.setMenu(menu)

        for button in (self.btn_run, self.btn_edit, self.btn_more):
            row.addWidget(button, 0, Qt.AlignmentFlag.AlignVCenter)

    def unfolded(self) -> bool:
        return self.details is not None and not self.details.isHidden()

    def toggle(self) -> None:
        if self.details is None:
            self.details = _Details(self._config)
            self.details.setCursor(Qt.CursorShape.ArrowCursor)
            self.layout().addWidget(self.details)
            self.details.setVisible(True)  # at once: the arrow below depends on it
        else:
            self.details.setVisible(self.details.isHidden())
        self.btn_unfold.setArrowType(Qt.ArrowType.DownArrow if self.unfolded() else Qt.ArrowType.RightArrow)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 - Qt name
        if event.button() == Qt.MouseButton.LeftButton:
            self.toggle()


class ConfigTab(QWidget):
    runRequested = pyqtSignal(str)
    editRequested = pyqtSignal(str)
    exportRequested = pyqtSignal(str)
    modelRequested = pyqtSignal(str)
    renameRequested = pyqtSignal(str)
    duplicateRequested = pyqtSignal(str)
    deleteRequested = pyqtSignal(str)
    importRequested = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.rows: dict = {}
        self._busy = False
        root = QVBoxLayout(self)

        head = QHBoxLayout()
        head.addStretch()
        self.btn_import = QPushButton("Importer un fichier…")
        self.btn_import.setIcon(QgsApplication.getThemeIcon("/mActionFileOpen.svg"))
        self.btn_import.setToolTip("Ajoute une configuration reçue sous forme de fichier.")
        self.btn_import.clicked.connect(lambda: self.importRequested.emit())
        head.addWidget(self.btn_import)
        root.addLayout(head)

        self.empty = QLabel(
            "Aucune configuration enregistrée.\n\n"
            "Choisissez des objets dans « Consommateur » ou « Producteur », réglez la période, puis "
            "« Enregistrer la configuration » sous la sélection.\n"
            "Vous pouvez aussi importer un fichier reçu."
        )
        self.empty.setWordWrap(True)
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        root.addWidget(self.empty, 1)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        content = QWidget()
        self._list = QVBoxLayout(content)
        self._list.setContentsMargins(0, 0, 0, 0)
        self._list.addStretch()
        self.scroll.setWidget(content)
        root.addWidget(self.scroll, 1)

    def refresh(self, configs: list) -> None:
        unfolded = {name for name, row in self.rows.items() if row.unfolded()}
        for row in self.rows.values():
            self._list.removeWidget(row)
            row.hide()
            row.deleteLater()
        self.rows = {}
        for config in configs:
            row = _Row(config, self)
            self._list.insertWidget(self._list.count() - 1, row)
            self.rows[config.name] = row
            if config.name in unfolded:
                row.toggle()
        self.empty.setVisible(not configs)
        self.scroll.setVisible(bool(configs))
        self.set_busy(self._busy)

    def set_busy(self, busy: bool) -> None:
        self._busy = busy
        self.btn_import.setEnabled(not busy)
        for row in self.rows.values():
            for button in (row.btn_run, row.btn_edit, row.btn_more):
                button.setEnabled(not busy)


class ConfigBar(QFrame):
    """``show_state("")`` for a selection that was never saved."""

    saveRequested = pyqtSignal()  # under a new name
    updateRequested = pyqtSignal()  # over the loaded configuration

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("configBar")
        self.setStyleSheet("#configBar { background: palette(alternate-base); border-radius: 6px; }")
        row = QHBoxLayout(self)
        row.setContentsMargins(10, 4, 4, 4)
        self.title = QLabel()
        self.title.setTextFormat(Qt.TextFormat.PlainText)
        row.addWidget(self.title)
        self.modified = QLabel("·  modifiée")
        self.modified.setStyleSheet("color: #c26a00; font-weight: bold;")
        row.addWidget(self.modified)
        row.addStretch()
        self.btn_update = QPushButton("Mettre à jour")
        self.btn_update.setToolTip("Remplace la configuration par la sélection et la période actuelles.")
        self.btn_update.clicked.connect(lambda: self.updateRequested.emit())
        self.btn_save = QPushButton()
        self.btn_save.clicked.connect(lambda: self.saveRequested.emit())
        row.addWidget(self.btn_update)
        row.addWidget(self.btn_save)
        self.show_state("")

    def show_state(self, name: str, modified: bool = False, has_selection: bool = True) -> None:
        self.title.setText(f"Configuration : {name}" if name else "Sélection non enregistrée")
        self.modified.setVisible(bool(name) and modified)
        self.btn_update.setVisible(bool(name) and modified)
        self.btn_update.setEnabled(has_selection)
        self.btn_save.setText("Enregistrer sous…" if name else "Enregistrer la configuration…")
