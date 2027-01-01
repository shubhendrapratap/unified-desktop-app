"""Tabbed System Tools dialog: Processes, Startup, Battery & Drives Health, Network & Fix."""

from __future__ import annotations

import threading
from typing import Callable

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from core.health import (
    BatteryHealth,
    SystemOverview,
    get_system_overview,
    open_battery_report,
    read_battery_health,
)
from core.monitor import (
    HardwareMonitor,
    ProcessUsage,
    StorageDriveHealth,
    get_top_processes,
    terminate_process,
)
from core.netfix import (
    NetSpeedMeter,
    PingResult,
    flush_dns,
    format_speed,
    restart_explorer,
    run_command_streaming,
    run_network_diagnostics,
)
from core.settings import is_admin
from core.startup import (
    StartupEntry,
    list_startup_entries,
    open_startup_location,
    remove_startup_entry,
    set_startup_enabled,
)


class _ToolsSignals(QObject):
    procs_ready = Signal(object)
    startup_ready = Signal(object)
    health_ready = Signal(object, object, object)
    ping_ready = Signal(object)
    cmd_line = Signal(str)
    cmd_done = Signal(str, int)


class _NumericItem(QTableWidgetItem):
    def __init__(self, text: str, sort_value: float) -> None:
        super().__init__(text)
        self._sort_value = sort_value

    def __lt__(self, other: QTableWidgetItem) -> bool:
        if isinstance(other, _NumericItem):
            return self._sort_value < other._sort_value
        return super().__lt__(other)


class SystemToolsDialog(QDialog):
    """Unified dialog housing Processes, Startup Manager, Health, and Network & Quick Fixes."""

    def __init__(
        self,
        monitor: HardwareMonitor,
        initial_tab: int = 0,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Windows Tools — System Tools")
        self.setModal(False)
        self.resize(700, 620)
        self.setMinimumSize(580, 500)

        self._monitor = monitor
        self._signals = _ToolsSignals()
        self._signals.procs_ready.connect(self._apply_processes)
        self._signals.startup_ready.connect(self._apply_startup)
        self._signals.health_ready.connect(self._apply_health)
        self._signals.ping_ready.connect(self._apply_ping)
        self._signals.cmd_line.connect(self._append_fix_log)
        self._signals.cmd_done.connect(self._on_fix_done)

        self._proc_sort = "cpu"
        self._proc_busy = False
        self._procs: list[ProcessUsage] = []
        self._startup_entries: list[StartupEntry] = []
        self._net_meter = NetSpeedMeter()
        self._fix_running = False
        self._fix_cancel = threading.Event()

        self._build_ui()

        self._proc_timer = QTimer(self)
        self._proc_timer.setInterval(2000)
        self._proc_timer.timeout.connect(self._on_live_tick)
        self._proc_timer.start()

        self._tabs.setCurrentIndex(max(0, min(3, initial_tab)))
        self._refresh_processes()
        self._refresh_startup()
        self._refresh_health()

    def set_tab(self, index: int) -> None:
        self._tabs.setCurrentIndex(max(0, min(3, index)))

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 14, 16, 14)
        outer.setSpacing(10)

        self._tabs = QTabWidget()
        self._tabs.addTab(self._build_processes_tab(), "Processes")
        self._tabs.addTab(self._build_startup_tab(), "Startup")
        self._tabs.addTab(self._build_health_tab(), "Battery & Drives")
        self._tabs.addTab(self._build_netfix_tab(), "Network & Fix")
        self._tabs.currentChanged.connect(self._on_tab_changed)
        outer.addWidget(self._tabs, 1)

        bottom = QHBoxLayout()
        bottom.addStretch()
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.close)
        bottom.addWidget(close_btn)
        outer.addLayout(bottom)

    # ------------------------------------------------------------------ Tab 1: Processes
    def _build_processes_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(10, 12, 10, 10)
        layout.setSpacing(10)

        bar = QHBoxLayout()
        bar.setSpacing(6)
        lbl = QLabel("Top Resource Hogs")
        lbl.setObjectName("sectionTitle")
        bar.addWidget(lbl)
        bar.addStretch()

        self._sort_cpu_btn = QPushButton("Sort: CPU")
        self._sort_cpu_btn.setProperty("active", "true")
        self._sort_cpu_btn.clicked.connect(lambda: self._set_proc_sort("cpu"))
        bar.addWidget(self._sort_cpu_btn)

        self._sort_ram_btn = QPushButton("Sort: RAM")
        self._sort_ram_btn.setProperty("active", "false")
        self._sort_ram_btn.clicked.connect(lambda: self._set_proc_sort("ram"))
        bar.addWidget(self._sort_ram_btn)

        ref_btn = QPushButton("Refresh")
        ref_btn.clicked.connect(self._refresh_processes)
        bar.addWidget(ref_btn)
        layout.addLayout(bar)

        self._proc_table = QTableWidget(0, 5)
        self._proc_table.setHorizontalHeaderLabels(["Process", "PID", "CPU %", "RAM", "State"])
        self._proc_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._proc_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._proc_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._proc_table.verticalHeader().setVisible(False)
        hdr = self._proc_table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for col in (1, 2, 3, 4):
            hdr.setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)
        self._proc_table.itemSelectionChanged.connect(self._update_end_task_btn)
        layout.addWidget(self._proc_table, 1)

        foot = QHBoxLayout()
        self._proc_status = QLabel("Critical Windows processes are protected from accidental termination.")
        self._proc_status.setObjectName("muted")
        foot.addWidget(self._proc_status, 1)

        self._end_task_btn = QPushButton("End Task")
        self._end_task_btn.setObjectName("dangerBtn")
        self._end_task_btn.setEnabled(False)
        self._end_task_btn.clicked.connect(self._end_selected_process)
        foot.addWidget(self._end_task_btn)
        layout.addLayout(foot)

        return tab

    # ------------------------------------------------------------------ Tab 2: Startup
    def _build_startup_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(10, 12, 10, 10)
        layout.setSpacing(10)

        bar = QHBoxLayout()
        lbl = QLabel("Startup Apps (Registry & Startup Folders)")
        lbl.setObjectName("sectionTitle")
        bar.addWidget(lbl)
        bar.addStretch()
        ref_btn = QPushButton("Refresh")
        ref_btn.clicked.connect(self._refresh_startup)
        bar.addWidget(ref_btn)
        layout.addLayout(bar)

        self._startup_table = QTableWidget(0, 4)
        self._startup_table.setHorizontalHeaderLabels(["Status", "Name", "Source", "Command / Path"])
        self._startup_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._startup_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._startup_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._startup_table.verticalHeader().setVisible(False)
        hdr = self._startup_table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self._startup_table.itemSelectionChanged.connect(self._update_startup_buttons)
        layout.addWidget(self._startup_table, 1)

        foot = QHBoxLayout()
        self._startup_status = QLabel("Toggling uses Windows' native StartupApproved flags (reversible).")
        self._startup_status.setObjectName("muted")
        foot.addWidget(self._startup_status, 1)

        self._startup_toggle_btn = QPushButton("Disable")
        self._startup_toggle_btn.setEnabled(False)
        self._startup_toggle_btn.clicked.connect(self._toggle_selected_startup)
        foot.addWidget(self._startup_toggle_btn)

        self._startup_loc_btn = QPushButton("Open Location")
        self._startup_loc_btn.setEnabled(False)
        self._startup_loc_btn.clicked.connect(self._open_selected_startup_location)
        foot.addWidget(self._startup_loc_btn)

        self._startup_del_btn = QPushButton("Delete")
        self._startup_del_btn.setObjectName("dangerBtn")
        self._startup_del_btn.setEnabled(False)
        self._startup_del_btn.clicked.connect(self._delete_selected_startup)
        foot.addWidget(self._startup_del_btn)
        layout.addLayout(foot)

        return tab

    # ------------------------------------------------------------------ Tab 3: Health
    def _build_health_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(10, 12, 10, 10)
        layout.setSpacing(10)

        # System overview card
        sys_card = QFrame()
        sys_card.setObjectName("card")
        sys_l = QHBoxLayout(sys_card)
        sys_l.setContentsMargins(14, 10, 14, 10)
        self._sys_overview_lbl = QLabel("Loading system overview...")
        self._sys_overview_lbl.setWordWrap(True)
        sys_l.addWidget(self._sys_overview_lbl, 1)
        ref_btn = QPushButton("Refresh")
        ref_btn.clicked.connect(self._refresh_health)
        sys_l.addWidget(ref_btn)
        layout.addWidget(sys_card)

        # Battery card
        bat_card = QFrame()
        bat_card.setObjectName("card")
        bat_l = QVBoxLayout(bat_card)
        bat_l.setContentsMargins(14, 12, 14, 12)
        bat_l.setSpacing(8)

        bat_head = QHBoxLayout()
        bat_title = QLabel("BATTERY HEALTH")
        bat_title.setObjectName("sectionTitle")
        bat_head.addWidget(bat_title)
        bat_head.addStretch()
        self._bat_badge = QLabel("...")
        self._bat_badge.setObjectName("badgeInfo")
        bat_head.addWidget(self._bat_badge)
        bat_l.addLayout(bat_head)

        self._bat_bar = QProgressBar()
        self._bat_bar.setRange(0, 100)
        self._bat_bar.setTextVisible(False)
        bat_l.addWidget(self._bat_bar)

        bat_foot = QHBoxLayout()
        self._bat_detail = QLabel("Checking battery sensors...")
        self._bat_detail.setObjectName("muted")
        self._bat_detail.setWordWrap(True)
        bat_foot.addWidget(self._bat_detail, 1)

        rep_btn = QPushButton("Open Battery Report")
        rep_btn.clicked.connect(self._open_bat_report)
        bat_foot.addWidget(rep_btn)
        bat_l.addLayout(bat_foot)
        layout.addWidget(bat_card)

        # Storage drives card
        drv_lbl = QLabel("STORAGE DRIVES (SMART / LHM)")
        drv_lbl.setObjectName("sectionTitle")
        layout.addWidget(drv_lbl)

        self._storage_table = QTableWidget(0, 5)
        self._storage_table.setHorizontalHeaderLabels(["Drive", "Temp", "Health", "Used %", "Written"])
        self._storage_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._storage_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._storage_table.verticalHeader().setVisible(False)
        shdr = self._storage_table.horizontalHeader()
        shdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for col in (1, 2, 3, 4):
            shdr.setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)
        layout.addWidget(self._storage_table, 1)

        self._health_note = QLabel(
            "Drive SMART temperatures & wear are read natively via Windows Storage CIM (or LHM when available) using Administrator privileges."
        )
        self._health_note.setObjectName("muted")
        self._health_note.setWordWrap(True)
        layout.addWidget(self._health_note)

        return tab

    # ------------------------------------------------------------------ Tab 4: Network & Fix
    def _build_netfix_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(10, 12, 10, 10)
        layout.setSpacing(10)

        # Network throughput card
        net_card = QFrame()
        net_card.setObjectName("card")
        net_l = QVBoxLayout(net_card)
        net_l.setContentsMargins(14, 10, 14, 10)
        net_l.setSpacing(8)

        net_top = QHBoxLayout()
        net_sec = QLabel("NETWORK DIAGNOSTICS")
        net_sec.setObjectName("sectionTitle")
        net_top.addWidget(net_sec)
        net_top.addStretch()
        self._net_speed_lbl = QLabel("↓ 0 KB/s   ↑ 0 KB/s")
        self._net_speed_lbl.setObjectName("badgeInfo")
        net_top.addWidget(self._net_speed_lbl)
        net_l.addLayout(net_top)

        self._ping_lbl = QLabel("Click 'Run Ping Test' to check Router, Internet (1.1.1.1), and DNS.")
        self._ping_lbl.setObjectName("muted")
        self._ping_lbl.setWordWrap(True)
        net_l.addWidget(self._ping_lbl)

        net_btns = QHBoxLayout()
        net_btns.setSpacing(8)
        self._ping_btn = QPushButton("Run Ping Test")
        self._ping_btn.setObjectName("primaryBtn")
        self._ping_btn.clicked.connect(self._run_ping)
        net_btns.addWidget(self._ping_btn)

        flush_btn = QPushButton("Flush DNS")
        flush_btn.clicked.connect(self._do_flush_dns)
        net_btns.addWidget(flush_btn)

        exp_btn = QPushButton("Restart Explorer")
        exp_btn.setToolTip("Fixes frozen taskbar, tray icons, or shell glitches")
        exp_btn.clicked.connect(self._do_restart_explorer)
        net_btns.addWidget(exp_btn)
        net_btns.addStretch()
        net_l.addLayout(net_btns)
        layout.addWidget(net_card)

        # System repair tools
        rep_sec = QLabel("WINDOWS SYSTEM REPAIR")
        rep_sec.setObjectName("sectionTitle")
        layout.addWidget(rep_sec)

        rep_btns = QHBoxLayout()
        rep_btns.setSpacing(8)
        self._dism_check_btn = QPushButton("DISM CheckHealth")
        self._dism_check_btn.clicked.connect(
            lambda: self._run_repair(
                "DISM CheckHealth",
                ["dism.exe", "/Online", "/Cleanup-Image", "/CheckHealth"],
            )
        )
        rep_btns.addWidget(self._dism_check_btn)

        self._sfc_btn = QPushButton("Run sfc /scannow")
        self._sfc_btn.clicked.connect(
            lambda: self._run_repair("SFC /scannow", ["sfc.exe", "/scannow"])
        )
        rep_btns.addWidget(self._sfc_btn)

        self._dism_restore_btn = QPushButton("DISM RestoreHealth")
        self._dism_restore_btn.clicked.connect(
            lambda: self._run_repair(
                "DISM RestoreHealth",
                ["dism.exe", "/Online", "/Cleanup-Image", "/RestoreHealth"],
            )
        )
        rep_btns.addWidget(self._dism_restore_btn)
        rep_btns.addStretch()

        self._fix_stop_btn = QPushButton("Stop")
        self._fix_stop_btn.setEnabled(False)
        self._fix_stop_btn.clicked.connect(self._cancel_repair)
        rep_btns.addWidget(self._fix_stop_btn)
        layout.addLayout(rep_btns)

        self._fix_log = QPlainTextEdit()
        self._fix_log.setReadOnly(True)
        self._fix_log.setPlaceholderText("Command output and quick fix results will appear here...")
        layout.addWidget(self._fix_log, 1)

        if not is_admin():
            warn = QLabel("Note: SFC and DISM require Administrator privileges.")
            warn.setObjectName("muted")
            layout.addWidget(warn)

        return tab

    # ------------------------------------------------------------------ Live tick
    def _on_tab_changed(self, idx: int) -> None:
        if idx == 0:
            self._refresh_processes()
        elif idx == 1:
            self._refresh_startup()
        elif idx == 2:
            self._refresh_health()

    def _on_live_tick(self) -> None:
        if not self.isVisible():
            return
        speed = self._net_meter.sample()
        self._net_speed_lbl.setText(f"↓ {format_speed(speed.down_bps)}   ↑ {format_speed(speed.up_bps)}")
        if self._tabs.currentIndex() == 0:
            self._refresh_processes()

    # ------------------------------------------------------------------ Processes logic
    def _set_proc_sort(self, sort_by: str) -> None:
        self._proc_sort = sort_by
        self._sort_cpu_btn.setProperty("active", "true" if sort_by == "cpu" else "false")
        self._sort_ram_btn.setProperty("active", "true" if sort_by == "ram" else "false")
        for b in (self._sort_cpu_btn, self._sort_ram_btn):
            b.style().unpolish(b)
            b.style().polish(b)
        self._refresh_processes()

    def _refresh_processes(self) -> None:
        if self._proc_busy:
            return
        self._proc_busy = True
        sort_by = self._proc_sort

        def _worker() -> None:
            try:
                rows = get_top_processes(limit=20, sort_by=sort_by)
                self._signals.procs_ready.emit(rows)
            finally:
                self._proc_busy = False

        threading.Thread(target=_worker, daemon=True).start()

    def _apply_processes(self, rows: list[ProcessUsage]) -> None:
        selected_pid = self._selected_pid()
        self._procs = rows
        self._proc_table.setRowCount(len(rows))
        reselect_row = -1
        for r, p in enumerate(rows):
            name_txt = f"{p.name} (protected)" if p.protected else p.name
            n_item = QTableWidgetItem(name_txt)
            n_item.setData(Qt.ItemDataRole.UserRole, p.pid)
            pid_item = _NumericItem(str(p.pid), float(p.pid))
            pid_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            cpu_item = _NumericItem(f"{p.cpu_percent:.1f}%", p.cpu_percent)
            cpu_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            ram_item = _NumericItem(f"{p.memory_mb:.0f} MB", p.memory_mb)
            ram_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            st_item = QTableWidgetItem(p.status or "running")
            self._proc_table.setItem(r, 0, n_item)
            self._proc_table.setItem(r, 1, pid_item)
            self._proc_table.setItem(r, 2, cpu_item)
            self._proc_table.setItem(r, 3, ram_item)
            self._proc_table.setItem(r, 4, st_item)
            if selected_pid is not None and p.pid == selected_pid:
                reselect_row = r
        if reselect_row >= 0:
            self._proc_table.selectRow(reselect_row)
        self._update_end_task_btn()

    def _selected_pid(self) -> int | None:
        row = self._proc_table.currentRow()
        if row < 0:
            return None
        item = self._proc_table.item(row, 0)
        if item is None:
            return None
        val = item.data(Qt.ItemDataRole.UserRole)
        return int(val) if val is not None else None

    def _selected_process(self) -> ProcessUsage | None:
        pid = self._selected_pid()
        if pid is None:
            return None
        for p in self._procs:
            if p.pid == pid:
                return p
        return None

    def _update_end_task_btn(self) -> None:
        proc = self._selected_process()
        self._end_task_btn.setEnabled(proc is not None and not proc.protected)

    def _end_selected_process(self) -> None:
        proc = self._selected_process()
        if proc is None:
            return
        reply = QMessageBox.question(
            self,
            "End Task",
            f"Terminate '{proc.name}' (PID {proc.pid})?\n\nUnsaved work in that app may be lost.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        ok, msg = terminate_process(proc.pid)
        self._proc_status.setText(msg)
        if not ok:
            QMessageBox.warning(self, "End Task", msg)
        self._refresh_processes()

    # ------------------------------------------------------------------ Startup logic
    def _refresh_startup(self) -> None:
        def _worker() -> None:
            self._signals.startup_ready.emit(list_startup_entries())

        threading.Thread(target=_worker, daemon=True).start()

    def _apply_startup(self, entries: list[StartupEntry]) -> None:
        self._startup_entries = entries
        self._startup_table.setRowCount(len(entries))
        enabled_count = 0
        for r, entry in enumerate(entries):
            if entry.enabled:
                enabled_count += 1
            st_item = QTableWidgetItem("Enabled" if entry.enabled else "Disabled")
            name_item = QTableWidgetItem(entry.name)
            name_item.setData(Qt.ItemDataRole.UserRole, r)
            src_item = QTableWidgetItem(entry.source)
            cmd_item = QTableWidgetItem(entry.command)
            cmd_item.setToolTip(entry.command)
            self._startup_table.setItem(r, 0, st_item)
            self._startup_table.setItem(r, 1, name_item)
            self._startup_table.setItem(r, 2, src_item)
            self._startup_table.setItem(r, 3, cmd_item)
        self._startup_status.setText(
            f"{enabled_count} enabled / {len(entries)} total startup entries."
        )
        self._update_startup_buttons()

    def _selected_startup(self) -> StartupEntry | None:
        row = self._startup_table.currentRow()
        if row < 0:
            return None
        item = self._startup_table.item(row, 1)
        if item is None:
            return None
        idx = item.data(Qt.ItemDataRole.UserRole)
        if idx is None or not (0 <= int(idx) < len(self._startup_entries)):
            return None
        return self._startup_entries[int(idx)]

    def _update_startup_buttons(self) -> None:
        entry = self._selected_startup()
        has = entry is not None
        self._startup_toggle_btn.setEnabled(has)
        self._startup_loc_btn.setEnabled(has)
        self._startup_del_btn.setEnabled(has)
        if entry is not None:
            self._startup_toggle_btn.setText("Disable" if entry.enabled else "Enable")

    def _toggle_selected_startup(self) -> None:
        entry = self._selected_startup()
        if entry is None:
            return
        ok, msg = set_startup_enabled(entry, not entry.enabled)
        self._startup_status.setText(msg)
        if not ok:
            QMessageBox.warning(self, "Startup Manager", msg)
        self._refresh_startup()

    def _open_selected_startup_location(self) -> None:
        entry = self._selected_startup()
        if entry is None:
            return
        if not open_startup_location(entry):
            QMessageBox.information(self, "Open Location", "Could not locate that executable or folder.")

    def _delete_selected_startup(self) -> None:
        entry = self._selected_startup()
        if entry is None:
            return
        reply = QMessageBox.question(
            self,
            "Delete Startup Entry",
            f"Permanently delete '{entry.name}' from {entry.source}?\n\n"
            "Tip: Use 'Disable' instead if you might want to re-enable it later.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        ok, msg = remove_startup_entry(entry)
        self._startup_status.setText(msg)
        if not ok:
            QMessageBox.warning(self, "Delete Startup Entry", msg)
        self._refresh_startup()

    # ------------------------------------------------------------------ Health logic
    def _refresh_health(self) -> None:
        def _worker() -> None:
            overview = get_system_overview()
            bat = read_battery_health()
            drives = self._monitor.read_storage_health()
            self._signals.health_ready.emit(overview, bat, drives)

        threading.Thread(target=_worker, daemon=True).start()

    def _apply_health(
        self,
        overview: SystemOverview,
        bat: BatteryHealth,
        drives: list[StorageDriveHealth],
    ) -> None:
        self._sys_overview_lbl.setText(
            f"{overview.os_name}  ·  "
            f"{overview.cpu_cores_physical}C/{overview.cpu_cores_logical}T  ·  "
            f"{overview.ram_total_gb:.1f} GB RAM  ·  Uptime: {overview.uptime_text}"
        )

        if bat.present:
            hp = bat.health_percent
            wear = bat.wear_percent
            if hp is not None:
                self._bat_bar.setValue(int(round(hp)))
                badge_name = "badgeAdmin" if hp >= 80 else ("badgeWarn" if hp >= 60 else "badgeWarn")
                self._bat_badge.setText(f"{hp:.0f}% health")
                self._bat_badge.setObjectName(badge_name)
                self._bat_badge.style().unpolish(self._bat_badge)
                self._bat_badge.style().polish(self._bat_badge)
            else:
                self._bat_bar.setValue(0)
                self._bat_badge.setText("Present")

            parts: list[str] = []
            if bat.design_capacity_mwh and bat.full_charge_capacity_mwh:
                parts.append(
                    f"Capacity: {bat.full_charge_capacity_mwh:,} / {bat.design_capacity_mwh:,} mWh"
                )
            if wear is not None:
                parts.append(f"Wear: {wear:.1f}%")
            if bat.cycle_count:
                parts.append(f"Cycles: {bat.cycle_count}")
            pw = bat.power_watts
            if pw is not None:
                verb = "Charging" if pw > 0 else "Discharging"
                parts.append(f"{verb}: {abs(pw):.1f} W")
            self._bat_detail.setText("  ·  ".join(parts) if parts else "Battery detected.")
        else:
            self._bat_bar.setValue(0)
            self._bat_badge.setText("No battery")
            self._bat_detail.setText(bat.note or "Desktop or AC-only system.")

        self._storage_table.setRowCount(len(drives))
        for r, d in enumerate(drives):
            t_txt = f"{d.temp_c:.0f} °C" if d.temp_c is not None else "N/A"
            h_txt = f"{d.remaining_life_percent:.0f}%" if d.remaining_life_percent is not None else "N/A"
            u_txt = f"{d.used_space_percent:.0f}%" if d.used_space_percent is not None else "N/A"
            w_txt = f"{d.data_written_gb:,.0f} GB" if d.data_written_gb is not None else "N/A"
            self._storage_table.setItem(r, 0, QTableWidgetItem(d.name))
            self._storage_table.setItem(r, 1, QTableWidgetItem(t_txt))
            self._storage_table.setItem(r, 2, QTableWidgetItem(h_txt))
            self._storage_table.setItem(r, 3, QTableWidgetItem(u_txt))
            self._storage_table.setItem(r, 4, QTableWidgetItem(w_txt))
        if not drives:
            self._health_note.setText(
                "No SMART storage sensors exposed (ensure LibreHardwareMonitorLib.dll is loaded with Admin rights)."
            )

    def _open_bat_report(self) -> None:
        ok, msg = open_battery_report()
        if not ok:
            QMessageBox.warning(self, "Battery Report", msg)

    # ------------------------------------------------------------------ Network & Fix logic
    def _run_ping(self) -> None:
        self._ping_btn.setEnabled(False)
        self._ping_lbl.setText("Running diagnostics (Router, 1.1.1.1, dns.google)...")

        def _worker() -> None:
            self._signals.ping_ready.emit(run_network_diagnostics())

        threading.Thread(target=_worker, daemon=True).start()

    def _apply_ping(self, results: list[PingResult]) -> None:
        self._ping_btn.setEnabled(True)
        lines = []
        for res in results:
            dot = "OK" if res.reachable else "FAIL"
            lines.append(f"[{dot}] {res.label} ({res.target}): {res.summary}")
        self._ping_lbl.setText("   ·   ".join(lines))
        self._append_fix_log("=== Ping Test ===")
        for line in lines:
            self._append_fix_log(line)

    def _do_flush_dns(self) -> None:
        ok, msg = flush_dns()
        self._append_fix_log(f"=== Flush DNS ({'OK' if ok else 'Failed'}) ===\n{msg}")

    def _do_restart_explorer(self) -> None:
        reply = QMessageBox.question(
            self,
            "Restart Windows Explorer",
            "Restart explorer.exe? The taskbar and open Explorer windows will blink briefly.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        ok, msg = restart_explorer()
        self._append_fix_log(f"=== Restart Explorer ({'OK' if ok else 'Failed'}) ===\n{msg}")

    def _set_repair_busy(self, busy: bool) -> None:
        self._fix_running = busy
        for b in (self._dism_check_btn, self._sfc_btn, self._dism_restore_btn):
            b.setEnabled(not busy)
        self._fix_stop_btn.setEnabled(busy)

    def _run_repair(self, label: str, args: list[str]) -> None:
        if self._fix_running:
            return
        if not is_admin():
            QMessageBox.warning(
                self,
                "Administrator Required",
                f"{label} requires Administrator privileges.",
            )
            return
        self._fix_cancel.clear()
        self._set_repair_busy(True)
        self._append_fix_log(f"\n=== Starting {label} ===")

        def _worker() -> None:
            code = run_command_streaming(
                args,
                on_line=lambda line: self._signals.cmd_line.emit(line),
                cancel_check=lambda: self._fix_cancel.is_set(),
            )
            self._signals.cmd_done.emit(label, code)

        threading.Thread(target=_worker, daemon=True).start()

    def _cancel_repair(self) -> None:
        self._fix_cancel.set()
        self._fix_stop_btn.setEnabled(False)

    def _append_fix_log(self, text: str) -> None:
        self._fix_log.appendPlainText(text)

    def _on_fix_done(self, label: str, code: int) -> None:
        self._set_repair_busy(False)
        self._append_fix_log(f"=== {label} finished (exit code {code}) ===")

    def closeEvent(self, event) -> None:
        self._proc_timer.stop()
        self._fix_cancel.set()
        super().closeEvent(event)
