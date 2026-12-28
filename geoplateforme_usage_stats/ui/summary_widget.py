"""« Synthèse » dashboard: a few headline figures, one chart per day and
service, the products ranking and the daily reliability check. It only shows
what it is given; queries are launched by the main window."""
from __future__ import annotations

from datetime import datetime, timezone

from qgis.PyQt.QtCore import Qt, pyqtSignal
from qgis.PyQt.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..charts.summary_charts import BAD_COLOR, DayStrip, HorizontalBars, StackedBarChart, service_color
from ..core.formatting import fr_bytes, fr_change, fr_compact, fr_int
from ..core.summary_service import SCOPES, VIEWS, view_label

MAX_PRODUCTS = 8


def _card(title: str = "") -> tuple[QFrame, QVBoxLayout]:
    frame = QFrame()
    frame.setObjectName("card")
    frame.setStyleSheet("QFrame#card { background: palette(base); border: 1px solid palette(mid); border-radius: 8px; }")
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(14, 12, 14, 12)
    if title:
        layout.addWidget(_heading(title))
    return frame, layout


def _heading(text: str) -> QLabel:
    label = QLabel(text)
    label.setStyleSheet("font-weight: bold;")
    return label


class _Kpi:
    def __init__(self, title: str):
        self.frame, layout = _card()
        self.title = QLabel(title)
        self.value = QLabel("—")
        self.value.setStyleSheet("font-size: 24pt; font-weight: bold;")
        self.note = QLabel()
        self.note.setWordWrap(True)
        for widget in (self.title, self.value, self.note):
            layout.addWidget(widget)
        layout.addStretch()

    def set(self, value: str, note: str = "", title: str = "") -> None:
        self.value.setText(value)
        self.note.setText(note)
        if title:
            self.title.setText(title)


class SummaryWidget(QScrollArea):
    viewRequested = pyqtSignal(str, int)  # view key, offset from the current period
    otherPeriodRequested = pyqtSignal()
    exportRequested = pyqtSignal()
    scopeRequested = pyqtSignal(str)  # "producer" or "consumer"

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self._summary = None
        self._volume = False
        self._view = None
        self._offset = -1

        host = QWidget()
        self.setWidget(host)
        root = QVBoxLayout(host)
        root.setSpacing(10)

        title_row = QHBoxLayout()
        self.title = QLabel("Synthèse")
        self.title.setStyleSheet("font-size: 15pt; font-weight: bold;")
        title_row.addWidget(self.title, 1)
        self.export_button = QPushButton("Exporter les résultats (XLSX)")
        self.export_button.clicked.connect(self.exportRequested.emit)
        title_row.addWidget(self.export_button)
        root.addLayout(title_row)

        scope_row = QHBoxLayout()
        self.scope_buttons = {}
        for key, label in SCOPES:
            button = QPushButton(label)
            button.setCheckable(True)
            button.setVisible(False)
            button.clicked.connect(lambda _checked, scope=key: self.scopeRequested.emit(scope))
            self.scope_buttons[key] = button
            scope_row.addWidget(button)
        scope_row.addStretch()
        root.addLayout(scope_row)

        period_row = QHBoxLayout()
        self.view_buttons = {}
        for key, label in VIEWS:
            button = QPushButton(label)
            button.setCheckable(True)
            button.clicked.connect(lambda _checked, view=key: self.viewRequested.emit(view, -1))
            self.view_buttons[key] = button
            period_row.addWidget(button)
        self.previous_button = QPushButton("◀")
        self.previous_button.setToolTip("Période précédente")
        self.previous_button.clicked.connect(lambda: self._step(-1))
        self.next_button = QPushButton("▶")
        self.next_button.setToolTip("Période suivante")
        self.next_button.clicked.connect(lambda: self._step(1))
        self.period_label = QLabel()
        period_row.addWidget(self.previous_button)
        period_row.addWidget(self.period_label)
        period_row.addWidget(self.next_button)
        period_row.addStretch()
        other = QPushButton("Autre période…")
        other.clicked.connect(self.otherPeriodRequested.emit)
        period_row.addWidget(other)
        root.addLayout(period_row)

        self.placeholder = QLabel(
            "Ajoutez des objets dans Consommateur ou Producteur, puis choisissez Semaine, Mois, "
            "Trimestre ou Année, ou « Interroger la sélection »."
        )
        self.placeholder.setWordWrap(True)
        root.addWidget(self.placeholder)

        self.content = QWidget()
        content = QVBoxLayout(self.content)
        content.setContentsMargins(0, 0, 0, 0)
        content.setSpacing(10)
        root.addWidget(self.content)
        root.addStretch()

        self.banner = QLabel()
        self.banner.setWordWrap(True)
        self.banner.setStyleSheet(f"border: 1px solid {BAD_COLOR}; border-radius: 6px; padding: 8px;")
        content.addWidget(self.banner)

        kpis = QHBoxLayout()
        self.kpi_hits = _Kpi("Requêtes")
        self.kpi_volume = _Kpi("Volume transféré")
        self.kpi_average = _Kpi("Moyenne par jour")
        self.kpi_share = _Kpi("Rattaché à une offre")
        for kpi in (self.kpi_hits, self.kpi_volume, self.kpi_average, self.kpi_share):
            kpis.addWidget(kpi.frame, 1)
        content.addLayout(kpis)

        middle = QHBoxLayout()
        chart_card, chart_layout = _card()
        header = QHBoxLayout()
        self.chart_title = _heading("")
        header.addWidget(self.chart_title, 1)
        self.metric_button = QPushButton()
        self.metric_button.clicked.connect(self._toggle_metric)
        self.table_button = QPushButton("Voir le tableau")
        self.table_button.clicked.connect(self._toggle_table)
        header.addWidget(self.metric_button)
        header.addWidget(self.table_button)
        chart_layout.addLayout(header)
        self.legend = QLabel()
        chart_layout.addWidget(self.legend)
        self.stack = QStackedWidget()
        self.chart = StackedBarChart()
        self.table = QTableWidget()
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.stack.addWidget(self.chart)
        self.stack.addWidget(self.table)
        self.stack.setMinimumHeight(270)
        chart_layout.addWidget(self.stack)
        middle.addWidget(chart_card, 3)
        product_card, product_layout = _card()
        self.product_title = _heading("")
        product_layout.addWidget(self.product_title)
        self.products = HorizontalBars()
        product_layout.addWidget(self.products)
        product_layout.addStretch()
        product_card.setMinimumWidth(260)
        middle.addWidget(product_card, 1)
        content.addLayout(middle)

        self.reliability_card, reliability_layout = _card("Contrôle de fiabilité : agrégats journaliers par offre")
        reliability_layout.addWidget(QLabel("✓ cohérent avec les données de 5 minutes · ✕ écart de plus de 1 % · – pas vérifiable (survolez la case)"))
        self.strip = DayStrip()
        reliability_layout.addWidget(self.strip)
        content.addWidget(self.reliability_card)

        self.footnote = QLabel()
        self.footnote.setWordWrap(True)
        content.addWidget(self.footnote)
        self.content.setVisible(False)
        self._refresh_period_controls("")

    # -- period controls ---------------------------------------------------
    def _step(self, direction: int) -> None:
        if self._view:
            self.viewRequested.emit(self._view, min(0, self._offset + direction))

    def _refresh_period_controls(self, custom_label: str) -> None:
        for key, button in self.view_buttons.items():
            button.setChecked(key == self._view)
        self.previous_button.setEnabled(bool(self._view))
        self.next_button.setEnabled(bool(self._view) and self._offset < 0)
        self.period_label.setText(
            view_label(self._view, self._offset, datetime.now(timezone.utc)) if self._view else custom_label
        )

    # -- content -----------------------------------------------------------
    def set_scopes(self, available: list, current: str) -> None:
        """The choice is only offered when both kinds of objects were queried."""
        for key, button in self.scope_buttons.items():
            button.setVisible(len(available) > 1 and key in available)
            button.setChecked(key == current)

    def set_summary(self, summary, period, view=None, offset: int = -1) -> None:
        self._summary, self._view, self._offset = summary, view, offset
        start, end = period.requested_start[:10], period.requested_end[:10]
        self._refresh_period_controls(f"du {start[8:10]}/{start[5:7]}/{start[:4]} au {end[8:10]}/{end[5:7]}/{end[:4]}")
        self.placeholder.setVisible(False)
        self.content.setVisible(True)
        self.title.setText(summary.title)

        self.banner.setVisible(bool(summary.warning))
        self.banner.setText("⚠ " + summary.warning)

        def compared(current, previous):
            change = fr_change(current, previous)
            if change:
                return f"{change} par rapport à la période précédente"
            return summary.comparison_note or "pas de période précédente comparable"

        self.kpi_hits.set(fr_compact(summary.hits), compared(summary.hits, summary.previous_hits))
        self.kpi_volume.set(fr_bytes(summary.data_transfer),
                            compared(summary.data_transfer, summary.previous_data_transfer))
        self.kpi_average.set(fr_int(summary.average_hits), "requêtes")
        if summary.share is not None:
            percent = f"{100 * summary.share:.0f} %"
            self.kpi_share.set(percent, "des requêtes de la communauté", summary.share_label)
        else:
            self.kpi_share.set(str(summary.object_count), summary.level_label.lower(), "Objets analysés")

        errors = f" · {summary.errors_count} objet(s) en erreur, non comptés" if summary.errors_count else ""
        self.footnote.setText(
            f"Calculé sur : {summary.level_label} ({summary.object_count} objet(s)){errors}. "
            "Périodes et journées en temps universel."
        )
        self.reliability_card.setVisible(bool(summary.reliability))
        self.strip.set_data(summary.reliability)
        self._draw()

    def clear(self) -> None:
        self._summary = None
        self.content.setVisible(False)
        self.placeholder.setVisible(True)

    def _toggle_metric(self) -> None:
        self._volume = not self._volume
        self._draw()

    def _toggle_table(self) -> None:
        show_table = self.stack.currentWidget() is self.chart
        self.stack.setCurrentWidget(self.table if show_table else self.chart)
        self.table_button.setText("Voir le graphique" if show_table else "Voir le tableau")

    def _draw(self) -> None:
        summary = self._summary
        if summary is None:
            return
        formatter = fr_bytes if self._volume else fr_int
        unit = {"day": "jour", "week": "semaine", "month": "mois"}[summary.grain]
        self.chart_title.setText(f"{'Volume transféré' if self._volume else 'Requêtes'} par {unit} et par service")
        self.metric_button.setText("Voir les requêtes" if self._volume else "Voir le volume")
        series = [(name, volume if self._volume else hits) for name, hits, volume in summary.series]
        self.chart.set_data(summary.buckets, series, formatter)
        self.legend.setText("&nbsp;&nbsp;&nbsp;".join(
            f'<span style="color:{service_color(name).name()}">■</span> {name}' for name, _ in series
        ))

        self.table.clear()
        self.table.setColumnCount(len(series) + 2)
        self.table.setHorizontalHeaderLabels(["Période"] + [name for name, _ in series] + ["Total"])
        self.table.setRowCount(len(summary.buckets))
        for row, key in enumerate(summary.buckets):
            values = [key] + [formatter(v[row]) for _, v in series] + [formatter(sum(v[row] for _, v in series))]
            for column, text in enumerate(values):
                item = QTableWidgetItem(text)
                if column:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self.table.setItem(row, column, item)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)

        by_volume = 2 if self._volume else 1
        rows = sorted(summary.products, key=lambda r: -r[by_volume])
        shown = [(r[0], r[by_volume], formatter(r[by_volume])) for r in rows[:MAX_PRODUCTS]]
        if len(rows) > MAX_PRODUCTS:
            rest = sum(r[by_volume] for r in rows[MAX_PRODUCTS:])
            shown.append((f"Autres ({len(rows) - MAX_PRODUCTS})", rest, formatter(rest)))
        self.product_title.setText("Volume par produit" if self._volume else "Requêtes par produit")
        self.products.set_data(shown)
