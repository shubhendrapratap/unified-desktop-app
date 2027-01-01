"""Lightweight QPainter rolling sparkline chart widget with interactive hover readout."""

from __future__ import annotations

from collections import deque

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget


class SparklineChart(QWidget):
    """Smooth rolling spline+area chart with hover crosshair and value tooltip."""

    def __init__(
        self,
        max_points: int = 60,
        color: str = "#4f9cf9",
        max_value: float = 100.0,
        height: int = 66,
        unit: str = "%",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._data: deque[float] = deque([0.0] * max_points, maxlen=max_points)
        self._max_points = max_points
        self._unit = unit
        self._color = QColor(color)
        self._bg_color = QColor("#14171d")
        self._border_color = QColor("#262b36")
        self._grid_color = QColor("#20242e")
        self._text_color = QColor("#eef2f6")
        self._max_value = max_value
        self._hover_idx: int | None = None
        self.setFixedHeight(height)
        self.setMinimumWidth(140)
        self.setMouseTracking(True)

    def set_theme(
        self,
        bg: str,
        border: str,
        grid: str,
        color: str | None = None,
        text: str | None = None,
    ) -> None:
        self._bg_color = QColor(bg)
        self._border_color = QColor(border)
        self._grid_color = QColor(grid)
        if color is not None:
            self._color = QColor(color)
        if text is not None:
            self._text_color = QColor(text)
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

    def mouseMoveEvent(self, event) -> None:
        w = max(1.0, float(self.width()) - 4.0)
        rel = max(0.0, min(1.0, (float(event.position().x()) - 2.0) / w))
        idx = int(round(rel * (self._max_points - 1)))
        idx = max(0, min(len(self._data) - 1, idx))
        if idx != self._hover_idx:
            self._hover_idx = idx
            self.update()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event) -> None:
        if self._hover_idx is not None:
            self._hover_idx = None
            self.update()
        super().leaveEvent(event)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        w = float(self.width())
        h = float(self.height())
        pad_y = 6.0
        usable_h = max(1.0, h - 2 * pad_y)

        # Rounded clip & background
        clip_path = QPainterPath()
        clip_path.addRoundedRect(QRectF(0.5, 0.5, w - 1.0, h - 1.0), 8.0, 8.0)
        painter.setPen(QPen(self._border_color, 1))
        painter.setBrush(self._bg_color)
        painter.drawPath(clip_path)
        painter.save()
        painter.setClipPath(clip_path)

        # Subtle dashed horizontal grid lines
        grid_pen = QPen(self._grid_color, 1, Qt.PenStyle.DashLine)
        painter.setPen(grid_pen)
        for frac in (0.25, 0.5, 0.75):
            gy = pad_y + usable_h * frac
            painter.drawLine(QPointF(2, gy), QPointF(w - 2, gy))

        n = len(self._data)
        if n < 2:
            painter.restore()
            return

        step_x = (w - 4.0) / (self._max_points - 1)
        pts = [
            QPointF(2.0 + i * step_x, pad_y + usable_h * (1.0 - (val / self._max_value)))
            for i, val in enumerate(self._data)
        ]

        # Smooth cubic curve path
        line_path = QPainterPath(pts[0])
        fill_path = QPainterPath(QPointF(pts[0].x(), h - 1.0))
        fill_path.lineTo(pts[0])
        for i in range(1, n):
            p0 = pts[i - 1]
            p1 = pts[i]
            mid_x = (p0.x() + p1.x()) * 0.5
            line_path.cubicTo(QPointF(mid_x, p0.y()), QPointF(mid_x, p1.y()), p1)
            fill_path.cubicTo(QPointF(mid_x, p0.y()), QPointF(mid_x, p1.y()), p1)

        fill_path.lineTo(pts[-1].x(), h - 1.0)
        fill_path.closeSubpath()

        grad = QLinearGradient(0, pad_y, 0, h)
        top_c = QColor(self._color)
        top_c.setAlpha(105)
        bot_c = QColor(self._color)
        bot_c.setAlpha(8)
        grad.setColorAt(0.0, top_c)
        grad.setColorAt(1.0, bot_c)

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(grad)
        painter.drawPath(fill_path)

        painter.setPen(QPen(self._color, 2.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(line_path)

        # Hover crosshair & value pill
        if self._hover_idx is not None and 0 <= self._hover_idx < n:
            hp = pts[self._hover_idx]
            val = self._data[self._hover_idx]
            ch_color = QColor(self._color)
            ch_color.setAlpha(140)
            painter.setPen(QPen(ch_color, 1.0, Qt.PenStyle.DashLine))
            painter.drawLine(QPointF(hp.x(), 2.0), QPointF(hp.x(), h - 2.0))

            painter.setPen(QPen(self._bg_color, 2.0))
            painter.setBrush(self._color)
            painter.drawEllipse(hp, 4.0, 4.0)

            pill_txt = f"{val:.0f}{self._unit}"
            f_pill = QFont("Segoe UI", 8, QFont.Weight.Bold)
            painter.setFont(f_pill)
            tw = painter.fontMetrics().horizontalAdvance(pill_txt) + 12.0
            th = 18.0
            px = hp.x() - tw / 2.0
            px = max(4.0, min(w - tw - 4.0, px))
            py = max(4.0, hp.y() - th - 6.0)
            pill_bg = QColor(self._color)
            pill_bg.setAlpha(225)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(pill_bg)
            painter.drawRoundedRect(QRectF(px, py, tw, th), 5.0, 5.0)
            painter.setPen(QColor("#ffffff"))
            painter.drawText(QRectF(px, py, tw, th), Qt.AlignmentFlag.AlignCenter, pill_txt)

        painter.restore()
