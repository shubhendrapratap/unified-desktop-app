"""Native C: Drive Cleanup & Space Analyzer modal dialog matching the Windows Tools theme."""

from __future__ import annotations

import os
import subprocess
import threading
from collections import defaultdict

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from core.cleanup import (
    CleanupScanItem,
    CleanupSummary,
    CleanupTarget,
    DriveInfo,
    SpaceEntry,
    analyze_directory,
    build_default_targets,
    clean_targets,
    format_bytes,
    get_c_drive_usage,
    list_fixed_drives,
    scan_targets,
)


class _CleanupSignals(QObject):
    scan_progress = Signal(str, int, int)
    scan_done = Signal(object)
    clean_progress = Signal(str, int, int)
    clean_done = Signal(object)
    space_progress = Signal(str, int, int)
    space_done = Signal(object, object, bool, str)


class _NumericItem(QTableWidgetItem):
    """QTableWidgetItem that sorts by a stored numeric key."""

    def __init__(self, text: str, sort_value: float) -> None:
        super().__init__(text)
        self._sort_value = sort_value

    def __lt__(self, other: QTableWidgetItem) -> bool:
        if isinstance(other, _NumericItem):
            return self._sort_value < other._sort_value
        return super().__lt__(other)


class CleanupDialog(QDialog):
    """Interactive safe C: cleaner plus multi-drive large-folder Space Analyzer."""

    def __init__(self, parent=None, initial_tab: int = 0) -> None:
        super().__init__(parent)
        self.setWindowTitle("Windows Tools — Cleanup & Space Analyzer")
        self.setModal(True)
        self.resize(650, 650)
        self.setMinimumSize(540, 500)

        self._signals = _CleanupSignals()
        self._signals.scan_progress.connect(self._on_progress)
        self._signals.scan_done.connect(self._on_scan_done)
        self._signals.clean_progress.connect(self._on_progress)
        self._signals.clean_done.connect(self._on_clean_done)
        self._signals.space_progress.connect(self._on_space_progress)
        self._signals.space_done.connect(self._on_space_done)

        self._busy = False
        self._scan_items: list[CleanupScanItem] = []
        self._checkboxes: dict[str, QCheckBox] = {}
        self._size_labels: dict[str, QLabel] = {}
        self._targets_by_key: dict[str, CleanupTarget] = {t.key: t for t in build_default_targets()}

        self._space_cancel = threading.Event()
        self._space_busy = False
        self._space_entries: list[SpaceEntry] = []
        self._current_space_path = "C:\\"
        self._drives: list[DriveInfo] = []

        self._build_ui()
        self._refresh_drive_header()
        self._populate_drives()
        self._tabs.setCurrentIndex(max(0, min(1, initial_tab)))
        self._start_scan()

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 14, 16, 14)
        outer.setSpacing(10)

        self._tabs = QTabWidget()
        self._tabs.addTab(self._build_cleanup_tab(), "Quick Clean (C:)")
        self._tabs.addTab(self._build_space_tab(), "Space Analyzer")
        outer.addWidget(self._tabs, 1)

        bottom = QHBoxLayout()
        bottom.addStretch()
        self._close_btn = QPushButton("Close")
        self._close_btn.clicked.connect(self.accept)
        bottom.addWidget(self._close_btn)
        outer.addLayout(bottom)

    # ------------------------------------------------------------------ Tab 1: Quick Clean
    def _build_cleanup_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(10, 12, 10, 10)
        layout.setSpacing(10)

        # Drive usage summary card
        drv_card = QFrame()
        drv_card.setObjectName("card")
        drv_l = QVBoxLayout(drv_card)
        drv_l.setContentsMargins(14, 12, 14, 12)
        drv_l.setSpacing(8)

        head = QHBoxLayout()
        title = QLabel("C: DRIVE STORAGE")
        title.setObjectName("sectionTitle")
        head.addWidget(title)
        head.addStretch()
        self._drive_badge = QLabel("...")
        self._drive_badge.setObjectName("badgeInfo")
        head.addWidget(self._drive_badge)
        drv_l.addLayout(head)

        self._drive_bar = QProgressBar()
        self._drive_bar.setRange(0, 100)
        self._drive_bar.setTextVisible(False)
        drv_l.addWidget(self._drive_bar)

        self._drive_detail = QLabel("Measuring C: drive space...")
        self._drive_detail.setObjectName("muted")
        drv_l.addWidget(self._drive_detail)
        layout.addWidget(drv_card)

        # Quick select controls
        toolbar = QHBoxLayout()
        toolbar.setSpacing(6)
        self._btn_sel_safe = QPushButton("Select Safe")
        self._btn_sel_safe.clicked.connect(self._select_safe)
        self._btn_sel_all = QPushButton("Select All")
        self._btn_sel_all.clicked.connect(lambda: self._set_all_checks(True))
        self._btn_sel_none = QPushButton("Clear")
        self._btn_sel_none.clicked.connect(lambda: self._set_all_checks(False))
        self._btn_rescan = QPushButton("Rescan")
        self._btn_rescan.clicked.connect(self._start_scan)
        toolbar.addWidget(self._btn_sel_safe)
        toolbar.addWidget(self._btn_sel_all)
        toolbar.addWidget(self._btn_sel_none)
        toolbar.addStretch()
        toolbar.addWidget(self._btn_rescan)
        layout.addLayout(toolbar)

        # Scrollable target list
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        self._list_host = QWidget()
        self._list_layout = QVBoxLayout(self._list_host)
        self._list_layout.setContentsMargins(2, 2, 6, 2)
        self._list_layout.setSpacing(8)
        self._list_layout.addStretch(1)
        scroll.setWidget(self._list_host)
        layout.addWidget(scroll, 1)

        # Progress bar + status
        self._progress = QProgressBar()
        self._progress.setRange(0, 100)
        self._progress.setTextVisible(False)
        self._progress.setVisible(False)
        layout.addWidget(self._progress)

        self._status_label = QLabel("Scanning safe cleanup locations...")
        self._status_label.setObjectName("muted")
        self._status_label.setWordWrap(True)
        layout.addWidget(self._status_label)

        safety_note = QLabel(
            "Personal files, installed apps, browser logins/history, and Windows\\Installer are never touched."
        )
        safety_note.setObjectName("muted")
        safety_note.setWordWrap(True)
        layout.addWidget(safety_note)

        btns = QHBoxLayout()
        btns.setSpacing(8)
        self._selected_label = QLabel("Selected: 0 KB")
        self._selected_label.setObjectName("metricMed")
        btns.addWidget(self._selected_label)
        btns.addStretch()

        self._clean_btn = QPushButton("Clean Selected")
        self._clean_btn.setObjectName("primaryBtn")
        self._clean_btn.setEnabled(False)
        self._clean_btn.clicked.connect(self._confirm_and_clean)
        btns.addWidget(self._clean_btn)
        layout.addLayout(btns)

        return tab

    # ------------------------------------------------------------------ Tab 2: Space Analyzer
    def _build_space_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(10, 12, 10, 10)
        layout.setSpacing(10)

        top_row = QHBoxLayout()
        top_row.setSpacing(6)
        drv_lbl = QLabel("Drive:")
        drv_lbl.setObjectName("muted")
        top_row.addWidget(drv_lbl)

        self._drive_combo = QComboBox()
        self._drive_combo.setMinimumWidth(190)
        self._drive_combo.activated.connect(self._on_drive_picked)
        top_row.addWidget(self._drive_combo)

        browse_btn = QPushButton("Folder...")
        browse_btn.clicked.connect(self._browse_folder)
        top_row.addWidget(browse_btn)

        self._up_btn = QPushButton("Up")
        self._up_btn.clicked.connect(self._go_parent_folder)
        top_row.addWidget(self._up_btn)

        top_row.addStretch()

        self._analyze_btn = QPushButton("Analyze")
        self._analyze_btn.setObjectName("primaryBtn")
        self._analyze_btn.clicked.connect(self._start_space_analysis)
        top_row.addWidget(self._analyze_btn)

        self._stop_space_btn = QPushButton("Stop")
        self._stop_space_btn.setEnabled(False)
        self._stop_space_btn.clicked.connect(self._stop_space_analysis)
        top_row.addWidget(self._stop_space_btn)
        layout.addLayout(top_row)

        self._space_path_edit = QLineEdit("C:\\")
        self._space_path_edit.returnPressed.connect(self._start_space_analysis)
        layout.addWidget(self._space_path_edit)

        self._space_progress = QProgressBar()
        self._space_progress.setRange(0, 100)
        self._space_progress.setTextVisible(False)
        self._space_progress.setVisible(False)
        layout.addWidget(self._space_progress)

        self._space_table = QTableWidget(0, 4)
        self._space_table.setHorizontalHeaderLabels(["Name", "Size", "Share", "Items"])
        self._space_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._space_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._space_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._space_table.setSortingEnabled(True)
        self._space_table.verticalHeader().setVisible(False)
        hdr = self._space_table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self._space_table.doubleClicked.connect(self._on_space_row_activated)
        layout.addWidget(self._space_table, 1)

        actions = QHBoxLayout()
        self._space_status = QLabel("Pick a drive or folder and click Analyze to find what uses space.")
        self._space_status.setObjectName("muted")
        self._space_status.setWordWrap(True)
        actions.addWidget(self._space_status, 1)

        self._open_explorer_btn = QPushButton("Open in Explorer")
        self._open_explorer_btn.clicked.connect(self._open_selected_in_explorer)
        actions.addWidget(self._open_explorer_btn)
        layout.addLayout(actions)

        return tab

    # ------------------------------------------------------------------ Quick Clean logic
    def _refresh_drive_header(self) -> None:
        usage = get_c_drive_usage()
        self._drive_bar.setValue(int(round(usage.used_percent)))
        self._drive_badge.setText(f"{usage.free_percent:.1f}% free")
        self._drive_detail.setText(
            f"Used: {format_bytes(usage.used_bytes)}  ·  "
            f"Free: {format_bytes(usage.free_bytes)}  ·  "
            f"Total: {format_bytes(usage.total_bytes)}"
        )

    def _set_busy(self, busy: bool, message: str = "") -> None:
        self._busy = busy
        for btn in (self._btn_sel_safe, self._btn_sel_all, self._btn_sel_none, self._btn_rescan, self._close_btn):
            btn.setEnabled(not busy and not self._space_busy)
        self._progress.setVisible(busy)
        if message:
            self._status_label.setText(message)
        if busy:
            self._clean_btn.setEnabled(False)
        else:
            self._update_selected_total()

    def _on_progress(self, name: str, idx: int, total: int) -> None:
        if total > 0:
            self._progress.setValue(int(round(idx * 100.0 / total)))
        self._status_label.setText(f"Working ({idx}/{total}): {name}")

    def _start_scan(self) -> None:
        if self._busy:
            return
        self._set_busy(True, "Scanning C: drive cleanup locations...")
        self._progress.setValue(0)

        def _worker() -> None:
            results = scan_targets(
                progress_cb=lambda name, i, total: self._signals.scan_progress.emit(name, i, total)
            )
            self._signals.scan_done.emit(results)

        threading.Thread(target=_worker, daemon=True).start()

    def _clear_list_widgets(self) -> None:
        while self._list_layout.count():
            item = self._list_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()
        self._checkboxes.clear()
        self._size_labels.clear()

    def _on_scan_done(self, items: list[CleanupScanItem]) -> None:
        self._scan_items = items
        self._refresh_drive_header()
        self._clear_list_widgets()

        grouped: dict[str, list[CleanupScanItem]] = defaultdict(list)
        for item in items:
            grouped[item.target.category].append(item)

        category_order = ["Temp & Installers", "GPU & Browser Caches", "Developer Caches"]
        total_found = 0

        for cat in category_order:
            cat_items = grouped.get(cat, [])
            if not cat_items:
                continue
            hdr = QLabel(cat.upper())
            hdr.setObjectName("sectionTitle")
            self._list_layout.addWidget(hdr)

            for item in cat_items:
                total_found += item.bytes_found
                row_card = QFrame()
                row_card.setObjectName("subcard")
                row_l = QHBoxLayout(row_card)
                row_l.setContentsMargins(10, 8, 12, 8)
                row_l.setSpacing(10)

                left = QVBoxLayout()
                left.setSpacing(2)
                cb = QCheckBox(item.target.name)
                has_data = item.bytes_found > 0
                cb.setChecked(item.target.default_checked and has_data)
                cb.setEnabled(has_data)
                cb.toggled.connect(self._update_selected_total)
                left.addWidget(cb)

                desc = QLabel(item.target.description)
                desc.setObjectName("muted")
                desc.setWordWrap(True)
                left.addWidget(desc)
                row_l.addLayout(left, 1)

                size_lbl = QLabel(format_bytes(item.bytes_found) if has_data else "0 KB")
                size_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                size_lbl.setMinimumWidth(78)
                if not has_data:
                    size_lbl.setObjectName("muted")
                row_l.addWidget(size_lbl)

                self._checkboxes[item.target.key] = cb
                self._size_labels[item.target.key] = size_lbl
                self._list_layout.addWidget(row_card)

        self._list_layout.addStretch(1)
        self._set_busy(False, f"Scan complete — found {format_bytes(total_found)} reclaimable.")

    def _selected_targets(self) -> list[CleanupTarget]:
        out: list[CleanupTarget] = []
        for item in self._scan_items:
            cb = self._checkboxes.get(item.target.key)
            if cb is not None and cb.isEnabled() and cb.isChecked():
                out.append(item.target)
        return out

    def _update_selected_total(self) -> None:
        selected_bytes = 0
        count = 0
        for item in self._scan_items:
            cb = self._checkboxes.get(item.target.key)
            if cb is not None and cb.isEnabled() and cb.isChecked():
                selected_bytes += item.bytes_found
                count += 1
        self._selected_label.setText(f"Selected: {format_bytes(selected_bytes)}")
        self._clean_btn.setEnabled(not self._busy and count > 0 and selected_bytes > 0)

    def _select_safe(self) -> None:
        for item in self._scan_items:
            cb = self._checkboxes.get(item.target.key)
            if cb is not None and cb.isEnabled():
                cb.setChecked(item.target.default_checked)

    def _set_all_checks(self, checked: bool) -> None:
        for item in self._scan_items:
            cb = self._checkboxes.get(item.target.key)
            if cb is not None and cb.isEnabled():
                cb.setChecked(checked)

    def _confirm_and_clean(self) -> None:
        selected = self._selected_targets()
        if not selected:
            return
        est_bytes = sum(
            item.bytes_found for item in self._scan_items if item.target in selected
        )
        names = "\n".join(f"• {t.name}" for t in selected)
        reply = QMessageBox.question(
            self,
            "Confirm C: Drive Cleanup",
            f"Clean {len(selected)} selected item(s) (~{format_bytes(est_bytes)})?\n\n"
            f"{names}\n\n"
            "Files currently in use or protected by Windows will be skipped safely.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        self._set_busy(True, "Cleaning selected locations...")
        self._progress.setValue(0)

        def _worker() -> None:
            summary = clean_targets(
                selected,
                progress_cb=lambda name, i, total: self._signals.clean_progress.emit(name, i, total),
            )
            self._signals.clean_done.emit(summary)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_clean_done(self, summary: CleanupSummary) -> None:
        self._refresh_drive_header()
        lines = []
        for r in summary.items:
            if r.freed_bytes > 0 or r.kept_bytes > 0:
                extra = f" ({format_bytes(r.kept_bytes)} in use)" if r.kept_bytes > 0 else ""
                lines.append(f"• {r.target.name}: freed {format_bytes(r.freed_bytes)}{extra}")
        detail = "\n".join(lines) if lines else "No files needed removal."

        self._set_busy(
            False,
            f"Cleanup finished — freed {format_bytes(summary.total_freed)} "
            f"(C: free now {format_bytes(summary.free_after)}).",
        )
        QMessageBox.information(
            self,
            "C: Drive Cleanup Complete",
            f"Freed: {format_bytes(summary.total_freed)} "
            f"(net C: gain: {format_bytes(summary.net_gain)})\n"
            f"C: Free Space: {format_bytes(summary.free_before)} → {format_bytes(summary.free_after)}\n\n"
            f"{detail}",
        )
        self._start_scan()

    # ------------------------------------------------------------------ Space Analyzer logic
    def _populate_drives(self) -> None:
        self._drives = list_fixed_drives()
        self._drive_combo.clear()
        for drv in self._drives:
            label = (
                f"{drv.root}  ({format_bytes(drv.usage.free_bytes)} free / "
                f"{format_bytes(drv.usage.total_bytes)})"
            )
            self._drive_combo.addItem(label, drv.root)
        if self._drives:
            self._space_path_edit.setText(self._drives[0].root)
            self._current_space_path = self._drives[0].root

    def _on_drive_picked(self, idx: int) -> None:
        root = self._drive_combo.itemData(idx)
        if root:
            self._space_path_edit.setText(str(root))
            self._start_space_analysis()

    def _browse_folder(self) -> None:
        start = self._space_path_edit.text().strip() or "C:\\"
        folder = QFileDialog.getExistingDirectory(self, "Choose Folder to Analyze", start)
        if folder:
            self._space_path_edit.setText(os.path.normpath(folder))
            self._start_space_analysis()

    def _go_parent_folder(self) -> None:
        cur = os.path.normpath(self._space_path_edit.text().strip() or "C:\\")
        parent = os.path.dirname(cur)
        if parent and parent != cur:
            self._space_path_edit.setText(parent)
            self._start_space_analysis()

    def _start_space_analysis(self) -> None:
        if self._space_busy:
            return
        target = os.path.normpath(self._space_path_edit.text().strip() or "C:\\")
        if not os.path.isdir(target):
            QMessageBox.warning(self, "Invalid Folder", f"Folder does not exist:\n{target}")
            return

        self._current_space_path = target
        self._space_cancel.clear()
        self._space_busy = True
        self._analyze_btn.setEnabled(False)
        self._stop_space_btn.setEnabled(True)
        self._up_btn.setEnabled(False)
        self._space_progress.setValue(0)
        self._space_progress.setVisible(True)
        self._space_status.setText(f"Analyzing {target} ...")

        def _worker() -> None:
            entries, total_bytes, cancelled = analyze_directory(
                target,
                top_n=50,
                cancel_event=self._space_cancel,
                progress_cb=lambda name, i, total: self._signals.space_progress.emit(name, i, total),
            )
            self._signals.space_done.emit(entries, total_bytes, cancelled, target)

        threading.Thread(target=_worker, daemon=True).start()

    def _stop_space_analysis(self) -> None:
        self._space_cancel.set()
        self._stop_space_btn.setEnabled(False)
        self._space_status.setText("Stopping scan...")

    def _on_space_progress(self, name: str, idx: int, total: int) -> None:
        if total > 0:
            self._space_progress.setValue(int(round(idx * 100.0 / total)))
        self._space_status.setText(f"Scanning ({idx}/{total}): {name}")

    def _on_space_done(
        self,
        entries: list[SpaceEntry],
        total_bytes: int,
        cancelled: bool,
        scanned_path: str,
    ) -> None:
        self._space_busy = False
        self._analyze_btn.setEnabled(True)
        self._stop_space_btn.setEnabled(False)
        self._up_btn.setEnabled(True)
        self._close_btn.setEnabled(not self._busy)
        self._space_progress.setVisible(False)
        self._space_entries = entries

        self._space_table.setSortingEnabled(False)
        self._space_table.setRowCount(len(entries))
        for row, entry in enumerate(entries):
            prefix = "📁 " if entry.is_dir else "📄 "
            name_item = QTableWidgetItem(prefix + entry.name)
            name_item.setData(Qt.ItemDataRole.UserRole, entry.path)
            name_item.setData(Qt.ItemDataRole.UserRole + 1, entry.is_dir)
            name_item.setToolTip(entry.path)

            size_item = _NumericItem(format_bytes(entry.size_bytes), float(entry.size_bytes))
            size_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

            share_item = _NumericItem(f"{entry.share_percent:.1f}%", entry.share_percent)
            share_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

            count_item = _NumericItem(f"{entry.file_count:,}", float(entry.file_count))
            count_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

            self._space_table.setItem(row, 0, name_item)
            self._space_table.setItem(row, 1, size_item)
            self._space_table.setItem(row, 2, share_item)
            self._space_table.setItem(row, 3, count_item)
        self._space_table.setSortingEnabled(True)
        self._space_table.sortItems(1, Qt.SortOrder.DescendingOrder)

        suffix = " (partial — stopped)" if cancelled else ""
        self._space_status.setText(
            f"{scanned_path} · Total measured: {format_bytes(total_bytes)} · "
            f"Showing top {len(entries)} items{suffix}. Double-click a folder to drill down."
        )

    def _selected_space_row_data(self) -> tuple[str, bool] | None:
        row = self._space_table.currentRow()
        if row < 0:
            return None
        item = self._space_table.item(row, 0)
        if item is None:
            return None
        path = str(item.data(Qt.ItemDataRole.UserRole) or "")
        is_dir = bool(item.data(Qt.ItemDataRole.UserRole + 1))
        return (path, is_dir) if path else None

    def _on_space_row_activated(self) -> None:
        data = self._selected_space_row_data()
        if data is None:
            return
        path, is_dir = data
        if is_dir and os.path.isdir(path):
            self._space_path_edit.setText(path)
            self._start_space_analysis()

    def _open_selected_in_explorer(self) -> None:
        data = self._selected_space_row_data()
        target = data[0] if data else self._current_space_path
        if not target or not os.path.exists(target):
            return
        try:
            if os.path.isdir(target):
                os.startfile(target)
            else:
                subprocess.Popen(["explorer.exe", f"/select,{target}"])
        except OSError:
            pass

    def done(self, result: int) -> None:
        self._space_cancel.set()
        super().done(result)
