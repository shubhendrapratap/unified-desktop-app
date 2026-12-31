"""Windows AC/battery status and power plan management."""

from __future__ import annotations

import ctypes
import re
import subprocess
from ctypes import wintypes
from dataclasses import dataclass

CREATE_NO_WINDOW = 0x08000000
_GUID_RE = re.compile(r"([0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12})")
_PLAN_LINE_RE = re.compile(
    r"Power Scheme GUID:\s*([0-9a-fA-F-]+)\s*\(([^)]+)\)\s*(\*)?",
    re.IGNORECASE,
)


class SYSTEM_POWER_STATUS(ctypes.Structure):
    _fields_ = [
        ("ACLineStatus", ctypes.c_byte),       # 0 = battery, 1 = AC, 255 = unknown
        ("BatteryFlag", ctypes.c_byte),
        ("BatteryLifePercent", ctypes.c_byte),  # 0-100, 255 = unknown
        ("SystemStatusFlag", ctypes.c_byte),
        ("BatteryLifeTime", wintypes.DWORD),
        ("BatteryFullLifeTime", wintypes.DWORD),
    ]


@dataclass
class PowerPlan:
    guid: str
    name: str
    is_active: bool


@dataclass
class PowerStatus:
    ac_online: bool | None
    battery_percent: int | None
    charging: bool
    has_battery: bool

    @property
    def label(self) -> str:
        if self.ac_online is True:
            if self.has_battery and self.battery_percent is not None:
                state = "Charging" if self.charging else "Plugged in"
                return f"AC · {state} ({self.battery_percent}%)"
            return "AC Power"
        if self.ac_online is False:
            if self.battery_percent is not None:
                return f"Battery ({self.battery_percent}%)"
            return "Battery"
        return "Power status unknown"


def get_power_status() -> PowerStatus:
    status = SYSTEM_POWER_STATUS()
    if not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(status)):
        return PowerStatus(ac_online=None, battery_percent=None, charging=False, has_battery=False)

    ac_byte = status.ACLineStatus & 0xFF
    if ac_byte == 1:
        ac_online: bool | None = True
    elif ac_byte == 0:
        ac_online = False
    else:
        ac_online = None

    flag = status.BatteryFlag & 0xFF
    has_battery = flag != 128 and flag != 255
    charging = bool(flag & 8) and has_battery

    pct_byte = status.BatteryLifePercent & 0xFF
    battery_pct = int(pct_byte) if has_battery and pct_byte <= 100 else None

    return PowerStatus(
        ac_online=ac_online,
        battery_percent=battery_pct,
        charging=charging,
        has_battery=has_battery,
    )


def on_ac_power() -> bool | None:
    return get_power_status().ac_online


def list_power_plans() -> list[PowerPlan]:
    plans: list[PowerPlan] = []
    try:
        out = subprocess.run(
            ["powercfg", "/list"],
            capture_output=True,
            text=True,
            creationflags=CREATE_NO_WINDOW,
            timeout=5,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return plans

    for line in out.splitlines():
        match = _PLAN_LINE_RE.search(line)
        if match:
            plans.append(
                PowerPlan(
                    guid=match.group(1).lower(),
                    name=match.group(2).strip(),
                    is_active=bool(match.group(3)),
                )
            )
    return plans


def get_active_plan() -> tuple[str | None, str | None]:
    try:
        out = subprocess.run(
            ["powercfg", "/getactivescheme"],
            capture_output=True,
            text=True,
            creationflags=CREATE_NO_WINDOW,
            timeout=5,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return None, None

    guid_match = _GUID_RE.search(out)
    guid = guid_match.group(1).lower() if guid_match else None
    name_match = re.search(r"\(([^)]+)\)", out)
    name = name_match.group(1).strip() if name_match else None
    return guid, name


def set_power_plan(guid: str) -> bool:
    if not guid:
        return False
    try:
        res = subprocess.run(
            ["powercfg", "/setactive", guid],
            capture_output=True,
            text=True,
            creationflags=CREATE_NO_WINDOW,
            timeout=5,
        )
        return res.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False
