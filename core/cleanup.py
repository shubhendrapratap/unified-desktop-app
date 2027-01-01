"""Safe C: drive temporary file and cache scanner/cleaner.

Designed for Windows Tools with strict safety guardrails:
- Never touches personal folders (Documents, Desktop, Downloads, Pictures, Videos).
- Never deletes installed programs, Windows\\Installer, or browser logins/bookmarks/history.
- Never traverses or deletes through symlinks or NTFS junctions (reparse points).
- Deletes only contents inside each target folder (keeps the folder itself intact).
- Gracefully skips files that are locked/in-use or protected by Windows.
"""

from __future__ import annotations

import argparse
import ctypes
import ctypes.wintypes as wintypes
import os
import shutil
import stat
import threading
from dataclasses import dataclass, field
from datetime import datetime
from typing import Callable

from core.settings import LOG_PATH

_FILE_ATTRIBUTE_REPARSE_POINT = 0x0400

# SHEmptyRecycleBinW flags
_SHERB_NOCONFIRMATION = 0x00000001
_SHERB_NOPROGRESSUI = 0x00000002
_SHERB_NOSOUND = 0x00000004


@dataclass(frozen=True)
class DiskUsage:
    total_bytes: int
    used_bytes: int
    free_bytes: int

    @property
    def free_percent(self) -> float:
        return (self.free_bytes * 100.0 / self.total_bytes) if self.total_bytes > 0 else 0.0

    @property
    def used_percent(self) -> float:
        return (self.used_bytes * 100.0 / self.total_bytes) if self.total_bytes > 0 else 0.0


@dataclass(frozen=True)
class CleanupTarget:
    key: str
    name: str
    category: str  # "Temp & Installers" | "GPU & Browser Caches" | "Developer Caches"
    description: str
    paths: tuple[str, ...]
    default_checked: bool = True
    risk: str = "safe"  # "safe" | "low"
    is_recycle_bin: bool = False


@dataclass
class CleanupScanItem:
    target: CleanupTarget
    bytes_found: int = 0
    file_count: int = 0
    exists: bool = False


@dataclass
class CleanupItemResult:
    target: CleanupTarget
    freed_bytes: int = 0
    kept_bytes: int = 0
    deleted_files: int = 0
    skipped_files: int = 0
    error: str = ""


@dataclass
class CleanupSummary:
    free_before: int
    free_after: int
    total_freed: int
    items: list[CleanupItemResult] = field(default_factory=list)

    @property
    def net_gain(self) -> int:
        return max(0, self.free_after - self.free_before)


class _SHQUERYRBINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("i64Size", ctypes.c_int64),
        ("i64NumItems", ctypes.c_int64),
    ]


def format_bytes(num_bytes: int) -> str:
    val = float(max(0, num_bytes))
    if val >= 1024**3:
        return f"{val / (1024**3):.2f} GB"
    if val >= 1024**2:
        return f"{val / (1024**2):.1f} MB"
    return f"{val / 1024:.0f} KB"


def get_c_drive_usage() -> DiskUsage:
    total, used, free = shutil.disk_usage("C:\\")
    return DiskUsage(total_bytes=int(total), used_bytes=int(used), free_bytes=int(free))


def _is_reparse_point(entry_stat: os.stat_result | None, path: str) -> bool:
    if os.path.islink(path):
        return True
    if entry_stat is None:
        try:
            entry_stat = os.lstat(path)
        except OSError:
            return False
    attrs = getattr(entry_stat, "st_file_attributes", 0)
    return bool(attrs & _FILE_ATTRIBUTE_REPARSE_POINT)


def _query_recycle_bin_c() -> tuple[int, int]:
    """Return (bytes, item_count) for the C: drive Recycle Bin."""
    try:
        info = _SHQUERYRBINFO()
        info.cbSize = ctypes.sizeof(_SHQUERYRBINFO)
        hr = ctypes.windll.shell32.SHQueryRecycleBinW("C:\\", ctypes.byref(info))
        if hr == 0:
            return max(0, int(info.i64Size)), max(0, int(info.i64NumItems))
    except OSError:
        pass
    return 0, 0


def _empty_recycle_bin_c() -> tuple[int, int, str]:
    """Empty the C: drive Recycle Bin without UI popups. Returns (freed_bytes, deleted_count, error)."""
    before_bytes, before_count = _query_recycle_bin_c()
    if before_count == 0 and before_bytes == 0:
        return 0, 0, ""
    try:
        flags = _SHERB_NOCONFIRMATION | _SHERB_NOPROGRESSUI | _SHERB_NOSOUND
        hr = ctypes.windll.shell32.SHEmptyRecycleBinW(None, "C:\\", flags)
        after_bytes, after_count = _query_recycle_bin_c()
        freed = max(0, before_bytes - after_bytes)
        deleted = max(0, before_count - after_count)
        if hr not in (0, -2147418113):  # S_OK or E_UNEXPECTED (empty)
            return freed, deleted, f"Recycle Bin code {hr}"
        return freed, deleted, ""
    except OSError as exc:
        return 0, 0, str(exc)


def build_default_targets() -> list[CleanupTarget]:
    """Build curated, safe cleanup targets for the C: drive."""
    local_app = os.environ.get("LOCALAPPDATA", "")
    app_data = os.environ.get("APPDATA", "")
    temp_dir = os.environ.get("TEMP") or os.path.join(local_app, "Temp")

    def _p(*parts: str) -> str:
        return os.path.join(*parts) if all(parts) else ""

    def _paths(*items: str) -> tuple[str, ...]:
        seen: set[str] = set()
        out: list[str] = []
        for p in items:
            if not p:
                continue
            norm = os.path.normcase(os.path.normpath(p))
            if norm not in seen:
                seen.add(norm)
                out.append(os.path.normpath(p))
        return tuple(out)

    return [
        # --- Temp & Leftover Installers ---
        CleanupTarget(
            key="user_temp",
            name="User Temp (%TEMP%)",
            category="Temp & Installers",
            description="Temporary setup files and app scratch data (skips files in use)",
            paths=_paths(temp_dir),
            default_checked=True,
            risk="safe",
        ),
        CleanupTarget(
            key="windows_temp",
            name="Windows Temp",
            category="Temp & Installers",
            description="System temporary files under C:\\Windows\\Temp",
            paths=_paths(r"C:\Windows\Temp"),
            default_checked=True,
            risk="safe",
        ),
        CleanupTarget(
            key="nvidia_installer_cache",
            name="NVIDIA Driver Installer Cache",
            category="Temp & Installers",
            description="Leftover extracted driver setup packages in NVIDIA App ota-artifacts",
            paths=_paths(r"C:\ProgramData\NVIDIA Corporation\NVIDIA App\UpdateFramework\ota-artifacts\grd"),
            default_checked=True,
            risk="safe",
        ),
        CleanupTarget(
            key="windows_update_cache",
            name="Windows Update Downloads",
            category="Temp & Installers",
            description="Downloaded Windows Update packages already processed",
            paths=_paths(r"C:\Windows\SoftwareDistribution\Download"),
            default_checked=True,
            risk="safe",
        ),
        CleanupTarget(
            key="delivery_opt",
            name="Delivery Optimization Cache",
            category="Temp & Installers",
            description="Peer-to-peer Windows Update download cache",
            paths=_paths(
                r"C:\Windows\ServiceProfiles\NetworkService\AppData\Local\Microsoft\Windows\DeliveryOptimization\Cache"
            ),
            default_checked=True,
            risk="safe",
        ),
        CleanupTarget(
            key="crash_dumps",
            name="Crash Dumps & Error Reports",
            category="Temp & Installers",
            description="Old app crash dumps and Windows Error Reporting archives",
            paths=_paths(
                _p(local_app, "CrashDumps"),
                _p(local_app, "Microsoft", "Windows", "WER"),
                r"C:\ProgramData\Microsoft\Windows\WER",
            ),
            default_checked=True,
            risk="safe",
        ),
        CleanupTarget(
            key="onedrive_logs",
            name="OneDrive Logs",
            category="Temp & Installers",
            description="Old OneDrive diagnostic log files (does not touch synced files)",
            paths=_paths(_p(local_app, "Microsoft", "OneDrive", "logs")),
            default_checked=True,
            risk="safe",
        ),
        CleanupTarget(
            key="recycle_bin",
            name="Recycle Bin (C:)",
            category="Temp & Installers",
            description="Permanently empties deleted items currently in the C: Recycle Bin",
            paths=(),
            default_checked=False,
            risk="low",
            is_recycle_bin=True,
        ),
        # --- GPU Shader & Browser Caches ---
        CleanupTarget(
            key="gpu_shader_cache",
            name="GPU & DirectX Shader Cache",
            category="GPU & Browser Caches",
            description="NVIDIA/AMD/DirectX shader caches (rebuilt automatically when needed)",
            paths=_paths(
                _p(local_app, "NVIDIA", "DXCache"),
                _p(local_app, "NVIDIA", "GLCache"),
                _p(local_app, "AMD", "DxCache"),
                _p(local_app, "Intel", "ShaderCache"),
                _p(local_app, "D3DSCache"),
            ),
            default_checked=True,
            risk="safe",
        ),
        CleanupTarget(
            key="browser_cache",
            name="Browser Caches (Edge / Brave / Chrome)",
            category="GPU & Browser Caches",
            description="Web & JS caches only — keeps logins, bookmarks, and history intact",
            paths=_paths(
                _p(local_app, "Microsoft", "Edge", "User Data", "Default", "Cache"),
                _p(local_app, "Microsoft", "Edge", "User Data", "Default", "Code Cache"),
                _p(local_app, "BraveSoftware", "Brave-Browser", "User Data", "Default", "Cache"),
                _p(local_app, "BraveSoftware", "Brave-Browser", "User Data", "Default", "Code Cache"),
                _p(local_app, "Google", "Chrome", "User Data", "Default", "Cache"),
                _p(local_app, "Google", "Chrome", "User Data", "Default", "Code Cache"),
            ),
            default_checked=True,
            risk="safe",
        ),
        CleanupTarget(
            key="vscode_cache",
            name="VS Code Cache",
            category="GPU & Browser Caches",
            description="VS Code temporary cache and cached extension installers",
            paths=_paths(
                _p(app_data, "Code", "Cache"),
                _p(app_data, "Code", "CachedData"),
                _p(app_data, "Code", "CachedExtensionVSIXs"),
            ),
            default_checked=True,
            risk="safe",
        ),
        # --- Developer Package Caches (unchecked by default) ---
        CleanupTarget(
            key="uv_cache",
            name="Python uv Cache",
            category="Developer Caches",
            description="Cached Python wheels/packages downloaded by uv (re-downloads if needed)",
            paths=_paths(_p(local_app, "uv", "cache")),
            default_checked=False,
            risk="low",
        ),
        CleanupTarget(
            key="pip_cache",
            name="Python pip Cache",
            category="Developer Caches",
            description="Cached pip wheels/downloads (re-downloads if needed)",
            paths=_paths(_p(local_app, "pip", "cache")),
            default_checked=False,
            risk="low",
        ),
        CleanupTarget(
            key="js_cache",
            name="Node Package Caches (npm / pnpm / Yarn)",
            category="Developer Caches",
            description="Cached JavaScript packages (re-downloads if needed)",
            paths=_paths(
                _p(local_app, "npm-cache"),
                _p(local_app, "Yarn", "Cache"),
            ),
            default_checked=False,
            risk="low",
        ),
    ]


def _scan_dir_stats(root_path: str) -> tuple[int, int]:
    """Return (total_bytes, file_count) without crossing symlinks or junctions."""
    total_bytes = 0
    file_count = 0
    stack = [root_path]
    while stack:
        current = stack.pop()
        try:
            with os.scandir(current) as it:
                for entry in it:
                    try:
                        st = entry.stat(follow_symlinks=False)
                        if _is_reparse_point(st, entry.path):
                            continue
                        if entry.is_dir(follow_symlinks=False):
                            stack.append(entry.path)
                        elif entry.is_file(follow_symlinks=False):
                            total_bytes += int(st.st_size)
                            file_count += 1
                    except OSError:
                        continue
        except OSError:
            continue
    return total_bytes, file_count


def _clear_dir_contents(root_path: str) -> tuple[int, int, int, int]:
    """Delete files and empty subfolders inside root_path safely.

    Returns (freed_bytes, kept_bytes, deleted_files, skipped_files).
    """
    freed = 0
    kept = 0
    deleted_files = 0
    skipped_files = 0
    dirs_to_remove: list[str] = []

    def _walk_delete(folder: str, is_root: bool) -> None:
        nonlocal freed, kept, deleted_files, skipped_files
        try:
            entries = list(os.scandir(folder))
        except OSError:
            return
        for entry in entries:
            try:
                st = entry.stat(follow_symlinks=False)
                if _is_reparse_point(st, entry.path):
                    continue
                if entry.is_dir(follow_symlinks=False):
                    _walk_delete(entry.path, is_root=False)
                    dirs_to_remove.append(entry.path)
                elif entry.is_file(follow_symlinks=False):
                    size = int(st.st_size)
                    try:
                        os.unlink(entry.path)
                        freed += size
                        deleted_files += 1
                    except PermissionError:
                        # Retry after clearing read-only flag
                        try:
                            os.chmod(entry.path, st.st_mode | stat.S_IWRITE)
                            os.unlink(entry.path)
                            freed += size
                            deleted_files += 1
                        except OSError:
                            kept += size
                            skipped_files += 1
                    except OSError:
                        kept += size
                        skipped_files += 1
            except OSError:
                continue

        if not is_root:
            dirs_to_remove.append(folder)

    _walk_delete(root_path, is_root=True)

    # Remove now-empty subdirectories bottom-up (never remove root_path itself)
    seen: set[str] = set()
    for d in sorted(dirs_to_remove, key=len, reverse=True):
        norm = os.path.normcase(d)
        if norm in seen:
            continue
        seen.add(norm)
        try:
            os.rmdir(d)
        except OSError:
            pass

    return freed, kept, deleted_files, skipped_files


def scan_targets(
    targets: list[CleanupTarget] | None = None,
    progress_cb: Callable[[str, int, int], None] | None = None,
) -> list[CleanupScanItem]:
    """Scan all cleanup targets and return their disk usage."""
    items = targets if targets is not None else build_default_targets()
    total = len(items)
    results: list[CleanupScanItem] = []

    for idx, target in enumerate(items, start=1):
        if progress_cb:
            progress_cb(target.name, idx, total)

        if target.is_recycle_bin:
            rb_bytes, rb_count = _query_recycle_bin_c()
            results.append(
                CleanupScanItem(
                    target=target,
                    bytes_found=rb_bytes,
                    file_count=rb_count,
                    exists=True,
                )
            )
            continue

        total_bytes = 0
        total_files = 0
        any_exists = False
        for p in target.paths:
            if not p or not os.path.isdir(p):
                continue
            if _is_reparse_point(None, p):
                continue
            any_exists = True
            b, c = _scan_dir_stats(p)
            total_bytes += b
            total_files += c

        results.append(
            CleanupScanItem(
                target=target,
                bytes_found=total_bytes,
                file_count=total_files,
                exists=any_exists,
            )
        )
    return results


def clean_targets(
    targets: list[CleanupTarget],
    progress_cb: Callable[[str, int, int], None] | None = None,
) -> CleanupSummary:
    """Clean the selected targets safely and return before/after disk summary."""
    free_before = get_c_drive_usage().free_bytes
    total = len(targets)
    results: list[CleanupItemResult] = []
    total_freed = 0

    for idx, target in enumerate(targets, start=1):
        if progress_cb:
            progress_cb(target.name, idx, total)

        if target.is_recycle_bin:
            freed, deleted, err = _empty_recycle_bin_c()
            total_freed += freed
            results.append(
                CleanupItemResult(
                    target=target,
                    freed_bytes=freed,
                    deleted_files=deleted,
                    error=err,
                )
            )
            continue

        item_freed = 0
        item_kept = 0
        item_del = 0
        item_skip = 0
        for p in target.paths:
            if not p or not os.path.isdir(p):
                continue
            if _is_reparse_point(None, p):
                continue
            f, k, d, s = _clear_dir_contents(p)
            item_freed += f
            item_kept += k
            item_del += d
            item_skip += s

        total_freed += item_freed
        results.append(
            CleanupItemResult(
                target=target,
                freed_bytes=item_freed,
                kept_bytes=item_kept,
                deleted_files=item_del,
                skipped_files=item_skip,
            )
        )

    free_after = get_c_drive_usage().free_bytes
    summary = CleanupSummary(
        free_before=free_before,
        free_after=free_after,
        total_freed=total_freed,
        items=results,
    )
    _log_cleanup(summary)
    return summary


@dataclass(frozen=True)
class DriveInfo:
    root: str
    usage: DiskUsage


@dataclass(frozen=True)
class SpaceEntry:
    path: str
    name: str
    is_dir: bool
    size_bytes: int
    file_count: int
    share_percent: float = 0.0


def list_fixed_drives() -> list[DriveInfo]:
    """List accessible Windows drive letters with disk usage."""
    drives: list[DriveInfo] = []
    try:
        bitmask = ctypes.windll.kernel32.GetLogicalDrives()
    except OSError:
        bitmask = 0

    for i in range(26):
        if not (bitmask & (1 << i)):
            continue
        letter = chr(ord("A") + i)
        root = f"{letter}:\\"
        try:
            total, used, free = shutil.disk_usage(root)
            if total > 0:
                drives.append(
                    DriveInfo(
                        root=root,
                        usage=DiskUsage(total_bytes=int(total), used_bytes=int(used), free_bytes=int(free)),
                    )
                )
        except OSError:
            continue
    return drives


def _scan_dir_stats_cancellable(
    root_path: str,
    cancel_event: threading.Event | None = None,
) -> tuple[int, int]:
    """Iteratively compute (total_bytes, file_count) without following reparse points."""
    total_bytes = 0
    file_count = 0
    stack = [root_path]
    while stack:
        if cancel_event is not None and cancel_event.is_set():
            break
        current = stack.pop()
        try:
            with os.scandir(current) as it:
                for entry in it:
                    if cancel_event is not None and cancel_event.is_set():
                        break
                    try:
                        st = entry.stat(follow_symlinks=False)
                        if _is_reparse_point(st, entry.path):
                            continue
                        if entry.is_dir(follow_symlinks=False):
                            stack.append(entry.path)
                        elif entry.is_file(follow_symlinks=False):
                            total_bytes += int(st.st_size)
                            file_count += 1
                    except OSError:
                        continue
        except OSError:
            continue
    return total_bytes, file_count


def analyze_directory(
    root_path: str,
    top_n: int = 40,
    cancel_event: threading.Event | None = None,
    progress_cb: Callable[[str, int, int], None] | None = None,
) -> tuple[list[SpaceEntry], int, bool]:
    """Measure immediate subfolders and files inside root_path.

    Returns (entries_sorted_desc, total_measured_bytes, was_cancelled).
    """
    if not root_path or not os.path.isdir(root_path):
        return [], 0, False

    try:
        children = list(os.scandir(root_path))
    except OSError:
        return [], 0, False

    total_children = len(children)
    raw_entries: list[tuple[str, str, bool, int, int]] = []
    total_bytes = 0
    cancelled = False

    for idx, child in enumerate(children, start=1):
        if cancel_event is not None and cancel_event.is_set():
            cancelled = True
            break
        if progress_cb:
            progress_cb(child.name, idx, total_children)
        try:
            st = child.stat(follow_symlinks=False)
            if _is_reparse_point(st, child.path):
                continue
            if child.is_dir(follow_symlinks=False):
                size, count = _scan_dir_stats_cancellable(child.path, cancel_event=cancel_event)
                if cancel_event is not None and cancel_event.is_set():
                    cancelled = True
                raw_entries.append((child.path, child.name, True, size, count))
                total_bytes += size
            elif child.is_file(follow_symlinks=False):
                size = int(st.st_size)
                raw_entries.append((child.path, child.name, False, size, 1))
                total_bytes += size
        except OSError:
            continue

    raw_entries.sort(key=lambda e: e[3], reverse=True)
    result: list[SpaceEntry] = []
    for path, name, is_dir, size, count in raw_entries[: max(1, int(top_n))]:
        share = (size * 100.0 / total_bytes) if total_bytes > 0 else 0.0
        result.append(
            SpaceEntry(
                path=path,
                name=name,
                is_dir=is_dir,
                size_bytes=size,
                file_count=count,
                share_percent=share,
            )
        )
    return result, total_bytes, cancelled


def _log_cleanup(summary: CleanupSummary) -> None:
    try:
        ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        line = (
            f"[{ts}] [cleanup] Freed {format_bytes(summary.total_freed)} "
            f"(net {format_bytes(summary.net_gain)}) | "
            f"C: Free {format_bytes(summary.free_before)} -> {format_bytes(summary.free_after)}\n"
        )
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(line)
    except OSError:
        pass


def _cli_main() -> int:
    parser = argparse.ArgumentParser(description="Safe C: Drive Cleanup tool for Windows Tools")
    parser.add_argument("--scan", action="store_true", help="Scan safe cleanup targets (read-only)")
    parser.add_argument("--clean-safe", action="store_true", help="Clean default safe targets")
    args = parser.parse_args()

    usage = get_c_drive_usage()
    print(
        f"C: Drive: {format_bytes(usage.free_bytes)} free / {format_bytes(usage.total_bytes)} "
        f"({usage.free_percent:.1f}% free)"
    )

    if args.clean_safe:
        selected = [t for t in build_default_targets() if t.default_checked]
        summary = clean_targets(selected)
        for item in summary.items:
            if item.freed_bytes > 0 or item.kept_bytes > 0:
                print(
                    f"  {item.target.name:<38} Freed {format_bytes(item.freed_bytes):>10}"
                    + (f"  (kept {format_bytes(item.kept_bytes)})" if item.kept_bytes else "")
                )
        print(
            f"Total freed: {format_bytes(summary.total_freed)} | "
            f"C: Free after: {format_bytes(summary.free_after)}"
        )
        return 0

    scan_items = scan_targets()
    total = 0
    for item in scan_items:
        if item.bytes_found > 0 or item.target.is_recycle_bin:
            tag = "[safe]" if item.target.default_checked else "[opt ]"
            print(
                f"  {tag} {item.target.name:<38} {format_bytes(item.bytes_found):>10}  "
                f"({item.file_count} items)"
            )
            total += item.bytes_found
    print(f"Total reclaimable across all targets: {format_bytes(total)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(_cli_main())
