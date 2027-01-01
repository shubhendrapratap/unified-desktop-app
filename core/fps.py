"""Safe read-only FPS reader (no DLL injection, anti-cheat friendly).

Supports:
1. RTSS / MSI Afterburner shared memory (`RTSSSharedMemoryV2`) when running.
2. Official Intel `PresentMon64.exe` (v2.x, bundled inside WinTools.exe or on PATH)
   using Windows ETW — tracks the active foreground game process cleanly.

Returns None cleanly when no active 3D swap chain / FPS source is producing frames
so the overlay shows `FPS --`.
"""

from __future__ import annotations

import ctypes
import mmap
import os
import shutil
import struct
import subprocess
import threading
import time
from collections import deque
from dataclasses import dataclass

from core.settings import find_resource, is_admin

CREATE_NO_WINDOW = 0x08000000
_RTSS_SIGNATURE = b"RTSS"
_PM_SESSION_NAME = "WinToolsFPS"

_EXCLUDED_PROCS: tuple[str, ...] = (
    "dwm.exe",
    "explorer.exe",
    "WinTools.exe",
    "ApplicationFrameHost.exe",
    "TextInputHost.exe",
    "ShellExperienceHost.exe",
    "StartMenuExperienceHost.exe",
    "SearchHost.exe",
    "LockApp.exe",
)


@dataclass(frozen=True)
class FpsSample:
    fps: float | None
    source: str = ""  # "RTSS" | "PresentMon" | ""


def _foreground_pid() -> int:
    try:
        hwnd = ctypes.windll.user32.GetForegroundWindow()
        if not hwnd:
            return 0
        pid = ctypes.c_ulong(0)
        ctypes.windll.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        return int(pid.value)
    except (AttributeError, OSError):
        return 0


def _read_rtss_fps() -> float | None:
    """Read the most recently updated framerate from RTSS shared memory."""
    try:
        shm = mmap.mmap(0, 65536, tagname="RTSSSharedMemoryV2", access=mmap.ACCESS_READ)
    except OSError:
        return None

    try:
        header = shm.read(32)
        if len(header) < 28 or header[:4] != _RTSS_SIGNATURE:
            return None
        version, app_entry_size, app_arr_offset, app_arr_size = struct.unpack_from("<IIII", header, 4)
        if version < 0x00020000 or app_entry_size < 284 or app_arr_size == 0:
            return None

        fg_pid = _foreground_pid()
        best_time = 0
        best_fps: float | None = None
        fg_fps: float | None = None

        count = min(int(app_arr_size), 128)
        for i in range(count):
            offset = app_arr_offset + i * app_entry_size
            if offset + 284 > len(shm):
                break
            shm.seek(offset)
            entry = shm.read(284)
            pid = struct.unpack_from("<I", entry, 0)[0]
            if pid == 0:
                continue
            time0, time1, frames, frame_time = struct.unpack_from("<IIII", entry, 264)
            if time1 <= time0 or frames == 0:
                continue
            fps = 0.0
            if frame_time > 0:
                fps = 1_000_000.0 / float(frame_time)
            else:
                dt_ms = time1 - time0
                if dt_ms > 0:
                    fps = (frames * 1000.0) / float(dt_ms)
            if 1.0 <= fps <= 2000.0:
                if pid == fg_pid:
                    fg_fps = fps
                if time1 >= best_time:
                    best_time = time1
                    best_fps = fps

        return fg_fps if fg_fps is not None else best_fps
    except (OSError, struct.error, ValueError):
        return None
    finally:
        shm.close()


class _PresentMonReader:
    """Streams live frame intervals from Intel PresentMon v2.x via ETW (zero injection)."""

    def __init__(self, exe_path: str) -> None:
        self._exe = exe_path
        self._lock = threading.Lock()
        # pid -> (last_timestamp_monotonic, rolling_deque_of_frame_ms)
        self._pid_frames: dict[int, tuple[float, deque[float]]] = {}
        self._pid_names: dict[int, str] = {}
        self._stop = threading.Event()
        self._proc: subprocess.Popen | None = None
        self._thread: threading.Thread | None = None
        self._running = False

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        if not is_admin():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="PresentMonReader", daemon=True)
        self._thread.start()

    def _build_args(self) -> list[str]:
        args = [
            self._exe,
            "--output_stdout",
            "--no_console_stats",
            "--no_track_display",
            "--no_track_input",
            "--no_track_gpu",
            "--v2_metrics",
            "--stop_existing_session",
            "--session_name",
            _PM_SESSION_NAME,
        ]
        for ex in _EXCLUDED_PROCS:
            args.extend(["--exclude", ex])
        return args

    def _run(self) -> None:
        self._running = True
        try:
            self._proc = subprocess.Popen(
                self._build_args(),
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                errors="replace",
                creationflags=CREATE_NO_WINDOW,
            )
            assert self._proc.stdout is not None
            pid_idx: int | None = None
            app_idx: int | None = None
            ft_idx: int | None = None

            for raw_line in self._proc.stdout:
                if self._stop.is_set():
                    break
                line = raw_line.strip()
                if not line:
                    continue
                parts = [p.strip() for p in line.split(",")]
                if ft_idx is None:
                    lower = [p.lower() for p in parts]
                    for key in ("msbetweenpresents", "frametime"):
                        if key in lower:
                            ft_idx = lower.index(key)
                            break
                    if "processid" in lower:
                        pid_idx = lower.index("processid")
                    if "application" in lower:
                        app_idx = lower.index("application")
                    continue

                if ft_idx >= len(parts):
                    continue
                try:
                    ms = float(parts[ft_idx])
                except ValueError:
                    continue
                if ms <= 0.1 or ms > 5000.0:
                    continue

                pid = 0
                if pid_idx is not None and pid_idx < len(parts):
                    try:
                        pid = int(parts[pid_idx])
                    except ValueError:
                        pid = 0

                now = time.monotonic()
                with self._lock:
                    if pid not in self._pid_frames:
                        self._pid_frames[pid] = (now, deque(maxlen=60))
                    _, dq = self._pid_frames[pid]
                    dq.append(ms)
                    self._pid_frames[pid] = (now, dq)
                    if app_idx is not None and app_idx < len(parts):
                        self._pid_names[pid] = parts[app_idx]

                    # Prune stale PIDs occasionally
                    if len(self._pid_frames) > 24:
                        cutoff = now - 5.0
                        stale = [k for k, (ts, _) in self._pid_frames.items() if ts < cutoff]
                        for k in stale:
                            self._pid_frames.pop(k, None)
                            self._pid_names.pop(k, None)
        except OSError:
            pass
        finally:
            self._running = False

    def read(self) -> float | None:
        now = time.monotonic()
        cutoff = now - 2.0
        fg_pid = _foreground_pid()

        with self._lock:
            # Prefer foreground window process if it is actively presenting frames
            if fg_pid and fg_pid in self._pid_frames:
                ts, dq = self._pid_frames[fg_pid]
                if ts >= cutoff and len(dq) >= 2:
                    avg_ms = sum(dq) / len(dq)
                    if avg_ms > 0.1:
                        return min(2000.0, 1000.0 / avg_ms)

            # Fallback: most recently presenting active process with >= 5 samples
            best_ts = 0.0
            best_fps: float | None = None
            for pid, (ts, dq) in self._pid_frames.items():
                if ts < cutoff or len(dq) < 5:
                    continue
                if ts > best_ts:
                    avg_ms = sum(dq) / len(dq)
                    if avg_ms > 0.1:
                        best_ts = ts
                        best_fps = min(2000.0, 1000.0 / avg_ms)
            return best_fps

    def close(self) -> None:
        self._stop.set()
        if self._proc is not None:
            try:
                self._proc.terminate()
                self._proc.wait(timeout=1.5)
            except (OSError, subprocess.SubprocessError):
                pass
            self._proc = None
        # Ensure the named ETW session is cleanly stopped
        if is_admin():
            try:
                subprocess.run(
                    [
                        self._exe,
                        "--terminate_existing_session",
                        "--session_name",
                        _PM_SESSION_NAME,
                    ],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=CREATE_NO_WINDOW,
                    timeout=3,
                )
            except (OSError, subprocess.SubprocessError):
                pass


def _find_presentmon() -> str | None:
    for name in ("PresentMon64.exe", "PresentMon.exe"):
        bundled = find_resource(name)
        if os.path.isfile(bundled):
            return bundled
        found = shutil.which(name)
        if found:
            return found
    return None


class FpsReader:
    """Queries RTSS shared memory first, then bundled/installed Intel PresentMon v2."""

    def __init__(self) -> None:
        self._presentmon: _PresentMonReader | None = None
        pm_path = _find_presentmon()
        if pm_path:
            self._presentmon = _PresentMonReader(pm_path)

    @property
    def has_presentmon(self) -> bool:
        return self._presentmon is not None

    def start_optional(self) -> None:
        if self._presentmon is not None:
            self._presentmon.start()

    def sample(self) -> FpsSample:
        rtss = _read_rtss_fps()
        if rtss is not None:
            return FpsSample(fps=rtss, source="RTSS")
        if self._presentmon is not None:
            pm = self._presentmon.read()
            if pm is not None:
                return FpsSample(fps=pm, source="PresentMon")
        return FpsSample(fps=None, source="")

    def close(self) -> None:
        if self._presentmon is not None:
            self._presentmon.close()
