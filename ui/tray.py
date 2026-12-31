"""System tray icon with procedural icon graphic and quick-control menu."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QColor, QFont, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QMenu, QSystemTrayIcon


def build_app_icon(color_hex: str = "#4f9cf9", is_light: bool = False) -> QIcon:
    """Create a crisp procedural app/tray icon (no external .ico file required)."""
    pixmap = QPixmap(64, 64)
    pixmap.fill(Qt.GlobalColor.transparent)

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    outer_bg = "#ffffff" if is_light else "#1a1d24"
    inner_bg = "#f3f5f9" if is_light else "#111318"

    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(outer_bg))
    painter.drawRoundedRect(2, 2, 60, 60, 14, 14)

    painter.setBrush(QColor(color_hex))
    painter.drawRoundedRect(10, 12, 44, 30, 6, 6)

    painter.setBrush(QColor(inner_bg))
    painter.drawRoundedRect(14, 16, 36, 22, 3, 3)

    # Pulse line inside monitor
    painter.setPen(QColor(color_hex))
    font = QFont("Segoe UI", 11, QFont.Weight.Bold)
    painter.setFont(font)
    painter.drawText(14, 16, 36, 22, Qt.AlignmentFlag.AlignCenter, "WT")

    # Monitor stand
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(color_hex))
    painter.drawRoundedRect(27, 44, 10, 5, 2, 2)
    painter.drawRoundedRect(20, 49, 24, 4, 2, 2)

    painter.end()
    return QIcon(pixmap)


class TrayController(QSystemTrayIcon):
    """System tray icon exposing quick refresh rate, brightness, and automation actions."""

    def __init__(
        self,
        on_show,
        on_set_hz,
        on_step_brightness,
        on_toggle_pause,
        on_quit,
        on_set_theme=None,
        current_theme: str = "system",
        parent=None,
    ) -> None:
        super().__init__(build_app_icon(), parent)
        self._on_show = on_show
        self._on_set_hz = on_set_hz
        self._on_step_brightness = on_step_brightness
        self._on_toggle_pause = on_toggle_pause
        self._on_quit = on_quit
        self._on_set_theme = on_set_theme
        self._theme_actions: dict[str, QAction] = {}

        self._menu = QMenu()
        self._show_action = QAction("Open Windows Tools", self._menu)
        self._show_action.triggered.connect(self._on_show)
        self._menu.addAction(self._show_action)
        self._menu.addSeparator()

        self._hz_menu = QMenu("Refresh Rate", self._menu)
        self._menu.addMenu(self._hz_menu)

        self._bright_menu = QMenu("Brightness", self._menu)
        up_act = QAction("+10%", self._bright_menu)
        up_act.triggered.connect(lambda: self._on_step_brightness(10))
        down_act = QAction("-10%", self._bright_menu)
        down_act.triggered.connect(lambda: self._on_step_brightness(-10))
        self._bright_menu.addAction(up_act)
        self._bright_menu.addAction(down_act)
        self._menu.addMenu(self._bright_menu)

        if self._on_set_theme is not None:
            theme_menu = QMenu("Appearance", self._menu)
            for label, mode in (
                ("System (Follow Windows)", "system"),
                ("Light", "light"),
                ("Dark", "dark"),
            ):
                act = QAction(label, theme_menu)
                act.setCheckable(True)
                act.setChecked(mode == current_theme)
                act.triggered.connect(lambda _checked=False, m=mode: self._on_set_theme(m))
                theme_menu.addAction(act)
                self._theme_actions[mode] = act
            self._menu.addMenu(theme_menu)

        self._menu.addSeparator()
        self._pause_action = QAction("Pause Automation", self._menu)
        self._pause_action.setCheckable(True)
        self._pause_action.triggered.connect(self._on_toggle_pause)
        self._menu.addAction(self._pause_action)

        self._menu.addSeparator()
        quit_action = QAction("Quit", self._menu)
        quit_action.triggered.connect(self._on_quit)
        self._menu.addAction(quit_action)

        self.setContextMenu(self._menu)
        self.activated.connect(self._handle_activated)
        self.setToolTip("Windows Tools")

    def _handle_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self._on_show()

    def update_hz_options(self, rates: list[int], current_hz: int | None) -> None:
        self._hz_menu.clear()
        for hz in rates:
            act = QAction(f"{hz} Hz", self._hz_menu)
            act.setCheckable(True)
            act.setChecked(hz == current_hz)
            act.triggered.connect(lambda _checked=False, target=hz: self._on_set_hz(target))
            self._hz_menu.addAction(act)

    def set_paused(self, paused: bool) -> None:
        self._pause_action.setChecked(paused)

    def set_brightness_enabled(self, enabled: bool) -> None:
        self._bright_menu.setEnabled(enabled)

    def set_theme_checked(self, mode: str) -> None:
        for key, act in self._theme_actions.items():
            act.setChecked(key == mode)
