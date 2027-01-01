"""Battery health and basic Windows system info helpers."""

from __future__ import annotations

import json
import os
import platform
import subprocess
import tempfile
import time
from dataclasses import dataclass

import psutil

CREATE_NO_WINDOW = 0x08000000


@dataclass
class BatteryHealth:
    present: bool = False
    design_capacity_mwh: int | None = None
    full_charge_capacity_mwh: int | None = None
    remaining_capacity_mwh: int | None = None
    cycle_count: int | None = None
    charge_rate_mw: int | None = None
    discharge_rate_mw: int | None = None
    voltage_mv: int | None = None
    charging: bool = False
    ac_online: bool = False
    note: str = ""

    @property
    def health_percent(self) -> float | None:
        if self.design_capacity_mwh and self.full_charge_capacity_mwh and self.design_capacity_mwh > 0:
            return min(100.0, (self.full_charge_capacity_mwh * 100.0) / self.design_capacity_mwh)
        return None

    @property
    def wear_percent(self) -> float | None:
        hp = self.health_percent
        return max(0.0, 100.0 - hp) if hp is not None else None

    @property
    def power_watts(self) -> float | None:
        if self.charge_rate_mw and self.charge_rate_mw > 0:
            return self.charge_rate_mw / 1000.0
        if self.discharge_rate_mw and self.discharge_rate_mw > 0:
            return -self.discharge_rate_mw / 1000.0
        return None


@dataclass(frozen=True)
class SystemOverview:
    os_name: str
    cpu_cores_physical: int
    cpu_cores_logical: int
    ram_total_gb: float
    uptime_text: str


def _format_uptime(seconds: float) -> str:
    total = max(0, int(seconds))
    days, rem = divmod(total, 86400)
    hours, rem = divmod(rem, 3600)
    mins, _ = divmod(rem, 60)
    if days > 0:
        return f"{days}d {hours}h {mins}m"
    if hours > 0:
        return f"{hours}h {mins}m"
    return f"{mins}m"


def get_system_overview() -> SystemOverview:
    mem = psutil.virtual_memory()
    uptime_s = max(0.0, time.time() - psutil.boot_time())
    return SystemOverview(
        os_name=f"{platform.system()} {platform.release()} (Build {platform.version()})",
        cpu_cores_physical=psutil.cpu_count(logical=False) or 1,
        cpu_cores_logical=psutil.cpu_count(logical=True) or 1,
        ram_total_gb=mem.total / (1024 ** 3),
        uptime_text=_format_uptime(uptime_s),
    )


def _to_int(val) -> int | None:
    if val is None or val == "":
        return None
    try:
        return int(val)
    except (TypeError, ValueError):
        return None


def read_battery_health() -> BatteryHealth:
    """Query Windows battery wear & capacity via CIM (root\\WMI)."""
    ps_script = r"""
$ErrorActionPreference = 'SilentlyContinue'
$static = Get-CimInstance -Namespace root\WMI -ClassName BatteryStaticData | Select-Object -First 1
$full   = Get-CimInstance -Namespace root\WMI -ClassName BatteryFullChargedCapacity | Select-Object -First 1
$cycles = Get-CimInstance -Namespace root\WMI -ClassName BatteryCycleCount | Select-Object -First 1
$status = Get-CimInstance -Namespace root\WMI -ClassName BatteryStatus | Select-Object -First 1
$winbat = Get-CimInstance -ClassName Win32_Battery | Select-Object -First 1
if (-not $static -and -not $full -and -not $winbat) {
    @{ present = $false } | ConvertTo-Json -Compress
} else {
    @{
        present = $true
        design = if ($static) { $static.DesignedCapacity } else { $winbat.DesignCapacity }
        full   = if ($full) { $full.FullChargedCapacity } else { $winbat.FullChargeCapacity }
        remain = if ($status) { $status.RemainingCapacity } else { $null }
        cycles = if ($cycles) { $cycles.CycleCount } else { $null }
        chgRate = if ($status) { $status.ChargeRate } else { $null }
        disRate = if ($status) { $status.DischargeRate } else { $null }
        voltage = if ($status) { $status.Voltage } else { $null }
        charging = if ($status) { [bool]$status.Charging } else { $false }
        acOnline = if ($status) { [bool]$status.PowerOnline } else { $false }
    } | ConvertTo-Json -Compress
}
"""
    try:
        proc = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", ps_script],
            capture_output=True,
            text=True,
            creationflags=CREATE_NO_WINDOW,
            timeout=8,
        )
        raw = (proc.stdout or "").strip()
        if not raw:
            return BatteryHealth(present=False, note="No battery detected or WMI unavailable.")
        data = json.loads(raw)
        if not data.get("present"):
            return BatteryHealth(present=False, note="No battery detected (desktop or AC-only system).")
        return BatteryHealth(
            present=True,
            design_capacity_mwh=_to_int(data.get("design")),
            full_charge_capacity_mwh=_to_int(data.get("full")),
            remaining_capacity_mwh=_to_int(data.get("remain")),
            cycle_count=_to_int(data.get("cycles")),
            charge_rate_mw=_to_int(data.get("chgRate")),
            discharge_rate_mw=_to_int(data.get("disRate")),
            voltage_mv=_to_int(data.get("voltage")),
            charging=bool(data.get("charging")),
            ac_online=bool(data.get("acOnline")),
        )
    except (OSError, subprocess.SubprocessError, json.JSONDecodeError) as exc:
        return BatteryHealth(present=False, note=f"Battery query unavailable: {exc}")


def open_battery_report() -> tuple[bool, str]:
    """Generate and open the official Windows HTML battery report."""
    out_path = os.path.join(tempfile.gettempdir(), "wintools-battery-report.html")
    try:
        res = subprocess.run(
            ["powercfg", "/batteryreport", "/output", out_path],
            capture_output=True,
            text=True,
            creationflags=CREATE_NO_WINDOW,
            timeout=15,
        )
        if res.returncode != 0 or not os.path.isfile(out_path):
            msg = (res.stderr or res.stdout or "Failed to generate report.").strip()
            return False, msg
        os.startfile(out_path)
        return True, f"Opened {out_path}"
    except (OSError, subprocess.SubprocessError) as exc:
        return False, str(exc)
