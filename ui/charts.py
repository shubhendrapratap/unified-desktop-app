"""Lightweight QPainter rolling sparkline chart widget."""

from __future__ import annotations

from collections import deque

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget


class SparklineChart(QWidget):
    """Smooth rolling line+area chart for CPU/GPU utilization and temperature."""

    def __init__(
        self,
        max_points: int = 60,
        color: str = "#4f9cf9",
        max_value: float = 100.0,
        height: int = 58,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._data: deque[float] = deque([0.0] * max_points, maxlen=max_points)
        self._max_points = max_points
        self._color = QColor(color)
        self._bg_color = QColor("#14171d")
        self._border_color = QColor("#262b36")
        self._grid_color = QColor("#20242e")
        self._max_value = max_value
        self.setFixedHeight(height)
        self.setMinimumWidth(140)

    def set_theme(self, bg: str, border: str, grid: str, color: str | None = None) -> None:
        self._bg_color = QColor(bg)
        self._border_color = QColor(border)
        self._grid_color = QColor(grid)
        if color is not None:
            self._color = QColor(color)
        self.update()

    def set_color(self, color: str) -> None:
        c = QColor(color)
        if c != self._color:
            self._color = c
            self.update()

    def push(self, value: float | None) -> None:
        if value is None:
            self._data.append(0.0)
        else:
            clamped = max(0.0, min(self._max_value, float(value)))
            self._data.append(clamped)
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        w = float(self.width())
        h = float(self.height())
        pad_y = 4.0
        usable_h = max(1.0, h - 2 * pad_y)

        # Background
        painter.setPen(QPen(self._border_color, 1))
        painter.setBrush(self._bg_color)
        painter.drawRoundedRect(0, 0, int(w) - 1, int(h) - 1, 6, 6)

        # Subtle horizontal grid lines (25%, 50%, 75%)
        grid_pen = QPen(self._grid_color, 1, Qt.PenStyle.DashLine)
        painter.setPen(grid_pen)
        for frac in (0.25, 0.5, 0.75):
            gy = pad_y + usable_h * frac
            painter.drawLine(QPointF(2, gy), QPointF(w - 2, gy))

        n = len(self._data)
        if n < 2:
            return

        step_x = (w - 4.0) / (self._max_points - 1)
        line_path = QPainterPath()
        fill_path = QPainterPath()

        for i, val in enumerate(self._data):
            x = 2.0 + i * step_x
            y = pad_y + usable_h * (1.0 - (val / self._max_value))
            if i == 0:
                line_path.moveTo(x, y)
                fill_path.moveTo(x, h - 2.0)
                fill_path.lineTo(x, y)
            else:
                line_path.lineTo(x, y)
                fill_path.lineTo(x, y)

        last_x = 2.0 + (n - 1) * step_x
        fill_path.lineTo(last_x, h - 2.0)
        fill_path.closeSubpath()

        grad = QLinearGradient(0, pad_y, 0, h)
        top_c = QColor(self._color)
        top_c.setAlpha(95)
        bot_c = QColor(self._color)
        bot_c.setAlpha(5)
        grad.setColorAt(0.0, top_c)
        grad.setColorAt(1.0, bot_c)

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(grad)
        painter.drawPath(fill_path)

        line_pen = QPen(self._color, 1.8)
        painter.setPen(line_pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(line_path)
