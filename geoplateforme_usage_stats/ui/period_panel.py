"""Period & temporality panel (section 4): a thin Qt shell around
``core.period_service`` - every rule (presets, fine-step eligibility, grain
resolution) lives in the pure-Python module and is unit-tested there.
"""
from __future__ import annotations

from datetime import datetime, timezone

from qgis.PyQt.QtCore import QDate, QDateTime, QTime, pyqtSignal
from qgis.PyQt.QtWidgets import QCheckBox, QComboBox, QDateTimeEdit, QGridLayout, QGroupBox, QLabel, QPushButton

from ..core import period_service as ps
from ..core.models import PeriodConfig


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

    def __init__(self, parent=None):
        super().__init__("Période et temporalité", parent)
        layout = QGridLayout(self)

        self.preset = QComboBox()
        for key, label in ps.PRESETS:
            self.preset.addItem(label, key)

        self.start = QDateTimeEdit()
        self.end = QDateTimeEdit()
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
        self.run_button.setStyleSheet("font-weight: bold; font-size: 11pt;")
        self.run_button.clicked.connect(self.runRequested.emit)

        layout.addWidget(QLabel("Préréglage"), 0, 0)
        layout.addWidget(self.preset, 0, 1)
        layout.addWidget(QLabel("Début"), 0, 2)
        layout.addWidget(self.start, 0, 3)
        layout.addWidget(QLabel("Fin"), 0, 4)
        layout.addWidget(self.end, 0, 5)
        layout.addWidget(self.details, 1, 0, 1, 4)
        layout.addWidget(QLabel("Regroupement analytique"), 1, 4)
        layout.addWidget(self.grain, 1, 5)
        layout.addWidget(self.run_button, 0, 6, 2, 1)
        layout.addWidget(self.info, 2, 0, 1, 6)

        self.preset.currentIndexChanged.connect(self._apply_preset)
        self.start.dateTimeChanged.connect(self._refresh_info)
        self.end.dateTimeChanged.connect(self._refresh_info)
        self._apply_preset()

    def _apply_preset(self) -> None:
        key = self.preset.currentData()
        if key == "custom":
            self._refresh_info()
            return
        now = datetime.now(timezone.utc)
        start, end = ps.compute_preset_range(key, now)
        self._set_dates(start, end)

    def set_range(self, start: datetime, end: datetime) -> None:
        self.preset.blockSignals(True)
        self.preset.setCurrentIndex(self.preset.findData("custom"))
        self.preset.blockSignals(False)
        self._set_dates(start, end)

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
