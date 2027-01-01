"""Custom interactive Windows 11-inspired widgets: RadialGauge, ToggleSwitch, InteractiveCard."""

from __future__ import annotations

from PySide6.QtCore import (
    Property,
    QEasingCurve,
    QPointF,
    QPropertyAnimation,
    QRectF,
    QSize,
    Qt,
    Signal,
)
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QWidget


class RadialGauge(QWidget):
    """Anti-aliased circular arc gauge for temperature or utilization readouts."""

    def __init__(
        self,
        min_val: float = 0.0,
        max_val: float = 100.0,
        unit: str = "°C",
        size: int = 84,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._min_val = float(min_val)
        self._max_val = float(max(min_val + 1.0, max_val))
        self._unit = unit
        self._target_val: float | None = None
        self._display_val = float(min_val)
        self._has_value = False
        self._accent = QColor("#22c55e")
        self._track = QColor("#2b3140")
        self._text_color = QColor("#eef2f6")
        self._muted_color = QColor("#8d96a5")
        self.setFixedSize(size, size)

        self._anim = QPropertyAnimation(self, b"displayValue", self)
        self._anim.setDuration(320)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)

    def _get_display_value(self) -> float:
        return self._display_val

    def _set_display_value(self, value: float) -> None:
        self._display_val = float(value)
        self.update()

    displayValue = Property(float, _get_display_value, _set_display_value)

    def set_theme(self, track: str, text: str, muted: str) -> None:
        self._track = QColor(track)
        self._text_color = QColor(text)
        self._muted_color = QColor(muted)
        self.update()

    def set_value(self, value: float | None, accent_hex: str | None = None) -> None:
        if accent_hex is not None:
            self._accent = QColor(accent_hex)
        if value is None:
            self._has_value = False
            self._target_val = None
            self._anim.stop()
            self.update()
            return

        clamped = max(self._min_val, min(self._max_val, float(value)))
        was_empty = not self._has_value
        self._has_value = True
        self._target_val = clamped
        if was_empty:
            self._display_val = clamped
            self.update()
        else:
            self._anim.stop()
            self._anim.setStartValue(self._display_val)
            self._anim.setEndValue(clamped)
            self._anim.start()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        size = float(min(self.width(), self.height()))
        stroke = max(6.0, size * 0.095)
        pad = stroke * 0.65
        rect = QRectF(pad, pad, size - 2 * pad, size - 2 * pad)

        start_angle = 225 * 16
        full_span = -270 * 16

        # Track arc
        track_pen = QPen(self._track, stroke, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        painter.setPen(track_pen)
        painter.drawArc(rect, start_angle, full_span)

        # Active arc
        if self._has_value:
            frac = (self._display_val - self._min_val) / (self._max_val - self._min_val)
            frac = max(0.0, min(1.0, frac))
            active_span = int(round(full_span * frac))

            # Subtle outer halo
            glow = QColor(self._accent)
            glow.setAlpha(42)
            glow_pen = QPen(glow, stroke + 4.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
            painter.setPen(glow_pen)
            painter.drawArc(rect, start_angle, active_span)

            act_pen = QPen(self._accent, stroke, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
            painter.setPen(act_pen)
            painter.drawArc(rect, start_angle, active_span)

        # Center text
        value_txt = f"{self._target_val:.0f}" if self._has_value and self._target_val is not None else "N/A"
        f_main = QFont("Segoe UI", int(round(size * (0.21 if self._has_value else 0.17))), QFont.Weight.Bold)
        painter.setFont(f_main)
        painter.setPen(self._accent if self._has_value else self._muted_color)
        center_rect = QRectF(0, size * 0.22, size, size * 0.42)
        painter.drawText(center_rect, Qt.AlignmentFlag.AlignCenter, value_txt)

        if self._has_value:
            f_unit = QFont("Segoe UI", max(8, int(round(size * 0.11))), QFont.Weight.DemiBold)
            painter.setFont(f_unit)
            painter.setPen(self._muted_color)
            unit_rect = QRectF(0, size * 0.60, size, size * 0.22)
            painter.drawText(unit_rect, Qt.AlignmentFlag.AlignCenter, self._unit)


class _SwitchPill(QWidget):
    toggled = Signal(bool)

    def __init__(self, checked: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._checked = bool(checked)
        self._pos = 1.0 if checked else 0.0
        self._hovered = False
        self._accent = QColor("#2563eb")
        self._accent_hover = QColor("#1d4ed8")
        self._off_bg = QColor("#cbd5e1")
        self._off_border = QColor("#94a3b8")
        self._thumb = QColor("#ffffff")
        self.setFixedSize(40, 22)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        self._anim = QPropertyAnimation(self, b"thumbPos", self)
        self._anim.setDuration(160)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)

    def _get_pos(self) -> float:
        return self._pos

    def _set_pos(self, val: float) -> None:
        self._pos = float(val)
        self.update()

    thumbPos = Property(float, _get_pos, _set_pos)

    def set_theme(self, accent: str, accent_hover: str, off_bg: str, off_border: str) -> None:
        self._accent = QColor(accent)
        self._accent_hover = QColor(accent_hover)
        self._off_bg = QColor(off_bg)
        self._off_border = QColor(off_border)
        self.update()

    def isChecked(self) -> bool:
        return self._checked

    def setChecked(self, checked: bool, animate: bool = True) -> None:
        new_val = bool(checked)
        if new_val == self._checked:
            return
        self._checked = new_val
        self._anim.stop()
        if animate:
            self._anim.setStartValue(self._pos)
            self._anim.setEndValue(1.0 if new_val else 0.0)
            self._anim.start()
        else:
            self._pos = 1.0 if new_val else 0.0
            self.update()
        self.toggled.emit(new_val)

    def enterEvent(self, event) -> None:
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.pos()):
            self.setChecked(not self._checked)
        super().mouseReleaseEvent(event)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w = float(self.width())
        h = float(self.height())
        r = h / 2.0

        # Interpolate track color smoothly
        if self._checked:
            track_color = self._accent_hover if self._hovered else self._accent
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(track_color)
            painter.drawRoundedRect(QRectF(0, 0, w, h), r, r)
        else:
            painter.setPen(QPen(self._off_border, 1.2))
            painter.setBrush(self._off_bg)
            painter.drawRoundedRect(QRectF(0.6, 0.6, w - 1.2, h - 1.2), r - 0.6, r - 0.6)

        knob_d = h - 6.0
        travel = w - knob_d - 6.0
        kx = 3.0 + travel * self._pos
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self._thumb)
        painter.drawEllipse(QRectF(kx, 3.0, knob_d, knob_d))


class ToggleSwitch(QWidget):
    """Labeled pill toggle switch drop-in replacement for QCheckBox."""

    toggled = Signal(bool)

    def __init__(self, text: str = "", checked: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._blocked = False
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        self._pill = _SwitchPill(checked=checked, parent=self)
        self._pill.toggled.connect(self._emit_if_unblocked)
        layout.addWidget(self._pill)

        self._label = QLabel(text, self)
        self._label.setCursor(Qt.CursorShape.PointingHandCursor)
        layout.addWidget(self._label)
        layout.addStretch(1)

    def _emit_if_unblocked(self, checked: bool) -> None:
        if not self._blocked:
            self.toggled.emit(checked)

    def setText(self, text: str) -> None:
        self._label.setText(text)

    def isChecked(self) -> bool:
        return self._pill.isChecked()

    def setChecked(self, checked: bool) -> None:
        self._pill.setChecked(checked, animate=False)

    def blockSignals(self, block: bool) -> bool:
        prev = self._blocked
        self._blocked = bool(block)
        return prev

    def set_theme(self, accent: str, accent_hover: str, off_bg: str, off_border: str) -> None:
        self._pill.set_theme(accent, accent_hover, off_bg, off_border)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._pill.setChecked(not self._pill.isChecked())
        super().mouseReleaseEvent(event)

    def sizeHint(self) -> QSize:
        return super().sizeHint()


class InteractiveCard(QFrame):
    """Rounded card with subtle hover state and click signal."""

    clicked = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("interactiveCard")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._press_pos = None

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._press_pos = event.pos()
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if (
            event.button() == Qt.MouseButton.LeftButton
            and self._press_pos is not None
            and (event.pos() - self._press_pos).manhattanLength() < 8
        ):
            self.clicked.emit()
        self._press_pos = None
        super().mouseReleaseEvent(event)
