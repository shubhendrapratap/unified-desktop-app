"""Settings dialog for game list, refresh targets, polling, and startup behavior."""

from __future__ import annotations

from typing import Any

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSpinBox,
    QTextEdit,
    QVBoxLayout,
)

from core.power import list_power_plans
from core.settings import is_autostart_enabled, set_autostart


class SettingsDialog(QDialog):
    def __init__(self, settings: dict[str, Any], parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Windows Tools — Settings")
        self.setModal(True)
        self.resize(440, 500)
        self._settings = dict(settings)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(12)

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
        self._poll_ms.setRange(500, 10000)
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

        games_label = QLabel("Games for Auto Gaming Profile (one .exe per line, case-insensitive):")
        games_label.setObjectName("muted")
        layout.addWidget(games_label)

        self._games_edit = QTextEdit()
        self._games_edit.setPlainText("\n".join(settings.get("games", [])))
        self._games_edit.setMinimumHeight(105)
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
            "Note: This app always requests Administrator privileges on launch so CPU "
            "temperature sensors work via LibreHardwareMonitorLib."
        )
        note.setObjectName("muted")
        note.setWordWrap(True)
        layout.addWidget(note)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(self.reject)
        save_btn = QPushButton("Save Settings")
        save_btn.setObjectName("primaryBtn")
        save_btn.clicked.connect(self._on_save)
        btn_row.addWidget(cancel_btn)
        btn_row.addWidget(save_btn)
        layout.addLayout(btn_row)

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
        self._settings["games"] = games
        self._settings["minimize_to_tray"] = self._min_to_tray.isChecked()
        self._settings["start_minimized"] = self._start_min.isChecked()
        set_autostart(self._autostart.isChecked())
        self.accept()

    def updated_settings(self) -> dict[str, Any]:
        return self._settings
