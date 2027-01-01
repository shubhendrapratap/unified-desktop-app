"""Single-line frameless, always-on-top, click-through gaming performance overlay."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QHBoxLayout, QLabel, QWidget

from core.monitor import TelemetrySnapshot


class GameOverlay(QWidget):
    """Compact single-line HUD showing FPS, GPU temp/usage, CPU temp/usage, and RAM."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowTransparentForInput
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)

        self._position = "top-left"
        self._opacity_alpha = int(round(0.82 * 255))

        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 6, 14, 6)
        layout.setSpacing(10)

        font_css = (
            'font-family: "Cascadia Mono", "Consolas", "Segoe UI", monospace; '
            "font-size: 12px; font-weight: 700; color: #f1f5f9;"
        )

        self._fps_lbl = QLabel("FPS --")
        self._fps_lbl.setStyleSheet(font_css)
        layout.addWidget(self._fps_lbl)

        layout.addWidget(self._make_sep())

        self._gpu_lbl = QLabel("GPU --°C --%")
        self._gpu_lbl.setStyleSheet(font_css)
        layout.addWidget(self._gpu_lbl)

        layout.addWidget(self._make_sep())

        self._cpu_lbl = QLabel("CPU --°C --%")
        self._cpu_lbl.setStyleSheet(font_css)
        layout.addWidget(self._cpu_lbl)

        layout.addWidget(self._make_sep())

        self._ram_lbl = QLabel("RAM --G")
        self._ram_lbl.setStyleSheet(font_css)
        layout.addWidget(self._ram_lbl)

        self.adjustSize()
        self.apply_position()

    @staticmethod
    def _make_sep() -> QLabel:
        sep = QLabel("│")
        sep.setStyleSheet("color: rgba(148, 163, 184, 0.55); font-size: 11px;")
        return sep

    @staticmethod
    def _temp_hex(temp_c: float | None, warn: float, hot: float) -> str:
        if temp_c is None:
            return "#94a3b8"
        if temp_c >= hot:
            return "#f87171"
        if temp_c >= warn:
            return "#fbbf24"
        return "#4ade80"

    def configure(self, position: str = "top-left", opacity_percent: int = 82) -> None:
        self._position = (position or "top-left").strip().lower()
        pct = max(45, min(98, int(opacity_percent)))
        self._opacity_alpha = int(round((pct / 100.0) * 255))
        self.apply_position()
        self.update()

    def apply_position(self) -> None:
        screen = QGuiApplication.primaryScreen()
        if screen is None:
            return
        geo = screen.availableGeometry()
        margin = 14
        self.adjustSize()
        w = self.width()
        h = self.height()

        if self._position == "top-center":
            x = geo.x() + (geo.width() - w) // 2
            y = geo.y() + margin
        elif self._position == "top-right":
            x = geo.x() + geo.width() - w - margin
            y = geo.y() + margin
        elif self._position == "bottom-left":
            x = geo.x() + margin
            y = geo.y() + geo.height() - h - margin
        elif self._position == "bottom-right":
            x = geo.x() + geo.width() - w - margin
            y = geo.y() + geo.height() - h - margin
        else:  # top-left
            x = geo.x() + margin
            y = geo.y() + margin

        self.move(x, y)

    def update_metrics(
        self,
        snap: TelemetrySnapshot,
        fps: float | None,
        cpu_warn: float = 80,
        cpu_hot: float = 95,
        gpu_warn: float = 75,
        gpu_hot: float = 85,
    ) -> None:
        # FPS
        if fps is not None and fps > 0:
            self._fps_lbl.setText(f'<span style="color:#94a3b8;">FPS</span> <span style="color:#38bdf8;">{fps:.0f}</span>')
        else:
            self._fps_lbl.setText('<span style="color:#94a3b8;">FPS</span> <span style="color:#64748b;">--</span>')

        # GPU
        gpu = snap.gpu
        if gpu.available:
            g_col = self._temp_hex(gpu.temp_c, gpu_warn, gpu_hot)
            gt = f"{gpu.temp_c:.0f}°C" if gpu.temp_c is not None else "--°C"
            gu = f"{gpu.usage_percent:.0f}%" if gpu.usage_percent is not None else "--%"
            self._gpu_lbl.setText(
                f'<span style="color:#94a3b8;">GPU</span> '
                f'<span style="color:{g_col};">{gt}</span> {gu}'
            )
        else:
            self._gpu_lbl.setText('<span style="color:#94a3b8;">GPU</span> <span style="color:#64748b;">N/A</span>')

        # CPU
        cpu = snap.cpu
        c_col = self._temp_hex(cpu.temp_c, cpu_warn, cpu_hot)
        ct = f"{cpu.temp_c:.0f}°C" if cpu.temp_c is not None else "--°C"
        self._cpu_lbl.setText(
            f'<span style="color:#94a3b8;">CPU</span> '
            f'<span style="color:{c_col};">{ct}</span> {cpu.usage_percent:.0f}%'
        )

        # RAM
        r_col = "#fbbf24" if cpu.ram_percent >= 85 else "#f1f5f9"
        self._ram_lbl.setText(
            f'<span style="color:#94a3b8;">RAM</span> '
            f'<span style="color:{r_col};">{cpu.ram_used_gb:.1f}/{cpu.ram_total_gb:.0f}G</span>'
        )

        self.apply_position()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        path = QPainterPath()
        path.addRoundedRect(0.5, 0.5, self.width() - 1.0, self.height() - 1.0, 9.0, 9.0)
        bg = QColor(14, 17, 24, self._opacity_alpha)
        border = QColor(148, 163, 184, 70)
        painter.setBrush(bg)
        painter.setPen(QPen(border, 1.0))
        painter.drawPath(path)
