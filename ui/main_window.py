"""Main unified dashboard window combining display, brightness, power, monitoring, and automation."""

from __future__ import annotations

import threading
from typing import Any

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from core.automation import AutomationEngine, AutomationState
from core.brightness import BrightnessController, BrightnessState
from core.display import (
    DisplayInfo,
    get_current_hz,
    list_displays,
    set_refresh_rate,
)
from core.monitor import HardwareMonitor, TelemetrySnapshot
from core.power import get_active_plan, get_power_status, list_power_plans, set_power_plan
from core.settings import is_admin, relaunch_as_admin, save_settings
from ui.charts import SparklineChart
from ui.revert_dialog import RevertConfirmDialog
from ui.settings_dialog import SettingsDialog
from ui.theme import build_stylesheet, get_palette, resolve_theme, temp_color
from ui.tray import TrayController, build_app_icon


class _Signals(QObject):
    telemetry_ready = Signal(object)
    brightness_ready = Signal(object, str)
    automation_changed = Signal(object)


class MainWindow(QMainWindow):
    def __init__(self, settings: dict[str, Any]) -> None:
        super().__init__()
        self._settings = settings
        self._quitting = False
        self._signals = _Signals()
        self._signals.telemetry_ready.connect(self._apply_telemetry)
        self._signals.brightness_ready.connect(self._apply_brightness_state)
        self._signals.automation_changed.connect(self._apply_automation_state)

        self._displays: list[DisplayInfo] = []
        self._selected_device: str | None = None
        self._selected_is_primary: bool = True
        self._hz_buttons: dict[int, QPushButton] = {}
        self._current_brightness: int | None = None
        self._brightness_supported = False
        self._pending_brightness: int | None = None
        self._slider_dragging = False
        self._polling_busy = False
        self._last_telemetry: TelemetrySnapshot | None = None
        self._active_theme_name = resolve_theme(self._settings.get("theme", "system"))
        self._palette = get_palette(self._active_theme_name)

        # Core backends
        self._monitor = HardwareMonitor()
        self._brightness = BrightnessController()
        self._automation = AutomationEngine(
            self._settings,
            on_state_change=lambda st: self._signals.automation_changed.emit(st),
        )

        # Debounce timer for brightness writes so external monitors don't flicker
        self._bright_debounce = QTimer(self)
        self._bright_debounce.setSingleShot(True)
        self._bright_debounce.setInterval(120)
        self._bright_debounce.timeout.connect(self._flush_brightness_write)

        self._build_ui()
        self._init_tray()
        self._apply_theme(self._settings.get("theme", "system"), force=True)
        self._refresh_displays_and_power()
        self._apply_automation_state(self._automation.state)

        # Watch Windows light/dark theme changes when in "system" mode
        self._theme_timer = QTimer(self)
        self._theme_timer.setInterval(2000)
        self._theme_timer.timeout.connect(self._check_system_theme)
        self._theme_timer.start()

        # Telemetry timer
        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(max(500, int(self._settings.get("poll_interval_ms", 1500))))
        self._poll_timer.timeout.connect(self._request_telemetry)
        self._poll_timer.start()
        self._request_telemetry()

        # Start unified automation controller
        self._automation.start()

    # ------------------------------------------------------------------ UI Setup
    def _build_ui(self) -> None:
        self.setWindowTitle("Windows Tools")
        self.setWindowIcon(build_app_icon())
        self.resize(560, 740)
        self.setMinimumSize(500, 640)

        root = QWidget()
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(16, 14, 16, 14)
        outer.setSpacing(12)

        # Header row
        header = QHBoxLayout()
        header.setSpacing(8)
        title = QLabel("Windows Tools")
        title.setObjectName("title")
        header.addWidget(title)

        self._admin_badge = QLabel("ADMIN" if is_admin() else "NON-ADMIN")
        self._admin_badge.setObjectName("badgeAdmin" if is_admin() else "badgeWarn")
        header.addWidget(self._admin_badge)

        header.addStretch()

        if not is_admin():
            elevate_btn = QPushButton("Elevate")
            elevate_btn.setToolTip("Relaunch as Administrator for CPU temperature sensors")
            elevate_btn.clicked.connect(self._relaunch_admin)
            header.addWidget(elevate_btn)

        self._pin_btn = QPushButton("Pin")
        self._pin_btn.setCheckable(True)
        self._pin_btn.setToolTip("Keep window always on top")
        self._pin_btn.toggled.connect(self._toggle_always_on_top)
        header.addWidget(self._pin_btn)

        refresh_btn = QPushButton("Refresh")
        refresh_btn.setToolTip("Re-scan monitors, power plans, and brightness")
        refresh_btn.clicked.connect(self._refresh_displays_and_power)
        header.addWidget(refresh_btn)

        settings_btn = QPushButton("Settings")
        settings_btn.clicked.connect(self._open_settings)
        header.addWidget(settings_btn)

        outer.addLayout(header)

        # Display Controls Card
        disp_card = self._make_card()
        disp_layout = QVBoxLayout(disp_card)
        disp_layout.setContentsMargins(14, 12, 14, 12)
        disp_layout.setSpacing(10)

        disp_top = QHBoxLayout()
        sec_disp = QLabel("DISPLAY & POWER")
        sec_disp.setObjectName("sectionTitle")
        disp_top.addWidget(sec_disp)
        disp_top.addStretch()
        self._power_badge = QLabel("Power: ...")
        self._power_badge.setObjectName("badgeInfo")
        disp_top.addWidget(self._power_badge)
        disp_layout.addLayout(disp_top)

        # Monitor selector
        mon_row = QHBoxLayout()
        mon_label = QLabel("Monitor")
        mon_label.setObjectName("muted")
        mon_label.setFixedWidth(68)
        self._monitor_combo = QComboBox()
        self._monitor_combo.currentIndexChanged.connect(self._on_monitor_selected)
        mon_row.addWidget(mon_label)
        mon_row.addWidget(self._monitor_combo, 1)
        disp_layout.addLayout(mon_row)

        # Refresh rate pills
        hz_row = QHBoxLayout()
        hz_label = QLabel("Refresh")
        hz_label.setObjectName("muted")
        hz_label.setFixedWidth(68)
        hz_row.addWidget(hz_label)
        self._hz_container = QHBoxLayout()
        self._hz_container.setSpacing(6)
        hz_row.addLayout(self._hz_container, 1)
        disp_layout.addLayout(hz_row)

        # Brightness slider
        br_row = QHBoxLayout()
        br_label = QLabel("Brightness")
        br_label.setObjectName("muted")
        br_label.setFixedWidth(68)
        br_row.addWidget(br_label)

        self._bright_slider = QSlider(Qt.Orientation.Horizontal)
        self._bright_slider.setRange(0, 100)
        self._bright_slider.setEnabled(False)
        self._bright_slider.sliderPressed.connect(lambda: setattr(self, "_slider_dragging", True))
        self._bright_slider.sliderReleased.connect(self._on_slider_released)
        self._bright_slider.valueChanged.connect(self._on_brightness_changed)
        br_row.addWidget(self._bright_slider, 1)

        self._bright_value = QLabel("--%")
        self._bright_value.setFixedWidth(42)
        self._bright_value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        br_row.addWidget(self._bright_value)

        self._bright_backend = QLabel("...")
        self._bright_backend.setObjectName("muted")
        self._bright_backend.setFixedWidth(74)
        self._bright_backend.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        br_row.addWidget(self._bright_backend)
        disp_layout.addLayout(br_row)

        # Power plan selector
        plan_row = QHBoxLayout()
        plan_label = QLabel("Power Plan")
        plan_label.setObjectName("muted")
        plan_label.setFixedWidth(68)
        self._plan_combo = QComboBox()
        self._plan_combo.activated.connect(self._on_plan_activated)
        plan_row.addWidget(plan_label)
        plan_row.addWidget(self._plan_combo, 1)
        disp_layout.addLayout(plan_row)

        outer.addWidget(disp_card)

        # Monitoring Cards (CPU + GPU side-by-side)
        mon_grid = QGridLayout()
        mon_grid.setSpacing(12)

        # CPU Card
        cpu_card = self._make_card()
        cpu_l = QVBoxLayout(cpu_card)
        cpu_l.setContentsMargins(14, 12, 14, 12)
        cpu_l.setSpacing(6)

        cpu_head = QHBoxLayout()
        cpu_sec = QLabel("CPU")
        cpu_sec.setObjectName("sectionTitle")
        cpu_head.addWidget(cpu_sec)
        cpu_head.addStretch()
        self._cpu_clock_label = QLabel("-- GHz")
        self._cpu_clock_label.setObjectName("muted")
        cpu_head.addWidget(self._cpu_clock_label)
        cpu_l.addLayout(cpu_head)

        cpu_nums = QHBoxLayout()
        self._cpu_temp_label = QLabel("-- °C")
        self._cpu_temp_label.setObjectName("metricBig")
        self._cpu_usage_label = QLabel("--%")
        self._cpu_usage_label.setObjectName("metricMed")
        self._cpu_usage_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignBottom)
        cpu_nums.addWidget(self._cpu_temp_label)
        cpu_nums.addStretch()
        cpu_nums.addWidget(self._cpu_usage_label)
        cpu_l.addLayout(cpu_nums)

        self._cpu_note_label = QLabel("")
        self._cpu_note_label.setObjectName("muted")
        self._cpu_note_label.setWordWrap(True)
        cpu_l.addWidget(self._cpu_note_label)

        self._cpu_chart = SparklineChart(
            max_points=60, color=self._palette.accent, max_value=100.0, height=62
        )
        cpu_l.addWidget(self._cpu_chart)

        ram_head = QHBoxLayout()
        ram_title = QLabel("RAM")
        ram_title.setObjectName("muted")
        self._ram_label = QLabel("-- / -- GB")
        self._ram_label.setObjectName("muted")
        ram_head.addWidget(ram_title)
        ram_head.addStretch()
        ram_head.addWidget(self._ram_label)
        cpu_l.addLayout(ram_head)

        self._ram_bar = QProgressBar()
        self._ram_bar.setRange(0, 100)
        self._ram_bar.setTextVisible(False)
        cpu_l.addWidget(self._ram_bar)

        mon_grid.addWidget(cpu_card, 0, 0)

        # GPU Card
        gpu_card = self._make_card()
        gpu_l = QVBoxLayout(gpu_card)
        gpu_l.setContentsMargins(14, 12, 14, 12)
        gpu_l.setSpacing(6)

        gpu_head = QHBoxLayout()
        self._gpu_sec = QLabel("GPU")
        self._gpu_sec.setObjectName("sectionTitle")
        gpu_head.addWidget(self._gpu_sec)
        gpu_head.addStretch()
        self._gpu_power_label = QLabel("-- W")
        self._gpu_power_label.setObjectName("muted")
        gpu_head.addWidget(self._gpu_power_label)
        gpu_l.addLayout(gpu_head)

        gpu_nums = QHBoxLayout()
        self._gpu_temp_label = QLabel("-- °C")
        self._gpu_temp_label.setObjectName("metricBig")
        self._gpu_usage_label = QLabel("--%")
        self._gpu_usage_label.setObjectName("metricMed")
        self._gpu_usage_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignBottom)
        gpu_nums.addWidget(self._gpu_temp_label)
        gpu_nums.addStretch()
        gpu_nums.addWidget(self._gpu_usage_label)
        gpu_l.addLayout(gpu_nums)

        self._gpu_extra_label = QLabel("Detecting GPU...")
        self._gpu_extra_label.setObjectName("muted")
        gpu_l.addWidget(self._gpu_extra_label)

        self._gpu_chart = SparklineChart(
            max_points=60, color=self._palette.green, max_value=100.0, height=62
        )
        gpu_l.addWidget(self._gpu_chart)

        vram_head = QHBoxLayout()
        vram_title = QLabel("VRAM")
        vram_title.setObjectName("muted")
        self._vram_label = QLabel("-- / -- MB")
        self._vram_label.setObjectName("muted")
        vram_head.addWidget(vram_title)
        vram_head.addStretch()
        vram_head.addWidget(self._vram_label)
        gpu_l.addLayout(vram_head)

        self._vram_bar = QProgressBar()
        self._vram_bar.setRange(0, 100)
        self._vram_bar.setTextVisible(False)
        gpu_l.addWidget(self._vram_bar)

        mon_grid.addWidget(gpu_card, 0, 1)
        mon_grid.setColumnStretch(0, 1)
        mon_grid.setColumnStretch(1, 1)
        outer.addLayout(mon_grid)

        # Presets & Automation Card
        auto_card = self._make_card()
        auto_l = QVBoxLayout(auto_card)
        auto_l.setContentsMargins(14, 12, 14, 12)
        auto_l.setSpacing(10)

        preset_head = QHBoxLayout()
        sec_pre = QLabel("QUICK PRESETS & AUTOMATION")
        sec_pre.setObjectName("sectionTitle")
        preset_head.addWidget(sec_pre)
        preset_head.addStretch()
        self._auto_badge = QLabel("Idle")
        self._auto_badge.setObjectName("badgeInfo")
        preset_head.addWidget(self._auto_badge)
        auto_l.addLayout(preset_head)

        preset_row = QHBoxLayout()
        preset_row.setSpacing(8)
        for preset in self._settings.get("presets", []):
            btn = QPushButton(str(preset.get("name", "Preset")))
            btn.setToolTip(
                f"{preset.get('hz', '')} Hz · {preset.get('brightness', '')}% brightness"
            )
            btn.clicked.connect(lambda _checked=False, p=preset: self._apply_preset(p))
            preset_row.addWidget(btn)
        auto_l.addLayout(preset_row)

        checks_row = QHBoxLayout()
        checks_row.setSpacing(16)
        self._chk_auto_power = QCheckBox(
            f"Auto AC/Battery Hz ({self._settings.get('ac_hz', 144)}/{self._settings.get('battery_hz', 60)})"
        )
        self._chk_auto_power.setChecked(bool(self._settings.get("auto_power_hz", True)))
        self._chk_auto_power.toggled.connect(self._on_auto_toggle)
        checks_row.addWidget(self._chk_auto_power)

        self._chk_auto_game = QCheckBox("Auto Game Profile")
        self._chk_auto_game.setChecked(bool(self._settings.get("auto_game_profile", True)))
        self._chk_auto_game.toggled.connect(self._on_auto_toggle)
        checks_row.addWidget(self._chk_auto_game)
        checks_row.addStretch()

        self._pause_btn = QPushButton("Pause")
        self._pause_btn.setCheckable(True)
        self._pause_btn.toggled.connect(self._on_pause_toggled)
        checks_row.addWidget(self._pause_btn)
        auto_l.addLayout(checks_row)

        self._status_line = QLabel("Ready")
        self._status_line.setObjectName("muted")
        auto_l.addWidget(self._status_line)

        outer.addWidget(auto_card)
        outer.addStretch(1)

    @staticmethod
    def _make_card() -> QFrame:
        frame = QFrame()
        frame.setObjectName("card")
        return frame

    def _init_tray(self) -> None:
        self._tray = TrayController(
            on_show=self._restore_from_tray,
            on_set_hz=lambda hz: self._change_refresh_rate(hz, confirm=False),
            on_step_brightness=self._step_brightness,
            on_toggle_pause=self._on_pause_toggled,
            on_quit=self._quit_app,
            on_set_theme=self._set_theme_mode,
            current_theme=str(self._settings.get("theme", "system")).lower(),
            parent=self,
        )
        self._tray.show()

    # ------------------------------------------------------------------ Display / Power
    def _refresh_displays_and_power(self) -> None:
        self._displays = list_displays()
        prev_device = self._selected_device

        self._monitor_combo.blockSignals(True)
        self._monitor_combo.clear()
        selected_idx = 0
        for i, d in enumerate(self._displays):
            self._monitor_combo.addItem(d.label, d.device_name)
            if prev_device and d.device_name == prev_device:
                selected_idx = i
        if self._displays:
            self._monitor_combo.setCurrentIndex(selected_idx)
            chosen = self._displays[selected_idx]
            self._selected_device = chosen.device_name
            self._selected_is_primary = chosen.is_primary
            self._rebuild_hz_buttons(chosen)
            self._tray.update_hz_options(chosen.available_hz, chosen.current_hz)
        else:
            self._selected_device = None
            self._rebuild_hz_buttons(None)
        self._monitor_combo.blockSignals(False)

        # Power plans
        plans = list_power_plans()
        active_guid, _ = get_active_plan()
        self._plan_combo.blockSignals(True)
        self._plan_combo.clear()
        active_idx = 0
        for i, plan in enumerate(plans):
            self._plan_combo.addItem(plan.name, plan.guid)
            if (active_guid and plan.guid == active_guid) or plan.is_active:
                active_idx = i
        if plans:
            self._plan_combo.setCurrentIndex(active_idx)
        self._plan_combo.blockSignals(False)

        # Power status badge
        pwr = get_power_status()
        self._power_badge.setText(pwr.label)

        # Read brightness asynchronously for selected display
        if self._selected_device:
            self._fetch_brightness_async(self._selected_device, self._selected_is_primary)

    def _on_monitor_selected(self, idx: int) -> None:
        if idx < 0 or idx >= len(self._displays):
            return
        d = self._displays[idx]
        self._selected_device = d.device_name
        self._selected_is_primary = d.is_primary
        self._rebuild_hz_buttons(d)
        self._tray.update_hz_options(d.available_hz, d.current_hz)
        self._fetch_brightness_async(d.device_name, d.is_primary)

    def _clear_hz_buttons(self) -> None:
        while self._hz_container.count():
            item = self._hz_container.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()
        self._hz_buttons.clear()

    def _rebuild_hz_buttons(self, info: DisplayInfo | None) -> None:
        self._clear_hz_buttons()
        if info is None:
            self._hz_container.addWidget(QLabel("No active display found"))
            return

        # Keep pills compact (deduplicate close rates only? No — show all real modes up to 6 cleanly)
        for hz in info.available_hz:
            btn = QPushButton(f"{hz} Hz")
            btn.setProperty("active", "true" if hz == info.current_hz else "false")
            btn.style().unpolish(btn)
            btn.style().polish(btn)
            btn.clicked.connect(lambda _checked=False, target=hz: self._change_refresh_rate(target, confirm=True))
            self._hz_container.addWidget(btn)
            self._hz_buttons[hz] = btn
        self._hz_container.addStretch(1)

    def _change_refresh_rate(self, target_hz: int, confirm: bool = True) -> None:
        if not self._selected_device:
            return
        old_hz = get_current_hz(self._selected_device)
        if old_hz == target_hz:
            self._set_status(f"Already at {target_hz} Hz")
            return

        ok, msg = set_refresh_rate(target_hz, device_name=self._selected_device, test_first=True)
        if not ok:
            self._set_status(msg)
            QMessageBox.warning(self, "Refresh Rate Error", msg)
            return

        self._sync_hz_highlight(target_hz)
        self._set_status(f"Switched to {target_hz} Hz")

        if confirm and old_hz is not None and old_hz != target_hz:
            timeout_s = int(self._settings.get("confirm_revert_seconds", 15))
            dlg = RevertConfirmDialog(old_hz, target_hz, seconds=timeout_s, parent=self)
            if dlg.exec() != QDialog.DialogCode.Accepted:
                set_refresh_rate(old_hz, device_name=self._selected_device, test_first=False)
                self._sync_hz_highlight(old_hz)
                self._set_status(f"Reverted to {old_hz} Hz")
                return

        self._refresh_display_labels()

    def _sync_hz_highlight(self, current_hz: int) -> None:
        for hz, btn in self._hz_buttons.items():
            btn.setProperty("active", "true" if hz == current_hz else "false")
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        rates = sorted(self._hz_buttons.keys())
        self._tray.update_hz_options(rates, current_hz)

    def _refresh_display_labels(self) -> None:
        self._displays = list_displays()
        self._monitor_combo.blockSignals(True)
        for i, d in enumerate(self._displays):
            if i < self._monitor_combo.count():
                self._monitor_combo.setItemText(i, d.label)
            if d.device_name == self._selected_device:
                self._sync_hz_highlight(d.current_hz)
        self._monitor_combo.blockSignals(False)

    # ------------------------------------------------------------------ Brightness
    def _fetch_brightness_async(self, device_name: str, is_primary: bool) -> None:
        self._bright_backend.setText("Reading...")

        def _worker() -> None:
            st = self._brightness.get(device_name=device_name, is_primary=is_primary)
            self._signals.brightness_ready.emit(st, device_name)

        threading.Thread(target=_worker, daemon=True).start()

    def _apply_brightness_state(self, state: BrightnessState, device_name: str) -> None:
        if device_name != self._selected_device:
            return
        self._brightness_supported = state.supported
        self._tray.set_brightness_enabled(state.supported)
        if state.supported and state.level is not None:
            self._current_brightness = state.level
            self._bright_slider.setEnabled(True)
            if not self._slider_dragging:
                self._bright_slider.blockSignals(True)
                self._bright_slider.setValue(state.level)
                self._bright_slider.blockSignals(False)
                self._bright_value.setText(f"{state.level}%")
            self._bright_backend.setText(state.backend)
            self._bright_backend.setToolTip(state.detail)
        else:
            self._current_brightness = None
            self._bright_slider.setEnabled(False)
            self._bright_value.setText("N/A")
            self._bright_backend.setText("N/A")
            self._bright_backend.setToolTip(state.detail)

    def _on_brightness_changed(self, value: int) -> None:
        self._bright_value.setText(f"{value}%")
        self._pending_brightness = value
        self._bright_debounce.start()

    def _on_slider_released(self) -> None:
        self._slider_dragging = False
        if self._pending_brightness is not None:
            self._bright_debounce.stop()
            self._flush_brightness_write()

    def _flush_brightness_write(self) -> None:
        if self._pending_brightness is None or not self._selected_device:
            return
        level = self._pending_brightness
        self._pending_brightness = None
        dev = self._selected_device
        primary = self._selected_is_primary
        self._current_brightness = level

        def _worker() -> None:
            self._brightness.set(level, device_name=dev, is_primary=primary)

        threading.Thread(target=_worker, daemon=True).start()

    def _step_brightness(self, delta: int) -> None:
        if not self._brightness_supported or self._selected_device is None:
            return
        base = self._current_brightness if self._current_brightness is not None else self._bright_slider.value()
        target = max(0, min(100, base + delta))
        self._bright_slider.setValue(target)

    # ------------------------------------------------------------------ Power Plan / Presets
    def _on_plan_activated(self, idx: int) -> None:
        guid = self._plan_combo.itemData(idx)
        name = self._plan_combo.itemText(idx)
        if not guid:
            return
        if set_power_plan(str(guid)):
            self._set_status(f"Power plan set to {name}")
        else:
            self._set_status("Failed to change power plan")

    def _apply_preset(self, preset: dict[str, Any]) -> None:
        name = str(preset.get("name", "Preset"))
        hz = preset.get("hz")
        br = preset.get("brightness")
        plan = preset.get("plan")

        if hz and self._selected_device:
            self._change_refresh_rate(int(hz), confirm=False)
        if br is not None and self._brightness_supported:
            self._bright_slider.setValue(max(0, min(100, int(br))))
        if plan:
            if set_power_plan(str(plan)):
                for i in range(self._plan_combo.count()):
                    if str(self._plan_combo.itemData(i)).lower() == str(plan).lower():
                        self._plan_combo.setCurrentIndex(i)
                        break
        self._set_status(f"Applied preset: {name}")

    # ------------------------------------------------------------------ Telemetry
    def _request_telemetry(self) -> None:
        if self._polling_busy:
            return
        self._polling_busy = True

        def _worker() -> None:
            try:
                snap = self._monitor.read()
                self._signals.telemetry_ready.emit(snap)
            finally:
                self._polling_busy = False

        threading.Thread(target=_worker, daemon=True).start()

    def _apply_telemetry(self, snap: TelemetrySnapshot) -> None:
        self._last_telemetry = snap
        cpu = snap.cpu
        gpu = snap.gpu
        pal = self._palette
        cpu_warn = float(self._settings.get("cpu_warn_temp", 80))
        cpu_hot = float(self._settings.get("cpu_hot_temp", 95))
        gpu_warn = float(self._settings.get("gpu_warn_temp", 75))
        gpu_hot = float(self._settings.get("gpu_hot_temp", 85))

        # CPU
        if cpu.temp_c is not None:
            self._cpu_temp_label.setText(f"{cpu.temp_c:.0f} °C")
            self._cpu_temp_label.setStyleSheet(
                f"font-size: 28px; font-weight: 700; color: {temp_color(cpu.temp_c, cpu_warn, cpu_hot, pal)};"
            )
            self._cpu_note_label.setText("")
        else:
            self._cpu_temp_label.setText("N/A")
            self._cpu_temp_label.setStyleSheet(
                f"font-size: 28px; font-weight: 700; color: {pal.text_muted};"
            )
            self._cpu_note_label.setText(cpu.temp_note or "Sensor unavailable")

        self._cpu_usage_label.setText(f"{cpu.usage_percent:.0f}%")
        if cpu.freq_mhz:
            self._cpu_clock_label.setText(f"{cpu.freq_mhz / 1000.0:.2f} GHz")
        else:
            self._cpu_clock_label.setText("-- GHz")
        self._cpu_chart.push(cpu.usage_percent)

        self._ram_label.setText(f"{cpu.ram_used_gb:.1f} / {cpu.ram_total_gb:.1f} GB")
        self._ram_bar.setValue(int(round(cpu.ram_percent)))

        # GPU
        if gpu.available:
            short_name = gpu.name.replace("NVIDIA GeForce ", "").strip()
            self._gpu_sec.setText(f"GPU · {short_name}" if short_name else "GPU")
            if gpu.temp_c is not None:
                self._gpu_temp_label.setText(f"{gpu.temp_c:.0f} °C")
                self._gpu_temp_label.setStyleSheet(
                    f"font-size: 28px; font-weight: 700; color: {temp_color(gpu.temp_c, gpu_warn, gpu_hot, pal)};"
                )
            else:
                self._gpu_temp_label.setText("N/A")
                self._gpu_temp_label.setStyleSheet(
                    f"font-size: 28px; font-weight: 700; color: {pal.text_muted};"
                )
            self._gpu_usage_label.setText(
                f"{gpu.usage_percent:.0f}%" if gpu.usage_percent is not None else "--%"
            )
            if gpu.power_w is not None:
                self._gpu_power_label.setText(f"{gpu.power_w:.1f} W")
            else:
                self._gpu_power_label.setText("-- W")

            extras: list[str] = []
            if gpu.core_clock_mhz is not None:
                extras.append(f"{gpu.core_clock_mhz} MHz")
            if gpu.fan_percent is not None:
                extras.append(f"Fan {gpu.fan_percent}%")
            if gpu.source:
                extras.append(gpu.source)
            self._gpu_extra_label.setText(" · ".join(extras) if extras else "Active")

            self._gpu_chart.push(gpu.usage_percent)

            if gpu.vram_used_mb is not None and gpu.vram_total_mb:
                self._vram_label.setText(f"{gpu.vram_used_mb:.0f} / {gpu.vram_total_mb:.0f} MB")
                vram_pct = int(round(gpu.vram_used_mb * 100.0 / gpu.vram_total_mb))
                self._vram_bar.setValue(max(0, min(100, vram_pct)))
            else:
                self._vram_label.setText("-- / -- MB")
                self._vram_bar.setValue(0)
        else:
            self._gpu_sec.setText("GPU")
            self._gpu_temp_label.setText("N/A")
            self._gpu_temp_label.setStyleSheet(
                f"font-size: 28px; font-weight: 700; color: {pal.text_muted};"
            )
            self._gpu_usage_label.setText("--%")
            self._gpu_extra_label.setText(gpu.note or "No GPU detected")
            self._gpu_chart.push(0.0)

        # Keep power badge & tray tooltip live
        pwr = get_power_status()
        self._power_badge.setText(pwr.label)
        cur_hz = get_current_hz(self._selected_device) if self._selected_device else None
        cpu_txt = f"{cpu.temp_c:.0f}°C " if cpu.temp_c is not None else ""
        gpu_txt = f"{gpu.temp_c:.0f}°C " if gpu.temp_c is not None else ""
        hz_txt = f" | {cur_hz} Hz" if cur_hz else ""
        self._tray.setToolTip(
            f"CPU {cpu_txt}{cpu.usage_percent:.0f}% | GPU {gpu_txt}"
            f"{gpu.usage_percent or 0:.0f}%{hz_txt}"
        )

    # ------------------------------------------------------------------ Automation
    def _on_auto_toggle(self) -> None:
        self._settings["auto_power_hz"] = self._chk_auto_power.isChecked()
        self._settings["auto_game_profile"] = self._chk_auto_game.isChecked()
        save_settings(self._settings)
        self._automation.update_settings(self._settings)

    def _on_pause_toggled(self, paused: bool) -> None:
        self._pause_btn.blockSignals(True)
        self._pause_btn.setChecked(paused)
        self._pause_btn.setText("Resume" if paused else "Pause")
        self._pause_btn.blockSignals(False)
        self._tray.set_paused(paused)
        self._automation.set_paused(paused)

    def _apply_automation_state(self, st: AutomationState) -> None:
        badge_map = {
            "paused": ("PAUSED", "badgeWarn"),
            "gaming": ("GAMING", "badgeAdmin"),
            "ac": ("AC AUTO", "badgeInfo"),
            "battery": ("BATTERY", "badgeWarn"),
            "idle": ("IDLE", "badgeInfo"),
        }
        text, obj = badge_map.get(st.mode, ("IDLE", "badgeInfo"))
        self._auto_badge.setText(text)
        self._auto_badge.setObjectName(obj)
        self._auto_badge.style().unpolish(self._auto_badge)
        self._auto_badge.style().polish(self._auto_badge)
        self._set_status(st.last_action)

        # Keep Hz highlight fresh when automation switches rates
        if self._selected_device:
            hz = get_current_hz(self._selected_device)
            if hz is not None:
                self._sync_hz_highlight(hz)

    # ------------------------------------------------------------------ Window Actions
    def _set_theme_mode(self, mode: str) -> None:
        self._settings["theme"] = mode
        save_settings(self._settings)
        self._tray.set_theme_checked(mode)
        self._apply_theme(mode, force=True)
        label = "System (Auto)" if mode == "system" else mode.capitalize()
        self._set_status(f"Appearance set to {label}")

    def _check_system_theme(self) -> None:
        mode = str(self._settings.get("theme", "system")).lower()
        if mode != "system":
            return
        resolved = resolve_theme("system")
        if resolved != self._active_theme_name:
            self._apply_theme("system", force=True)

    def _apply_theme(self, mode: str, force: bool = False) -> None:
        resolved = resolve_theme(mode)
        if not force and resolved == self._active_theme_name:
            return
        self._active_theme_name = resolved
        pal = get_palette(resolved)
        self._palette = pal
        is_light = resolved == "light"

        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(build_stylesheet(pal))

        icon = build_app_icon(color_hex=pal.accent, is_light=is_light)
        self.setWindowIcon(icon)
        if hasattr(self, "_tray"):
            self._tray.setIcon(icon)
            self._tray.set_theme_checked(str(mode).lower())

        self._cpu_chart.set_theme(pal.bg_chart, pal.chart_border, pal.chart_grid, pal.accent)
        self._gpu_chart.set_theme(pal.bg_chart, pal.chart_border, pal.chart_grid, pal.green)

        if self._last_telemetry is not None:
            self._apply_telemetry(self._last_telemetry)

    def _open_settings(self) -> None:
        dlg = SettingsDialog(self._settings, parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._settings = dlg.updated_settings()
            save_settings(self._settings)
            self._automation.update_settings(self._settings)
            self._poll_timer.setInterval(
                max(500, int(self._settings.get("poll_interval_ms", 1500)))
            )
            self._chk_auto_power.setText(
                f"Auto AC/Battery Hz ({self._settings.get('ac_hz', 144)}/{self._settings.get('battery_hz', 60)})"
            )
            self._apply_theme(str(self._settings.get("theme", "system")), force=True)
            self._set_status("Settings saved")

    def _toggle_always_on_top(self, checked: bool) -> None:
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, checked)
        self.show()

    def _relaunch_admin(self) -> None:
        if relaunch_as_admin():
            self._quit_app()

    def _set_status(self, text: str) -> None:
        self._status_line.setText(text)

    def _restore_from_tray(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def closeEvent(self, event: QCloseEvent) -> None:
        if not self._quitting and bool(self._settings.get("minimize_to_tray", True)):
            event.ignore()
            self.hide()
            self._tray.showMessage(
                "Windows Tools",
                "Still running in the system tray.",
                self._tray.MessageIcon.Information,
                1800,
            )
            return
        self._cleanup()
        event.accept()

    def _quit_app(self) -> None:
        self._quitting = True
        self._cleanup()
        QApplication.instance().quit()

    def _cleanup(self) -> None:
        self._poll_timer.stop()
        self._theme_timer.stop()
        self._bright_debounce.stop()
        self._automation.stop()
        self._brightness.close()
        self._monitor.close()
        self._tray.hide()
