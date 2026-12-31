"""Win32 multi-monitor enumeration and safe refresh rate switching."""

from __future__ import annotations

import ctypes
import time
from ctypes import wintypes
from dataclasses import dataclass, field

user32 = ctypes.WinDLL("user32", use_last_error=True)

ENUM_CURRENT_SETTINGS = -1
DISPLAY_DEVICE_ACTIVE = 0x00000001
DISPLAY_DEVICE_PRIMARY_DEVICE = 0x00000004

DM_PELSWIDTH = 0x00080000
DM_PELSHEIGHT = 0x00100000
DM_BITSPERPEL = 0x00040000
DM_DISPLAYFREQUENCY = 0x00400000

CDS_UPDATEREGISTRY = 0x00000001
CDS_TEST = 0x00000002

DISP_CHANGE_SUCCESSFUL = 0
DISP_CHANGE_RESTART = 1
DISP_CHANGE_FAILED = -1
DISP_CHANGE_BADMODE = -2
DISP_CHANGE_NOTUPDATED = -3
DISP_CHANGE_BADFLAGS = -4
DISP_CHANGE_BADPARAM = -5

DISP_ERROR_NAMES = {
    DISP_CHANGE_RESTART: "Restart required",
    DISP_CHANGE_FAILED: "Display driver failed",
    DISP_CHANGE_BADMODE: "Graphics mode not supported",
    DISP_CHANGE_NOTUPDATED: "Registry could not be updated",
    DISP_CHANGE_BADFLAGS: "Invalid flags",
    DISP_CHANGE_BADPARAM: "Invalid parameters",
}


class DISPLAY_DEVICEW(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD),
        ("DeviceName", wintypes.WCHAR * 32),
        ("DeviceString", wintypes.WCHAR * 128),
        ("StateFlags", wintypes.DWORD),
        ("DeviceID", wintypes.WCHAR * 128),
        ("DeviceKey", wintypes.WCHAR * 128),
    ]


class DEVMODEW(ctypes.Structure):
    _fields_ = [
        ("dmDeviceName", wintypes.WCHAR * 32),
        ("dmSpecVersion", wintypes.WORD),
        ("dmDriverVersion", wintypes.WORD),
        ("dmSize", wintypes.WORD),
        ("dmDriverExtra", wintypes.WORD),
        ("dmFields", wintypes.DWORD),
        ("dmPositionX", ctypes.c_long),
        ("dmPositionY", ctypes.c_long),
        ("dmDisplayOrientation", wintypes.DWORD),
        ("dmDisplayFixedOutput", wintypes.DWORD),
        ("dmColor", ctypes.c_short),
        ("dmDuplex", ctypes.c_short),
        ("dmYResolution", ctypes.c_short),
        ("dmTTOption", ctypes.c_short),
        ("dmCollate", ctypes.c_short),
        ("dmFormName", wintypes.WCHAR * 32),
        ("dmLogPixels", wintypes.WORD),
        ("dmBitsPerPel", wintypes.DWORD),
        ("dmPelsWidth", wintypes.DWORD),
        ("dmPelsHeight", wintypes.DWORD),
        ("dmDisplayFlags", wintypes.DWORD),
        ("dmDisplayFrequency", wintypes.DWORD),
        ("dmICMMethod", wintypes.DWORD),
        ("dmICMIntent", wintypes.DWORD),
        ("dmMediaType", wintypes.DWORD),
        ("dmDitherType", wintypes.DWORD),
        ("dmReserved1", wintypes.DWORD),
        ("dmReserved2", wintypes.DWORD),
        ("dmPanningWidth", wintypes.DWORD),
        ("dmPanningHeight", wintypes.DWORD),
    ]


@dataclass
class DisplayInfo:
    device_name: str
    friendly_name: str
    adapter_name: str
    is_primary: bool
    width: int
    height: int
    bpp: int
    current_hz: int
    available_hz: list[int] = field(default_factory=list)

    @property
    def label(self) -> str:
        tag = " (Primary)" if self.is_primary else ""
        return f"{self.friendly_name}{tag} — {self.width}×{self.height} @ {self.current_hz} Hz"


def _get_current_mode(device_name: str | None) -> DEVMODEW | None:
    dm = DEVMODEW()
    dm.dmSize = ctypes.sizeof(DEVMODEW)
    if not user32.EnumDisplaySettingsW(device_name, ENUM_CURRENT_SETTINGS, ctypes.byref(dm)):
        return None
    return dm


def _available_rates_for_mode(device_name: str | None, current: DEVMODEW) -> list[int]:
    rates: set[int] = set()
    i = 0
    while True:
        mode = DEVMODEW()
        mode.dmSize = ctypes.sizeof(DEVMODEW)
        if not user32.EnumDisplaySettingsW(device_name, i, ctypes.byref(mode)):
            break
        if (
            mode.dmPelsWidth == current.dmPelsWidth
            and mode.dmPelsHeight == current.dmPelsHeight
            and mode.dmBitsPerPel == current.dmBitsPerPel
            and mode.dmDisplayFrequency > 0
        ):
            rates.add(int(mode.dmDisplayFrequency))
        i += 1
    return sorted(rates)


def list_displays() -> list[DisplayInfo]:
    """Return all active displays with their current mode and supported Hz list."""
    displays: list[DisplayInfo] = []
    idx = 0
    while True:
        adapter = DISPLAY_DEVICEW()
        adapter.cb = ctypes.sizeof(DISPLAY_DEVICEW)
        if not user32.EnumDisplayDevicesW(None, idx, ctypes.byref(adapter), 0):
            break
        idx += 1
        if not (adapter.StateFlags & DISPLAY_DEVICE_ACTIVE):
            continue

        dev_name = adapter.DeviceName
        current = _get_current_mode(dev_name)
        if current is None:
            continue

        # Attempt to read monitor friendly name
        monitor = DISPLAY_DEVICEW()
        monitor.cb = ctypes.sizeof(DISPLAY_DEVICEW)
        friendly = adapter.DeviceString
        if user32.EnumDisplayDevicesW(dev_name, 0, ctypes.byref(monitor), 0):
            if monitor.DeviceString.strip():
                friendly = monitor.DeviceString.strip()

        is_primary = bool(adapter.StateFlags & DISPLAY_DEVICE_PRIMARY_DEVICE)
        rates = _available_rates_for_mode(dev_name, current)
        if int(current.dmDisplayFrequency) not in rates and current.dmDisplayFrequency > 0:
            rates.append(int(current.dmDisplayFrequency))
            rates.sort()

        displays.append(
            DisplayInfo(
                device_name=dev_name,
                friendly_name=friendly or dev_name,
                adapter_name=adapter.DeviceString.strip(),
                is_primary=is_primary,
                width=int(current.dmPelsWidth),
                height=int(current.dmPelsHeight),
                bpp=int(current.dmBitsPerPel),
                current_hz=int(current.dmDisplayFrequency),
                available_hz=rates,
            )
        )

    displays.sort(key=lambda d: (not d.is_primary, d.device_name))
    return displays


def get_primary_device_name() -> str | None:
    displays = list_displays()
    for d in displays:
        if d.is_primary:
            return d.device_name
    return displays[0].device_name if displays else None


def get_current_hz(device_name: str | None = None) -> int | None:
    mode = _get_current_mode(device_name)
    return int(mode.dmDisplayFrequency) if mode else None


def set_refresh_rate(
    hz: int,
    device_name: str | None = None,
    test_first: bool = True,
) -> tuple[bool, str]:
    """Safely switch refresh rate for the target display while preserving resolution."""
    current = _get_current_mode(device_name)
    if current is None:
        return False, "Could not read current display mode."

    if int(current.dmDisplayFrequency) == int(hz):
        return True, f"Already at {hz} Hz."

    i = 0
    matched: DEVMODEW | None = None
    while True:
        mode = DEVMODEW()
        mode.dmSize = ctypes.sizeof(DEVMODEW)
        if not user32.EnumDisplaySettingsW(device_name, i, ctypes.byref(mode)):
            break
        if (
            mode.dmPelsWidth == current.dmPelsWidth
            and mode.dmPelsHeight == current.dmPelsHeight
            and mode.dmBitsPerPel == current.dmBitsPerPel
            and int(mode.dmDisplayFrequency) == int(hz)
        ):
            matched = mode
            break
        i += 1

    if matched is None:
        return (
            False,
            f"{hz} Hz is not supported at {current.dmPelsWidth}×{current.dmPelsHeight}.",
        )

    # Preserve layout/orientation flags cleanly
    matched.dmPositionX = current.dmPositionX
    matched.dmPositionY = current.dmPositionY
    matched.dmDisplayOrientation = current.dmDisplayOrientation
    matched.dmFields = DM_PELSWIDTH | DM_PELSHEIGHT | DM_BITSPERPEL | DM_DISPLAYFREQUENCY

    if test_first:
        test_res = user32.ChangeDisplaySettingsExW(
            device_name, ctypes.byref(matched), None, CDS_TEST, None
        )
        if test_res != DISP_CHANGE_SUCCESSFUL:
            reason = DISP_ERROR_NAMES.get(test_res, f"error {test_res}")
            return False, f"Pre-check failed for {hz} Hz: {reason}."

    res = user32.ChangeDisplaySettingsExW(
        device_name, ctypes.byref(matched), None, CDS_UPDATEREGISTRY, None
    )
    if res == DISP_CHANGE_SUCCESSFUL:
        return True, f"Switched to {hz} Hz."
    reason = DISP_ERROR_NAMES.get(res, f"error {res}")
    return False, f"Could not apply {hz} Hz: {reason}."


def set_refresh_rate_with_retry(
    hz: int,
    device_name: str | None = None,
    attempts: int = 4,
    delay: float = 2.0,
) -> tuple[bool, str]:
    last_msg = "Unknown error."
    for attempt in range(attempts):
        ok, msg = set_refresh_rate(hz, device_name=device_name, test_first=True)
        if ok:
            return True, msg
        last_msg = msg
        if attempt < attempts - 1:
            time.sleep(delay)
    return False, last_msg
