"""Display brightness control via WMI (internal laptop panels) and DDC/CI (external monitors)."""

from __future__ import annotations

import ctypes
import subprocess
import threading
from ctypes import wintypes
from dataclasses import dataclass

CREATE_NO_WINDOW = 0x08000000

user32 = ctypes.WinDLL("user32", use_last_error=True)
try:
    dxva2 = ctypes.WinDLL("dxva2", use_last_error=True)
except OSError:
    dxva2 = None


class RECT(ctypes.Structure):
    _fields_ = [
        ("left", ctypes.c_long),
        ("top", ctypes.c_long),
        ("right", ctypes.c_long),
        ("bottom", ctypes.c_long),
    ]


class PHYSICAL_MONITOR(ctypes.Structure):
    _fields_ = [
        ("hPhysicalMonitor", wintypes.HANDLE),
        ("szPhysicalMonitorDescription", wintypes.WCHAR * 128),
    ]


class MONITORINFOEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", RECT),
        ("rcWork", RECT),
        ("dwFlags", wintypes.DWORD),
        ("szDevice", wintypes.WCHAR * 32),
    ]


MONITORENUMPROC = ctypes.WINFUNCTYPE(
    wintypes.BOOL,
    wintypes.HMONITOR,
    wintypes.HDC,
    ctypes.POINTER(RECT),
    wintypes.LPARAM,
)


@dataclass
class BrightnessState:
    supported: bool
    level: int | None          # 0-100
    backend: str               # "WMI", "DDC/CI", or "Unsupported"
    detail: str = ""


class _WmiBrightnessWorker:
    """Persistent hidden PowerShell pipe for fast, flicker-free laptop WMI brightness."""

    def __init__(self) -> None:
        self._proc: subprocess.Popen[str] | None = None
        self._lock = threading.Lock()

    def _ensure_started(self) -> bool:
        if self._proc is not None and self._proc.poll() is None:
            return True
        try:
            self._proc = subprocess.Popen(
                ["powershell", "-NoProfile", "-NoLogo", "-NonInteractive", "-Command", "-"],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                bufsize=1,
                creationflags=CREATE_NO_WINDOW,
            )
            return True
        except OSError:
            self._proc = None
            return False

    def _run_line(self, command: str) -> str | None:
        with self._lock:
            if not self._ensure_started() or self._proc is None:
                return None
            assert self._proc.stdin is not None and self._proc.stdout is not None
            sentinel = "__WINTOOLS_END__"
            payload = f"{command}; Write-Output '{sentinel}'\n"
            try:
                self._proc.stdin.write(payload)
                self._proc.stdin.flush()
            except OSError:
                self.close()
                return None

            lines: list[str] = []
            while True:
                line = self._proc.stdout.readline()
                if not line:
                    self.close()
                    return None
                stripped = line.strip()
                if stripped == sentinel:
                    break
                if stripped:
                    lines.append(stripped)
            return "\n".join(lines).strip() or None

    def get(self) -> int | None:
        out = self._run_line(
            "try { $b = Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightness -ErrorAction Stop | "
            "Select-Object -First 1 -ExpandProperty CurrentBrightness; "
            "if ($null -ne $b) { [int]$b } else { 'NONE' } } catch { 'NONE' }"
        )
        if not out or out == "NONE":
            return None
        try:
            val = int(float(out.splitlines()[-1]))
            return max(0, min(100, val))
        except ValueError:
            return None

    def set(self, level: int) -> bool:
        clamped = max(0, min(100, int(level)))
        out = self._run_line(
            "try { "
            "$m = Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightnessMethods -ErrorAction Stop | "
            "Select-Object -First 1; "
            f"if ($null -ne $m) {{ $null = Invoke-CimMethod -InputObject $m -MethodName WmiSetBrightness -Arguments @{{Timeout=1; Brightness={clamped}}}; 'OK' }} "
            "else { 'FAIL' } "
            "} catch { 'FAIL' }"
        )
        return bool(out and "OK" in out)

    def close(self) -> None:
        proc = self._proc
        self._proc = None
        if proc is None:
            return
        try:
            if proc.stdin:
                proc.stdin.write("exit\n")
                proc.stdin.flush()
        except OSError:
            pass
        try:
            proc.terminate()
            proc.wait(timeout=1.5)
        except (OSError, subprocess.SubprocessError):
            try:
                proc.kill()
            except OSError:
                pass


def _enum_hmonitors() -> dict[str, int]:
    """Map GDI device name (e.g. '\\\\.\\DISPLAY1') to HMONITOR integer handle."""
    mapping: dict[str, int] = {}

    def _callback(hmon, _hdc, _lprect, _lparam):
        info = MONITORINFOEXW()
        info.cbSize = ctypes.sizeof(MONITORINFOEXW)
        if user32.GetMonitorInfoW(hmon, ctypes.byref(info)):
            mapping[info.szDevice] = int(hmon)
        return True

    cb = MONITORENUMPROC(_callback)
    user32.EnumDisplayMonitors(None, None, cb, 0)
    return mapping


def _get_ddc_brightness(device_name: str) -> tuple[bool, int | None, str]:
    if dxva2 is None:
        return False, None, "dxva2.dll unavailable"
    hmon_map = _enum_hmonitors()
    hmon_val = hmon_map.get(device_name)
    if not hmon_val:
        return False, None, "Monitor handle not found"
    hmon = wintypes.HMONITOR(hmon_val)

    count = wintypes.DWORD(0)
    if not dxva2.GetNumberOfPhysicalMonitorsFromHMONITOR(hmon, ctypes.byref(count)) or count.value == 0:
        return False, None, "No physical monitor handle"

    arr = (PHYSICAL_MONITOR * count.value)()
    if not dxva2.GetPhysicalMonitorsFromHMONITOR(hmon, count.value, arr):
        return False, None, "DDC/CI query failed"

    try:
        min_b = wintypes.DWORD(0)
        cur_b = wintypes.DWORD(0)
        max_b = wintypes.DWORD(0)
        if dxva2.GetMonitorBrightness(
            arr[0].hPhysicalMonitor,
            ctypes.byref(min_b),
            ctypes.byref(cur_b),
            ctypes.byref(max_b),
        ):
            span = max_b.value - min_b.value
            if span > 0:
                pct = round((cur_b.value - min_b.value) * 100 / span)
            else:
                pct = int(cur_b.value)
            desc = arr[0].szPhysicalMonitorDescription.strip()
            return True, max(0, min(100, pct)), desc or "External DDC/CI"
        return False, None, "DDC/CI unsupported"
    finally:
        dxva2.DestroyPhysicalMonitors(count.value, arr)


def _set_ddc_brightness(device_name: str, level: int) -> bool:
    if dxva2 is None:
        return False
    hmon_map = _enum_hmonitors()
    hmon_val = hmon_map.get(device_name)
    if not hmon_val:
        return False
    hmon = wintypes.HMONITOR(hmon_val)

    count = wintypes.DWORD(0)
    if not dxva2.GetNumberOfPhysicalMonitorsFromHMONITOR(hmon, ctypes.byref(count)) or count.value == 0:
        return False

    arr = (PHYSICAL_MONITOR * count.value)()
    if not dxva2.GetPhysicalMonitorsFromHMONITOR(hmon, count.value, arr):
        return False

    try:
        min_b = wintypes.DWORD(0)
        cur_b = wintypes.DWORD(0)
        max_b = wintypes.DWORD(0)
        if not dxva2.GetMonitorBrightness(
            arr[0].hPhysicalMonitor,
            ctypes.byref(min_b),
            ctypes.byref(cur_b),
            ctypes.byref(max_b),
        ):
            return False
        clamped = max(0, min(100, int(level)))
        span = max_b.value - min_b.value
        raw = int(min_b.value + round(span * clamped / 100)) if span > 0 else clamped
        return bool(dxva2.SetMonitorBrightness(arr[0].hPhysicalMonitor, wintypes.DWORD(raw)))
    finally:
        dxva2.DestroyPhysicalMonitors(count.value, arr)


class BrightnessController:
    """Unified brightness controller preferring WMI for laptop primary and DDC/CI for externals."""

    def __init__(self) -> None:
        self._wmi = _WmiBrightnessWorker()
        self._write_lock = threading.Lock()
        self._backend_cache: dict[str, str] = {}

    def get(self, device_name: str | None = None, is_primary: bool = True) -> BrightnessState:
        # On primary laptop panel, check WMI first (fastest & most reliable).
        if is_primary:
            wmi_level = self._wmi.get()
            if wmi_level is not None:
                if device_name:
                    self._backend_cache[device_name] = "WMI"
                return BrightnessState(
                    supported=True,
                    level=wmi_level,
                    backend="WMI",
                    detail="Internal laptop panel",
                )

        if device_name:
            ok, level, detail = _get_ddc_brightness(device_name)
            if ok:
                self._backend_cache[device_name] = "DDC/CI"
                return BrightnessState(
                    supported=True,
                    level=level,
                    backend="DDC/CI",
                    detail=detail,
                )

        # Fallback: try WMI even for non-primary if caller only has one controllable panel
        if not is_primary:
            wmi_level = self._wmi.get()
            if wmi_level is not None:
                if device_name:
                    self._backend_cache[device_name] = "WMI"
                return BrightnessState(
                    supported=True,
                    level=wmi_level,
                    backend="WMI",
                    detail="Internal laptop panel",
                )

        return BrightnessState(
            supported=False,
            level=None,
            backend="Unsupported",
            detail="Enable DDC/CI in monitor OSD or check WMI permissions",
        )

    def set(self, level: int, device_name: str | None = None, is_primary: bool = True) -> bool:
        clamped = max(0, min(100, int(level)))
        with self._write_lock:
            cached = self._backend_cache.get(device_name or "")
            if cached == "DDC/CI" and device_name:
                return _set_ddc_brightness(device_name, clamped)
            if cached == "WMI":
                return self._wmi.set(clamped)

            # Auto-detect backend on first write
            if is_primary and self._wmi.set(clamped):
                if device_name:
                    self._backend_cache[device_name] = "WMI"
                return True
            if device_name and _set_ddc_brightness(device_name, clamped):
                self._backend_cache[device_name] = "DDC/CI"
                return True
            if not is_primary and self._wmi.set(clamped):
                if device_name:
                    self._backend_cache[device_name] = "WMI"
                return True
            return False

    def close(self) -> None:
        self._wmi.close()
