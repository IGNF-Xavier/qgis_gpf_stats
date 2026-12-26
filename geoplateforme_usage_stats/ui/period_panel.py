"""Period & temporality panel (section 4): a thin Qt shell around
``core.period_service`` - every rule (presets, fine-step eligibility, grain
resolution) lives in the pure-Python module and is unit-tested there.
"""
from __future__ import annotations

from datetime import datetime, timezone

from qgis.PyQt.QtCore import QDate, QDateTime, QTime, pyqtSignal
from qgis.PyQt.QtWidgets import (
    QCheckBox, QComboBox, QDateTimeEdit, QGridLayout, QGroupBox, QHBoxLayout, QLabel, QPushButton,
)

from ..core import automation
from ..core import period_service as ps
from ..core.models import PeriodConfig
from .config_tab import PRIMARY

# The periods of the algorithms, in the order one looks for them.
PERIOD_GROUPS = (
    ("last7", "last30", "last12months"),
    ("current_week", "current_month", "current_quarter", "current_year"),
    ("last_week", "last_month", "last_quarter", "last_year"),
    ("custom",),
)


def _qdatetime_to_datetime(value: QDateTime) -> datetime:
    """The widgets show universal time: only their date and clock are read."""
    date, time = value.date(), value.time()
    return datetime(date.year(), date.month(), date.day(), time.hour(), time.minute(), time.second(),
                    time.msec() * 1000, tzinfo=timezone.utc)


def _datetime_to_qdatetime(value: datetime) -> QDateTime:
    value = value.astimezone(timezone.utc)
    return QDateTime(QDate(value.year, value.month, value.day),
                     QTime(value.hour, value.minute, value.second, value.microsecond // 1000))


class PeriodPanel(QGroupBox):
    runRequested = pyqtSignal()
    changed = pyqtSignal()  # period, dates or options

    def __init__(self, parent=None):
        super().__init__("Période et temporalité", parent)
        layout = QGridLayout(self)

        self.preset = QComboBox()
        labels = dict(automation.PERIODS)
        for group in PERIOD_GROUPS:
            if self.preset.count():
                self.preset.insertSeparator(self.preset.count())
            for key in group:
                self.preset.addItem(labels[key], key)

        self.start = QDateTimeEdit()
        self.end = QDateTimeEdit()
        for column in (3, 5):
            layout.setColumnStretch(column, 1)  # the spare width goes to the dates
        for widget in (self.start, self.end):
            widget.setCalendarPopup(True)
            widget.setDisplayFormat("yyyy-MM-dd HH:mm")

        self.details = QCheckBox("Demander les détails temporels")
        self.details.setChecked(True)

        self.grain = QComboBox()
        for key, label in ps.GRAIN_CHOICES:
            self.grain.addItem(label, key)

        self.info = QLabel()
        self.info.setWordWrap(True)

        # The primary call-to-action of the whole window: large and right next
        # to the period fields it depends on, instead of buried in a separate
        # row further down.
        self.run_button = QPushButton("Interroger la sélection")
        self.run_button.setMinimumHeight(56)
        self.run_button.setStyleSheet(PRIMARY + "QPushButton { font-size: 11pt; }")
        self.run_button.clicked.connect(self.runRequested.emit)

        layout.addWidget(QLabel("Préréglage"), 0, 0)
        layout.addWidget(self.preset, 0, 1)
        layout.addWidget(QLabel("Début"), 0, 2)
        layout.addWidget(self.start, 0, 3)
        layout.addWidget(QLabel("Fin"), 0, 4)
        layout.addWidget(self.end, 0, 5)
        options = QHBoxLayout()  # its own row: in the grid, its long label would widen « Fin »
        options.addWidget(self.details)
        options.addStretch()
        options.addWidget(QLabel("Regroupement analytique"))
        options.addWidget(self.grain)
        layout.addLayout(options, 1, 0, 1, 6)
        layout.addWidget(self.run_button, 0, 6, 2, 1)
        layout.addWidget(self.info, 2, 0, 1, 6)

        self.preset.currentIndexChanged.connect(self._apply_preset)
        self.start.dateTimeChanged.connect(self._dates_edited)
        self.end.dateTimeChanged.connect(self._dates_edited)
        self.details.toggled.connect(lambda _on: self.changed.emit())
        self.grain.currentIndexChanged.connect(lambda _index: self.changed.emit())
        self._apply_preset()

    def _apply_preset(self) -> None:
        key = self.preset.currentData()
        if key == "custom":
            self._refresh_info()
        else:
            self._set_dates(*automation.period_range(key, datetime.now(timezone.utc)))
        self.changed.emit()

    def _dates_edited(self) -> None:
        """Typed dates are no longer « the last 7 days »: saying so keeps them
        when the query is saved."""
        self.preset.blockSignals(True)
        self.preset.setCurrentIndex(self.preset.findData("custom"))
        self.preset.blockSignals(False)
        self._refresh_info()
        self.changed.emit()

    def set_preset(self, key: str) -> None:
        self.preset.blockSignals(True)
        self.preset.setCurrentIndex(self.preset.findData(key))
        self.preset.blockSignals(False)
        self._apply_preset()  # relative to now, even when the period was already shown

    def dates(self) -> tuple[datetime, datetime]:
        return _qdatetime_to_datetime(self.start.dateTime()), _qdatetime_to_datetime(self.end.dateTime())

    def set_options(self, details: bool, grain: str) -> None:
        self.details.setChecked(details)
        self.grain.setCurrentIndex(max(self.grain.findData(grain), 0))

    def set_range(self, start: datetime, end: datetime) -> None:
        self.preset.blockSignals(True)
        self.preset.setCurrentIndex(self.preset.findData("custom"))
        self.preset.blockSignals(False)
        self._set_dates(start, end)
        self.changed.emit()

    def _set_dates(self, start: datetime, end: datetime) -> None:
        self.start.blockSignals(True)
        self.end.blockSignals(True)
        self.start.setDateTime(_datetime_to_qdatetime(start))
        self.end.setDateTime(_datetime_to_qdatetime(end))
        self.start.blockSignals(False)
        self.end.blockSignals(False)
        self._refresh_info()

    def _refresh_info(self) -> None:
        start = _qdatetime_to_datetime(self.start.dateTime())
        end = _qdatetime_to_datetime(self.end.dateTime())
        duration = ps.duration_days(start, end)
        step = (
            "au pas de 5 minutes"
            if ps.has_fine_step(start)
            else "à un point par jour. Pour un total sur cette période, préférez les endpoints ou la communauté"
        )
        message = f"Période demandée : {duration} jour(s). L'API fournit le détail {step}."
        self.info.setText(message)

    def build_config(self) -> PeriodConfig:
        start = _qdatetime_to_datetime(self.start.dateTime())
        end = _qdatetime_to_datetime(self.end.dateTime())
        return ps.build_period_config(
            preset=self.preset.currentData(),
            start=start,
            end=end,
            details_requested=self.details.isChecked(),
            grain_choice=self.grain.currentData(),
        )
