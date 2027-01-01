"""Settings dialog with scrollable body and always-visible Save/Cancel footer."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from core.power import list_power_plans
from core.settings import is_autostart_enabled, set_autostart


class SettingsDialog(QDialog):
    def __init__(self, settings: dict[str, Any], parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Windows Tools — Settings")
        self.setModal(True)
        self.resize(540, 560)
        self.setMinimumSize(460, 400)
        self._settings = dict(settings)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # Sticky top header bar with quick Save button
        header_bar = QFrame()
        header_bar.setObjectName("card")
        h_l = QHBoxLayout(header_bar)
        h_l.setContentsMargins(18, 12, 18, 12)
        h_l.setSpacing(10)
        title_lbl = QLabel("Settings")
        title_lbl.setObjectName("title")
        h_l.addWidget(title_lbl)
        h_l.addStretch()
        top_save = QPushButton("Save Settings")
        top_save.setObjectName("primaryBtn")
        top_save.clicked.connect(self._on_save)
        h_l.addWidget(top_save)
        outer.addWidget(header_bar)

        # Scrollable settings body
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body = QWidget()
        body.setObjectName("scrollBody")
        layout = QVBoxLayout(body)
        layout.setContentsMargins(18, 14, 18, 16)
        layout.setSpacing(12)

        # Appearance & Display
        sec_disp = QLabel("APPEARANCE & DISPLAY")
        sec_disp.setObjectName("sectionTitle")
        layout.addWidget(sec_disp)

        form = QFormLayout()
        form.setSpacing(10)

        self._theme_combo = QComboBox()
        self._theme_combo.addItem("System (Follow Windows)", "system")
        self._theme_combo.addItem("Light", "light")
        self._theme_combo.addItem("Dark", "dark")
        current_theme = str(settings.get("theme", "system")).lower()
        t_idx = self._theme_combo.findData(current_theme)
        self._theme_combo.setCurrentIndex(t_idx if t_idx >= 0 else 0)
        form.addRow("Appearance:", self._theme_combo)

        self._ac_hz = QSpinBox()
        self._ac_hz.setRange(24, 540)
        self._ac_hz.setSuffix(" Hz")
        self._ac_hz.setValue(int(settings.get("ac_hz", 144)))
        form.addRow("AC Power Refresh Rate:", self._ac_hz)

        self._bat_hz = QSpinBox()
        self._bat_hz.setRange(24, 540)
        self._bat_hz.setSuffix(" Hz")
        self._bat_hz.setValue(int(settings.get("battery_hz", 60)))
        form.addRow("Battery Refresh Rate:", self._bat_hz)

        self._game_hz = QSpinBox()
        self._game_hz.setRange(24, 540)
        self._game_hz.setSuffix(" Hz")
        self._game_hz.setValue(int(settings.get("gaming_hz", 144)))
        form.addRow("Gaming Refresh Rate:", self._game_hz)

        self._game_plan = QComboBox()
        plans = list_power_plans()
        current_plan = str(settings.get("gaming_power_plan", "")).lower()
        selected_idx = 0
        for i, plan in enumerate(plans):
            self._game_plan.addItem(plan.name, plan.guid)
            if plan.guid.lower() == current_plan:
                selected_idx = i
        if plans:
            self._game_plan.setCurrentIndex(selected_idx)
        else:
            self._game_plan.addItem("High Performance", current_plan)
        form.addRow("Gaming Power Plan:", self._game_plan)

        self._poll_ms = QSpinBox()
        self._poll_ms.setRange(250, 10000)
        self._poll_ms.setSingleStep(250)
        self._poll_ms.setSuffix(" ms")
        self._poll_ms.setValue(int(settings.get("poll_interval_ms", 1500)))
        form.addRow("Sensor Poll Interval:", self._poll_ms)

        self._revert_sec = QSpinBox()
        self._revert_sec.setRange(5, 60)
        self._revert_sec.setSuffix(" s")
        self._revert_sec.setValue(int(settings.get("confirm_revert_seconds", 15)))
        form.addRow("Hz Revert Timeout:", self._revert_sec)

        layout.addLayout(form)

        # In-Game Overlay section
        sec_ov = QLabel("IN-GAME OVERLAY")
        sec_ov.setObjectName("sectionTitle")
        layout.addWidget(sec_ov)

        ov_form = QFormLayout()
        ov_form.setSpacing(10)

        self._ov_hotkey = QLineEdit(str(settings.get("overlay_hotkey", "Ctrl+Shift+O")))
        self._ov_hotkey.setPlaceholderText("e.g. Ctrl+Shift+O")
        self._ov_hotkey.setToolTip("Global shortcut to toggle the single-line game overlay")
        ov_form.addRow("Toggle Shortcut:", self._ov_hotkey)

        self._ov_pos = QComboBox()
        for label, key in (
            ("Top Left", "top-left"),
            ("Top Center", "top-center"),
            ("Top Right", "top-right"),
            ("Bottom Left", "bottom-left"),
            ("Bottom Right", "bottom-right"),
        ):
            self._ov_pos.addItem(label, key)
        cur_pos = str(settings.get("overlay_position", "top-left")).lower()
        p_idx = self._ov_pos.findData(cur_pos)
        self._ov_pos.setCurrentIndex(p_idx if p_idx >= 0 else 0)
        ov_form.addRow("Overlay Position:", self._ov_pos)

        self._ov_opacity = QSpinBox()
        self._ov_opacity.setRange(50, 98)
        self._ov_opacity.setSuffix(" %")
        self._ov_opacity.setValue(int(settings.get("overlay_opacity", 82)))
        ov_form.addRow("Overlay Opacity:", self._ov_opacity)
        layout.addLayout(ov_form)

        self._ov_auto_game = QCheckBox("Automatically show overlay while a configured game is running")
        self._ov_auto_game.setChecked(bool(settings.get("overlay_auto_game", True)))
        layout.addWidget(self._ov_auto_game)

        ov_note = QLabel(
            "Intel PresentMon v2.6.1 is bundled for live anti-cheat-safe game FPS "
            "(also reads RTSS / MSI Afterburner automatically if running)."
        )
        ov_note.setObjectName("muted")
        ov_note.setWordWrap(True)
        layout.addWidget(ov_note)

        # Alerts section
        sec_al = QLabel("THERMAL & MEMORY ALERTS")
        sec_al.setObjectName("sectionTitle")
        layout.addWidget(sec_al)

        al_form = QFormLayout()
        al_form.setSpacing(10)

        self._cpu_warn = QSpinBox()
        self._cpu_warn.setRange(50, 105)
        self._cpu_warn.setSuffix(" °C")
        self._cpu_warn.setValue(int(settings.get("cpu_warn_temp", 80)))
        al_form.addRow("CPU Warn Temp:", self._cpu_warn)

        self._cpu_hot = QSpinBox()
        self._cpu_hot.setRange(60, 115)
        self._cpu_hot.setSuffix(" °C")
        self._cpu_hot.setValue(int(settings.get("cpu_hot_temp", 95)))
        al_form.addRow("CPU Critical Temp:", self._cpu_hot)

        self._gpu_warn = QSpinBox()
        self._gpu_warn.setRange(45, 100)
        self._gpu_warn.setSuffix(" °C")
        self._gpu_warn.setValue(int(settings.get("gpu_warn_temp", 75)))
        al_form.addRow("GPU Warn Temp:", self._gpu_warn)

        self._gpu_hot = QSpinBox()
        self._gpu_hot.setRange(55, 110)
        self._gpu_hot.setSuffix(" °C")
        self._gpu_hot.setValue(int(settings.get("gpu_hot_temp", 85)))
        al_form.addRow("GPU Critical Temp:", self._gpu_hot)

        self._ram_warn = QSpinBox()
        self._ram_warn.setRange(50, 99)
        self._ram_warn.setSuffix(" %")
        self._ram_warn.setValue(int(settings.get("ram_warn_percent", 90)))
        al_form.addRow("RAM Alert Threshold:", self._ram_warn)

        layout.addLayout(al_form)

        self._alerts_enabled = QCheckBox("Show tray alerts for high CPU/GPU temp or RAM usage")
        self._alerts_enabled.setChecked(bool(settings.get("alerts_enabled", True)))
        layout.addWidget(self._alerts_enabled)

        # Games & Startup
        sec_games = QLabel("GAMES & STARTUP")
        sec_games.setObjectName("sectionTitle")
        layout.addWidget(sec_games)

        games_label = QLabel("Games for Auto Gaming Profile & Overlay (one .exe per line):")
        games_label.setObjectName("muted")
        layout.addWidget(games_label)

        self._games_edit = QTextEdit()
        self._games_edit.setPlainText("\n".join(settings.get("games", [])))
        self._games_edit.setMinimumHeight(96)
        layout.addWidget(self._games_edit)

        self._min_to_tray = QCheckBox("Minimize to system tray when closing window")
        self._min_to_tray.setChecked(bool(settings.get("minimize_to_tray", True)))
        layout.addWidget(self._min_to_tray)

        self._start_min = QCheckBox("Start minimized to tray")
        self._start_min.setChecked(bool(settings.get("start_minimized", False)))
        layout.addWidget(self._start_min)

        self._autostart = QCheckBox("Launch automatically with Windows")
        self._autostart.setChecked(is_autostart_enabled())
        layout.addWidget(self._autostart)

        note = QLabel(
            "Note: This app always requests Administrator privileges once on launch so all "
            "hardware sensors, startup controls, cleanup, and repair tools work seamlessly."
        )
        note.setObjectName("muted")
        note.setWordWrap(True)
        layout.addWidget(note)
        layout.addStretch(1)

        scroll.setWidget(body)
        outer.addWidget(scroll, 1)

        # Sticky bottom footer bar
        footer_bar = QFrame()
        footer_bar.setObjectName("card")
        btn_row = QHBoxLayout(footer_bar)
        btn_row.setContentsMargins(18, 10, 18, 10)
        btn_row.setSpacing(10)
        btn_row.addStretch()
        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(self.reject)
        save_btn = QPushButton("Save Settings")
        save_btn.setObjectName("primaryBtn")
        save_btn.clicked.connect(self._on_save)
        btn_row.addWidget(cancel_btn)
        btn_row.addWidget(save_btn)
        outer.addWidget(footer_bar)

    def _on_save(self) -> None:
        games = [
            line.strip()
            for line in self._games_edit.toPlainText().splitlines()
            if line.strip()
        ]
        self._settings["theme"] = str(self._theme_combo.currentData() or "system")
        self._settings["ac_hz"] = int(self._ac_hz.value())
        self._settings["battery_hz"] = int(self._bat_hz.value())
        self._settings["gaming_hz"] = int(self._game_hz.value())
        self._settings["gaming_power_plan"] = str(self._game_plan.currentData() or "")
        self._settings["poll_interval_ms"] = int(self._poll_ms.value())
        self._settings["confirm_revert_seconds"] = int(self._revert_sec.value())
        self._settings["overlay_hotkey"] = self._ov_hotkey.text().strip() or "Ctrl+Shift+O"
        self._settings["overlay_position"] = str(self._ov_pos.currentData() or "top-left")
        self._settings["overlay_opacity"] = int(self._ov_opacity.value())
        self._settings["overlay_auto_game"] = self._ov_auto_game.isChecked()
        self._settings["cpu_warn_temp"] = int(self._cpu_warn.value())
        self._settings["cpu_hot_temp"] = max(int(self._cpu_warn.value()) + 1, int(self._cpu_hot.value()))
        self._settings["gpu_warn_temp"] = int(self._gpu_warn.value())
        self._settings["gpu_hot_temp"] = max(int(self._gpu_warn.value()) + 1, int(self._gpu_hot.value()))
        self._settings["ram_warn_percent"] = int(self._ram_warn.value())
        self._settings["alerts_enabled"] = self._alerts_enabled.isChecked()
        self._settings["games"] = games
        self._settings["minimize_to_tray"] = self._min_to_tray.isChecked()
        self._settings["start_minimized"] = self._start_min.isChecked()
        set_autostart(self._autostart.isChecked())
        self.accept()

    def updated_settings(self) -> dict[str, Any]:
        return self._settings
