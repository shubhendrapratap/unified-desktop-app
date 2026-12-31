"""Windows 11-inspired Light, Dark, and System-adaptive themes."""

from __future__ import annotations

import winreg
from dataclasses import dataclass

_PERSONALIZE_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"


@dataclass(frozen=True)
class ThemePalette:
    name: str
    bg_window: str
    bg_card: str
    bg_card_alt: str
    bg_hover: str
    bg_pressed: str
    bg_disabled: str
    bg_groove: str
    bg_chart: str
    chart_border: str
    chart_grid: str
    border: str
    border_hover: str
    text_primary: str
    text_muted: str
    text_disabled: str
    accent: str
    accent_hover: str
    accent_soft: str
    accent_text: str
    accent_border: str
    green: str
    amber: str
    red: str
    badge_admin_bg: str
    badge_admin_fg: str
    badge_admin_border: str
    badge_warn_bg: str
    badge_warn_fg: str
    badge_warn_border: str
    badge_danger_bg: str
    badge_danger_fg: str
    badge_danger_border: str
    handle_bg: str
    indicator_border: str


DARK_PALETTE = ThemePalette(
    name="dark",
    bg_window="#111318",
    bg_card="#1a1d24",
    bg_card_alt="#222630",
    bg_hover="#2b303d",
    bg_pressed="#181b22",
    bg_disabled="#171a21",
    bg_groove="#2b3140",
    bg_chart="#14171d",
    chart_border="#262b36",
    chart_grid="#20242e",
    border="#2c313d",
    border_hover="#3f4656",
    text_primary="#eef2f6",
    text_muted="#8d96a5",
    text_disabled="#555c6b",
    accent="#4f9cf9",
    accent_hover="#66aafb",
    accent_soft="#1e324d",
    accent_text="#0b1220",
    accent_border="#2c4c75",
    green="#22c55e",
    amber="#f59e0b",
    red="#ef4444",
    badge_admin_bg="#163322",
    badge_admin_fg="#22c55e",
    badge_admin_border="#225436",
    badge_warn_bg="#3a2a11",
    badge_warn_fg="#f59e0b",
    badge_warn_border="#5a4018",
    badge_danger_bg="#3b1c1e",
    badge_danger_fg="#fca5a5",
    badge_danger_border="#6b2b2f",
    handle_bg="#ffffff",
    indicator_border="#444b5c",
)

LIGHT_PALETTE = ThemePalette(
    name="light",
    bg_window="#f3f5f9",
    bg_card="#ffffff",
    bg_card_alt="#eef1f6",
    bg_hover="#e2e7f0",
    bg_pressed="#d5dce8",
    bg_disabled="#edf0f5",
    bg_groove="#d5dce8",
    bg_chart="#f8fafc",
    chart_border="#dce2ec",
    chart_grid="#e7ecf3",
    border="#d8dee8",
    border_hover="#bcc6d6",
    text_primary="#161b22",
    text_muted="#5b6577",
    text_disabled="#98a2b3",
    accent="#2563eb",
    accent_hover="#1d4ed8",
    accent_soft="#dbeafe",
    accent_text="#ffffff",
    accent_border="#bfdbfe",
    green="#15803d",
    amber="#b45309",
    red="#dc2626",
    badge_admin_bg="#dcfce7",
    badge_admin_fg="#15803d",
    badge_admin_border="#86efac",
    badge_warn_bg="#fef3c7",
    badge_warn_fg="#b45309",
    badge_warn_border="#fcd34d",
    badge_danger_bg="#fee2e2",
    badge_danger_fg="#b91c1c",
    badge_danger_border="#fca5a5",
    handle_bg="#ffffff",
    indicator_border="#94a3b8",
)

# Backwards-compatible constants for default dark values
ACCENT = DARK_PALETTE.accent
GREEN = DARK_PALETTE.green
AMBER = DARK_PALETTE.amber
RED = DARK_PALETTE.red
TEXT_MUTED = DARK_PALETTE.text_muted


def get_system_theme() -> str:
    """Read Windows app light/dark preference; returns 'light' or 'dark'."""
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            _PERSONALIZE_REG_PATH,
            0,
            winreg.KEY_READ,
        ) as key:
            val, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
            return "light" if int(val) == 1 else "dark"
    except OSError:
        return "dark"


def resolve_theme(mode: str | None) -> str:
    """Resolve 'system' | 'light' | 'dark' into concrete 'light' or 'dark'."""
    cleaned = (mode or "system").strip().lower()
    if cleaned == "light":
        return "light"
    if cleaned == "dark":
        return "dark"
    return get_system_theme()


def get_palette(mode: str | None = None) -> ThemePalette:
    return LIGHT_PALETTE if resolve_theme(mode) == "light" else DARK_PALETTE


def temp_color(
    temp_c: float | None,
    warn: float,
    hot: float,
    palette: ThemePalette | None = None,
) -> str:
    pal = palette or DARK_PALETTE
    if temp_c is None:
        return pal.text_muted
    if temp_c >= hot:
        return pal.red
    if temp_c >= warn:
        return pal.amber
    return pal.green


def build_stylesheet(p: ThemePalette) -> str:
    return f"""
QMainWindow, QDialog {{
    background-color: {p.bg_window};
    color: {p.text_primary};
    font-family: "Segoe UI", "Segoe UI Variable", sans-serif;
    font-size: 13px;
}}

QWidget {{
    color: {p.text_primary};
    font-family: "Segoe UI", "Segoe UI Variable", sans-serif;
}}

QFrame#card {{
    background-color: {p.bg_card};
    border: 1px solid {p.border};
    border-radius: 12px;
}}

QFrame#subcard {{
    background-color: {p.bg_card_alt};
    border: 1px solid {p.border};
    border-radius: 8px;
}}

QLabel#title {{
    font-size: 18px;
    font-weight: 700;
    color: {p.text_primary};
}}

QLabel#sectionTitle {{
    font-size: 12px;
    font-weight: 600;
    color: {p.text_muted};
    letter-spacing: 0.6px;
}}

QLabel#metricBig {{
    font-size: 28px;
    font-weight: 700;
    color: {p.text_primary};
}}

QLabel#metricMed {{
    font-size: 16px;
    font-weight: 600;
    color: {p.text_primary};
}}

QLabel#muted {{
    color: {p.text_muted};
    font-size: 12px;
}}

QLabel#badgeAdmin {{
    background-color: {p.badge_admin_bg};
    color: {p.badge_admin_fg};
    border: 1px solid {p.badge_admin_border};
    border-radius: 9px;
    padding: 2px 9px;
    font-size: 11px;
    font-weight: 600;
}}

QLabel#badgeWarn {{
    background-color: {p.badge_warn_bg};
    color: {p.badge_warn_fg};
    border: 1px solid {p.badge_warn_border};
    border-radius: 9px;
    padding: 2px 9px;
    font-size: 11px;
    font-weight: 600;
}}

QLabel#badgeInfo {{
    background-color: {p.accent_soft};
    color: {p.accent};
    border: 1px solid {p.accent_border};
    border-radius: 9px;
    padding: 2px 9px;
    font-size: 11px;
    font-weight: 600;
}}

QPushButton {{
    background-color: {p.bg_card_alt};
    color: {p.text_primary};
    border: 1px solid {p.border};
    border-radius: 8px;
    padding: 6px 12px;
    font-weight: 500;
}}

QPushButton:hover {{
    background-color: {p.bg_hover};
    border-color: {p.border_hover};
}}

QPushButton:pressed {{
    background-color: {p.bg_pressed};
}}

QPushButton:disabled {{
    color: {p.text_disabled};
    background-color: {p.bg_disabled};
}}

QPushButton[active="true"] {{
    background-color: {p.accent};
    color: {p.accent_text};
    border-color: {p.accent};
    font-weight: 700;
}}

QPushButton[active="true"]:hover {{
    background-color: {p.accent_hover};
}}

QPushButton#primaryBtn {{
    background-color: {p.accent};
    color: {p.accent_text};
    border: none;
    border-radius: 8px;
    padding: 7px 14px;
    font-weight: 700;
}}

QPushButton#primaryBtn:hover {{
    background-color: {p.accent_hover};
}}

QPushButton#dangerBtn {{
    background-color: {p.badge_danger_bg};
    color: {p.badge_danger_fg};
    border: 1px solid {p.badge_danger_border};
}}

QPushButton#dangerBtn:hover {{
    border-color: {p.red};
}}

QComboBox {{
    background-color: {p.bg_card_alt};
    color: {p.text_primary};
    border: 1px solid {p.border};
    border-radius: 8px;
    padding: 5px 10px;
    min-height: 20px;
}}

QComboBox::drop-down {{
    border: none;
    width: 24px;
}}

QComboBox QAbstractItemView {{
    background-color: {p.bg_card};
    color: {p.text_primary};
    border: 1px solid {p.border};
    selection-background-color: {p.accent_soft};
    selection-color: {p.text_primary};
    outline: 0;
}}

QSlider::groove:horizontal {{
    border: none;
    height: 6px;
    background-color: {p.bg_groove};
    border-radius: 3px;
}}

QSlider::sub-page:horizontal {{
    background-color: {p.accent};
    border-radius: 3px;
}}

QSlider::handle:horizontal {{
    background-color: {p.handle_bg};
    border: 2px solid {p.accent};
    width: 16px;
    height: 16px;
    margin: -6px 0;
    border-radius: 9px;
}}

QSlider::handle:horizontal:hover {{
    background-color: {p.accent_hover};
}}

QProgressBar {{
    background-color: {p.bg_groove};
    border: none;
    border-radius: 4px;
    height: 8px;
    text-align: center;
}}

QProgressBar::chunk {{
    background-color: {p.accent};
    border-radius: 4px;
}}

QCheckBox {{
    spacing: 8px;
    color: {p.text_primary};
}}

QCheckBox::indicator {{
    width: 16px;
    height: 16px;
    border-radius: 4px;
    border: 1px solid {p.indicator_border};
    background-color: {p.bg_card_alt};
}}

QCheckBox::indicator:checked {{
    background-color: {p.accent};
    border-color: {p.accent};
}}

QTextEdit, QLineEdit, QSpinBox {{
    background-color: {p.bg_card_alt};
    color: {p.text_primary};
    border: 1px solid {p.border};
    border-radius: 8px;
    padding: 5px 8px;
}}

QMenu {{
    background-color: {p.bg_card};
    color: {p.text_primary};
    border: 1px solid {p.border};
    border-radius: 8px;
    padding: 4px;
}}

QMenu::item {{
    padding: 6px 20px 6px 12px;
    border-radius: 5px;
}}

QMenu::item:selected {{
    background-color: {p.accent_soft};
    color: {p.text_primary};
}}

QMenu::separator {{
    height: 1px;
    background-color: {p.border};
    margin: 4px 6px;
}}

QToolTip {{
    background-color: {p.bg_card};
    color: {p.text_primary};
    border: 1px solid {p.border};
    padding: 4px 8px;
}}

QScrollArea {{
    border: none;
    background-color: transparent;
}}
"""


DARK_STYLESHEET = build_stylesheet(DARK_PALETTE)
LIGHT_STYLESHEET = build_stylesheet(LIGHT_PALETTE)
