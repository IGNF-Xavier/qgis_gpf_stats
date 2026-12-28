"""Charts of the « Synthèse » dashboard, painted with QPainter only so that
they work on any stock QGIS (Qt 5 and Qt 6). Text and surfaces follow the
QGIS theme; details come as tooltips."""
from __future__ import annotations

import math

from qgis.PyQt.QtCore import QPoint, QRectF, Qt
from qgis.PyQt.QtGui import QColor, QPainter, QPalette
from qgis.PyQt.QtWidgets import QSizePolicy, QToolTip, QWidget

from ..core.formatting import fr_int

SERVICE_COLORS = {
    "WMS vecteur": "#257de0", "WFS": "#f47230", "Téléchargement": "#00b894",
    "WMTS / TMS": "#f2a600", "WMS raster": "#ee7fac", "Tous services": "#257de0", "Autres": "#8a8a8a",
}
GOOD_COLOR = "#0a8a1f"
BAD_COLOR = "#dc3c3d"
UNKNOWN_COLOR = "#8a8a8a"


def service_color(name: str) -> QColor:
    return QColor(SERVICE_COLORS.get(name, SERVICE_COLORS["Autres"]))


class _Chart(QWidget):
    """Hover support: subclasses fill ``self._hits`` with (rect, tooltip)."""

    def __init__(self, height: int, parent=None):
        super().__init__(parent)
        self._hits: list = []
        self.setMouseTracking(True)
        self.setMinimumHeight(height)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def mouseMoveEvent(self, event) -> None:
        position = event.position() if hasattr(event, "position") else event.localPos()
        for rect, text in self._hits:
            if rect.contains(position):
                QToolTip.showText(self.mapToGlobal(QPoint(int(position.x()), int(position.y()))), text, self)
                return
        QToolTip.hideText()

    def _text_color(self) -> QColor:
        return self.palette().color(QPalette.ColorRole.Text)

    def _faint_color(self) -> QColor:
        color = QColor(self._text_color())
        color.setAlpha(40)
        return color


def _nice_maximum(value: float) -> float:
    if value <= 0:
        return 1.0
    magnitude = 10 ** (len(str(int(value))) - 1)
    for step in (1, 1.2, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10):
        if value <= step * magnitude:
            return step * magnitude
    return value


class StackedBarChart(_Chart):
    def __init__(self, parent=None):
        super().__init__(260, parent)
        self._labels: list = []
        self._series: list = []  # (name, values)
        self._format = fr_int

    def set_data(self, labels: list, series: list, formatter) -> None:
        self._labels, self._series, self._format = labels, series, formatter
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        self._hits = []
        if not self._labels or not self._series:
            painter.setPen(self._text_color())
            painter.drawText(QRectF(self.rect()), Qt.AlignmentFlag.AlignCenter, "Aucun détail temporel à afficher.")
            return
        totals = [sum(values[i] for _, values in self._series) for i in range(len(self._labels))]
        maximum = _nice_maximum(max(totals))
        metrics = painter.fontMetrics()
        ticks = [(maximum, self._format(maximum)), (maximum / 2, self._format(maximum / 2)), (0, "0")]
        left = max(metrics.horizontalAdvance(text) for _, text in ticks) + 10
        top, bottom = 10.0, self.height() - metrics.height() - 8.0
        width = max(1.0, self.width() - left - 4.0)
        for value, text in ticks:
            y = bottom - (bottom - top) * value / maximum
            painter.setPen(self._faint_color())
            painter.drawLine(int(left), int(y), int(left + width), int(y))
            painter.setPen(self._text_color())
            painter.drawText(QRectF(0, y - metrics.height() / 2, left - 6, metrics.height()),
                             Qt.AlignmentFlag.AlignRight, text)
        slot = width / len(self._labels)
        bar = max(1.0, min(48.0, slot - (4.0 if slot > 8 else 1.0)))
        painter.setPen(Qt.PenStyle.NoPen)
        for i, label in enumerate(self._labels):
            x = left + i * slot + (slot - bar) / 2
            y = bottom
            for name, values in self._series:
                height = (bottom - top) * values[i] / maximum
                if height <= 0:
                    continue
                painter.fillRect(QRectF(x, y - height, bar, height), service_color(name))
                y -= height
                if height > 4:  # surface gap between stacked fills
                    painter.fillRect(QRectF(x, y, bar, 1.5), self.palette().color(QPalette.ColorRole.Base))
            detail = "\n".join(f"{name} : {self._format(values[i])}" for name, values in self._series)
            self._hits.append((QRectF(left + i * slot, top, slot, bottom - top),
                               f"{label}\nTotal : {self._format(totals[i])}\n{detail}"))
        painter.setPen(self._text_color())
        step = max(1, int(len(self._labels) * (metrics.horizontalAdvance("00/00") + 16) / width) + 1)
        for i in range(0, len(self._labels), step):
            center = left + i * slot + slot / 2
            painter.drawText(QRectF(center - 40, bottom + 4, 80, metrics.height()),
                             Qt.AlignmentFlag.AlignHCenter, _short_label(self._labels[i]))


def _short_label(key: str) -> str:
    if len(key) == 10:  # 2026-12-24
        return f"{key[8:10]}/{key[5:7]}"
    if "-S" in key:
        return "S" + key.split("-S")[1]
    if len(key) == 7:  # 2026-12
        return f"{key[5:7]}/{key[2:4]}"
    return key


class HorizontalBars(_Chart):
    """Label and value above each bar, so long names are never cut off."""

    ROW = 38

    def __init__(self, parent=None):
        super().__init__(60, parent)
        self._rows: list = []  # (label, value, value text)

    def set_data(self, rows: list) -> None:
        self._rows = rows
        self.setMinimumHeight(max(60, self.ROW * len(rows)))
        self.updateGeometry()
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        self._hits = []
        metrics = painter.fontMetrics()
        if not self._rows:
            painter.setPen(self._text_color())
            painter.drawText(QRectF(self.rect()), Qt.AlignmentFlag.AlignCenter, "Aucun usage.")
            return
        top_value = max(value for _, value, _ in self._rows) or 1
        for i, (label, value, text) in enumerate(self._rows):
            y = i * self.ROW
            value_width = metrics.horizontalAdvance(text) + 8
            painter.setPen(self._text_color())
            painter.drawText(QRectF(0, y, self.width() - value_width, metrics.height()), Qt.AlignmentFlag.AlignLeft,
                             metrics.elidedText(label, Qt.TextElideMode.ElideRight, self.width() - value_width))
            painter.drawText(QRectF(self.width() - value_width, y, value_width, metrics.height()),
                             Qt.AlignmentFlag.AlignRight, text)
            track = QRectF(0, y + metrics.height() + 3, self.width(), 8)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(self._faint_color())
            painter.drawRoundedRect(track, 4, 4)
            painter.setBrush(QColor(SERVICE_COLORS["WMS vecteur"]))
            painter.drawRoundedRect(QRectF(0, track.top(), max(2.0, self.width() * value / top_value), 8), 4, 4)
            self._hits.append((QRectF(0, y, self.width(), self.ROW), f"{label}\n{text}"))


class DayStrip(_Chart):
    """One dated cell per day: ✓ consistent, ✕ rollup differs from the 5-minute
    data, – not checkable."""

    def __init__(self, parent=None):
        super().__init__(58, parent)
        self._days: list = []  # (day, fine, rolled, consistent, why not checked)

    def set_data(self, days: list) -> None:
        self._days = days
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        self._hits = []
        if not self._days:
            return
        slot = self.width() / len(self._days)
        every = max(1, math.ceil(38 / slot))  # one date out of ``every`` when narrow
        for i, (day, fine, rolled, ok, reason) in enumerate(self._days):
            cell = QRectF(i * slot + 1, 2, max(3.0, slot - 2), 34)
            color = QColor(UNKNOWN_COLOR if ok is None else GOOD_COLOR if ok else BAD_COLOR)
            fill = QColor(color)
            fill.setAlpha(45)
            painter.setPen(color)
            painter.setBrush(fill)
            painter.drawRoundedRect(cell, 4, 4)
            if slot >= 14:
                painter.setPen(self._text_color())
                painter.drawText(cell, Qt.AlignmentFlag.AlignCenter,
                                 "–" if ok is None else "✓" if ok else "✕")
            date = f"{day[8:10]}/{day[5:7]}"
            if (len(self._days) - 1 - i) % every == 0:  # the last day is always dated
                painter.setPen(self._text_color())
                centre = min(max(i * slot + slot / 2, 20), self.width() - 20)
                painter.drawText(QRectF(centre - 20, 39, 40, 17), Qt.AlignmentFlag.AlignCenter, date)
            share = f" ({100 * rolled / fine:.0f} %)" if fine else ""
            detail = (reason if ok is None else
                      f"Données 5 min : {fr_int(fine)}\nAgrégat journalier : {fr_int(rolled)}{share}")
            self._hits.append((cell, f"{date}\n{detail}"))
