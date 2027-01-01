"""CPU & GPU telemetry reusing LibreHardwareMonitorLib.dll, psutil, and NVML/nvidia-smi."""

from __future__ import annotations

import json
import os
import subprocess
import threading
import time
from dataclasses import dataclass, field

import psutil

from core.settings import find_resource, is_admin

CREATE_NO_WINDOW = 0x08000000


@dataclass
class CpuMetrics:
    usage_percent: float = 0.0
    per_core_percent: list[float] = field(default_factory=list)
    freq_mhz: float | None = None
    temp_c: float | None = None
    temp_note: str = ""
    ram_used_gb: float = 0.0
    ram_total_gb: float = 0.0
    ram_percent: float = 0.0


@dataclass
class GpuMetrics:
    available: bool = False
    name: str = "GPU"
    temp_c: float | None = None
    usage_percent: float | None = None
    vram_used_mb: float | None = None
    vram_total_mb: float | None = None
    power_w: float | None = None
    power_limit_w: float | None = None
    core_clock_mhz: int | None = None
    mem_clock_mhz: int | None = None
    fan_percent: int | None = None
    source: str = ""
    note: str = ""


@dataclass
class TelemetrySnapshot:
    cpu: CpuMetrics
    gpu: GpuMetrics


@dataclass(frozen=True)
class ProcessUsage:
    pid: int
    name: str
    cpu_percent: float
    memory_mb: float
    memory_percent: float
    status: str = ""
    protected: bool = False


@dataclass
class StorageDriveHealth:
    name: str
    temp_c: float | None = None
    remaining_life_percent: float | None = None
    used_space_percent: float | None = None
    total_activity_percent: float | None = None
    power_on_hours: float | None = None
    data_written_gb: float | None = None


_PROTECTED_PROCESS_NAMES: frozenset[str] = frozenset(
    {
        "system idle process",
        "system",
        "registry",
        "smss.exe",
        "csrss.exe",
        "wininit.exe",
        "winlogon.exe",
        "services.exe",
        "lsass.exe",
        "lsm.exe",
        "svchost.exe",
        "dwm.exe",
        "fontdrvhost.exe",
        "memory compression",
        "explorer.exe",
        "sihost.exe",
        "taskmgr.exe",
        "wintools.exe",
    }
)


def is_protected_process(pid: int, name: str) -> bool:
    if pid <= 4 or pid == os.getpid():
        return True
    return (name or "").strip().lower() in _PROTECTED_PROCESS_NAMES


def get_top_processes(limit: int = 10, sort_by: str = "cpu") -> list[ProcessUsage]:
    """Return top processes sorted by 'cpu' or 'ram' (non-blocking snapshot)."""
    items: list[ProcessUsage] = []
    num_cpus = max(1, psutil.cpu_count(logical=True) or 1)
    attrs = ["pid", "name", "cpu_percent", "memory_info", "memory_percent", "status"]
    for proc in psutil.process_iter(attrs):
        try:
            info = proc.info
            pid = int(info.get("pid") or 0)
            name = str(info.get("name") or "").strip()
            if pid <= 0 or not name or name.lower() == "system idle process":
                continue
            raw_cpu = float(info.get("cpu_percent") or 0.0)
            norm_cpu = min(100.0, raw_cpu / num_cpus)
            mem_info = info.get("memory_info")
            mem_mb = (float(mem_info.rss) / (1024 ** 2)) if mem_info else 0.0
            mem_pct = float(info.get("memory_percent") or 0.0)
            status = str(info.get("status") or "")
            items.append(
                ProcessUsage(
                    pid=pid,
                    name=name,
                    cpu_percent=norm_cpu,
                    memory_mb=mem_mb,
                    memory_percent=mem_pct,
                    status=status,
                    protected=is_protected_process(pid, name),
                )
            )
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess, OSError):
            continue

    if sort_by == "ram":
        items.sort(key=lambda p: (p.memory_mb, p.cpu_percent), reverse=True)
    else:
        items.sort(key=lambda p: (p.cpu_percent, p.memory_mb), reverse=True)
    return items[: max(1, int(limit))]


def terminate_process(pid: int) -> tuple[bool, str]:
    """Safely terminate a non-protected user process."""
    try:
        proc = psutil.Process(int(pid))
        name = proc.name()
    except psutil.NoSuchProcess:
        return True, "Process already exited."
    except (psutil.AccessDenied, OSError) as exc:
        return False, f"Cannot inspect process: {exc}"

    if is_protected_process(int(pid), name):
        return False, f"Blocked: '{name}' is a protected Windows or app process."

    try:
        proc.terminate()
        try:
            proc.wait(timeout=2.5)
        except psutil.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=1.5)
        return True, f"Ended {name} (PID {pid})."
    except psutil.NoSuchProcess:
        return True, f"{name} exited."
    except psutil.AccessDenied:
        return False, f"Access denied ending '{name}'."
    except (psutil.Error, OSError) as exc:
        return False, f"Failed to end '{name}': {exc}"


class HardwareMonitor:
    """Low-overhead CPU and GPU monitor."""

    def __init__(self) -> None:
        self._lhm_lock = threading.Lock()
        self._lhm_computer = None
        self._lhm_storage_computer = None
        self._lhm_hardware_mod = None
        self._lhm_error = ""
        self._nvml = None
        self._nvml_handle = None
        self._nvml_name = ""
        self._nvml_last_try = 0.0
        self._last_smi_time = 0.0
        self._last_smi_metrics: GpuMetrics | None = None
        self._last_nvml_usage: float | None = None
        self._last_nvml_temp: float | None = None

        # Prime psutil cpu_percent so first real read isn't 0.0
        psutil.cpu_percent(interval=None)

        self._init_lhm()
        self._init_nvml()

    def _init_lhm(self) -> None:
        dll_path = find_resource("LibreHardwareMonitorLib.dll")
        if not os.path.isfile(dll_path):
            self._lhm_error = "LibreHardwareMonitorLib.dll not found"
            return
        try:
            import clr  # pythonnet

            clr.AddReference(dll_path)
            from LibreHardwareMonitor import Hardware

            # Keep CPU/GPU separate from Storage so missing DiskInfoToolkit.dll
            # never breaks CPU temperature monitoring.
            computer = Hardware.Computer()
            computer.IsCpuEnabled = True
            computer.IsGpuEnabled = True
            computer.Open()
            self._lhm_computer = computer
            self._lhm_hardware_mod = Hardware
        except Exception as exc:
            self._lhm_error = str(exc)
            self._lhm_computer = None
            return

        # Optional separate storage probe (silently skipped if DiskInfoToolkit is absent)
        try:
            storage_comp = Hardware.Computer()
            storage_comp.IsStorageEnabled = True
            storage_comp.Open()
            self._lhm_storage_computer = storage_comp
        except Exception:
            self._lhm_storage_computer = None

    def _init_nvml(self) -> None:
        self._nvml_last_try = time.monotonic()
        try:
            import pynvml

            pynvml.nvmlInit()
            handle = pynvml.nvmlDeviceGetHandleByIndex(0)
            name = pynvml.nvmlDeviceGetName(handle)
            if isinstance(name, bytes):
                name = name.decode("utf-8", errors="replace")
            self._nvml = pynvml
            self._nvml_handle = handle
            self._nvml_name = name
        except Exception:
            self._nvml = None
            self._nvml_handle = None

    def _read_lhm_cpu_temp(self) -> tuple[float | None, str]:
        if self._lhm_computer is None or self._lhm_hardware_mod is None:
            if not is_admin():
                return None, "Run as Administrator for CPU temp"
            return None, self._lhm_error or "CPU temp sensor unavailable"

        Hardware = self._lhm_hardware_mod
        fallback: float | None = None
        try:
            with self._lhm_lock:
                for hw in self._lhm_computer.Hardware:
                    if hw.HardwareType != Hardware.HardwareType.Cpu:
                        continue
                    hw.Update()
                    for s in hw.Sensors:
                        if s.SensorType == Hardware.SensorType.Temperature and s.Value is not None:
                            val = float(s.Value)
                            if val <= 0:
                                continue
                            name = str(s.Name)
                            if any(tag in name for tag in ("Package", "Tctl", "Tdie", "Core Average")):
                                return val, ""
                            fallback = val
        except Exception as exc:
            return None, f"Sensor read error: {exc}"

        if fallback is not None:
            return fallback, ""
        if not is_admin():
            return None, "Run as Administrator for CPU temp"
        return None, "No CPU temp sensor exposed"

    def _read_lhm_gpu_fallback(self) -> GpuMetrics | None:
        if self._lhm_computer is None or self._lhm_hardware_mod is None:
            return None
        Hardware = self._lhm_hardware_mod
        gpu_types = (
            Hardware.HardwareType.GpuNvidia,
            Hardware.HardwareType.GpuAmd,
            Hardware.HardwareType.GpuIntel,
        )
        try:
            with self._lhm_lock:
                for hw in self._lhm_computer.Hardware:
                    if hw.HardwareType not in gpu_types:
                        continue
                    hw.Update()
                    metrics = GpuMetrics(available=True, name=str(hw.Name), source="LHM")
                    for s in hw.Sensors:
                        if s.Value is None:
                            continue
                        val = float(s.Value)
                        name = str(s.Name)
                        if s.SensorType == Hardware.SensorType.Temperature and "Core" in name:
                            metrics.temp_c = val
                        elif s.SensorType == Hardware.SensorType.Load and "Core" in name:
                            metrics.usage_percent = val
                        elif s.SensorType == Hardware.SensorType.SmallData and "Memory Used" in name:
                            metrics.vram_used_mb = val
                        elif s.SensorType == Hardware.SensorType.SmallData and "Memory Total" in name:
                            metrics.vram_total_mb = val
                        elif s.SensorType == Hardware.SensorType.Power and "Package" in name:
                            metrics.power_w = val
                        elif s.SensorType == Hardware.SensorType.Clock and "Core" in name:
                            metrics.core_clock_mhz = int(round(val))
                    return metrics
        except Exception:
            return None
        return None

    def read_storage_health(self) -> list[StorageDriveHealth]:
        """Read SMART/temperature telemetry via LHM storage (if available) or Windows CIM."""
        if self._lhm_storage_computer is not None and self._lhm_hardware_mod is not None:
            Hardware = self._lhm_hardware_mod
            drives: list[StorageDriveHealth] = []
            try:
                with self._lhm_lock:
                    for hw in self._lhm_storage_computer.Hardware:
                        if hw.HardwareType != Hardware.HardwareType.Storage:
                            continue
                        hw.Update()
                        drive = StorageDriveHealth(name=str(hw.Name))
                        for s in hw.Sensors:
                            if s.Value is None:
                                continue
                            val = float(s.Value)
                            name = str(s.Name).lower()
                            if s.SensorType == Hardware.SensorType.Temperature and drive.temp_c is None:
                                if val > 0:
                                    drive.temp_c = val
                            elif s.SensorType == Hardware.SensorType.Level:
                                if "life" in name or "health" in name:
                                    drive.remaining_life_percent = val
                            elif s.SensorType == Hardware.SensorType.Load:
                                if "used space" in name:
                                    drive.used_space_percent = val
                                elif "total activity" in name or "activity" in name:
                                    drive.total_activity_percent = val
                            elif s.SensorType == Hardware.SensorType.Data:
                                if "written" in name:
                                    drive.data_written_gb = val
                            elif s.SensorType in (Hardware.SensorType.Factor, Hardware.SensorType.Level):
                                if "power" in name and "hour" in name:
                                    drive.power_on_hours = val
                        drives.append(drive)
                if drives:
                    return drives
            except Exception:
                pass

        return self._read_storage_cim_fallback()

    @staticmethod
    def _read_storage_cim_fallback() -> list[StorageDriveHealth]:
        """Query physical drive temperature & wear natively via Windows Storage CIM (no extra DLLs)."""
        ps_script = r"""
$ErrorActionPreference = 'SilentlyContinue'
$out = @()
Get-PhysicalDisk | ForEach-Object {
    $d = $_
    $rc = $d | Get-StorageReliabilityCounter
    $wear = if ($rc -and $null -ne $rc.Wear) { [double]$rc.Wear } else { $null }
    $life = if ($null -ne $wear) { [math]::Max(0, 100 - $wear) } else { $null }
    $out += @{
        name = [string]$d.FriendlyName
        temp = if ($rc -and $rc.Temperature -gt 0) { [double]$rc.Temperature } else { $null }
        life = $life
        poh  = if ($rc -and $rc.PowerOnHours -gt 0) { [double]$rc.PowerOnHours } else { $null }
        health = [string]$d.HealthStatus
    }
}
if ($out.Count -eq 0) { '[]' } else { @($out) | ConvertTo-Json -Compress }
"""
        try:
            proc = subprocess.run(
                ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", ps_script],
                capture_output=True,
                text=True,
                creationflags=CREATE_NO_WINDOW,
                timeout=10,
            )
            raw = (proc.stdout or "").strip()
            if not raw:
                return []
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                parsed = [parsed]
            drives: list[StorageDriveHealth] = []
            for item in parsed:
                if not isinstance(item, dict):
                    continue
                name = str(item.get("name") or "Drive").strip()
                health = str(item.get("health") or "").strip()
                if health and health.lower() != "healthy":
                    name = f"{name} ({health})"
                drives.append(
                    StorageDriveHealth(
                        name=name,
                        temp_c=float(item["temp"]) if item.get("temp") is not None else None,
                        remaining_life_percent=float(item["life"]) if item.get("life") is not None else None,
                        power_on_hours=float(item["poh"]) if item.get("poh") is not None else None,
                    )
                )
            return drives
        except (OSError, subprocess.SubprocessError, json.JSONDecodeError, ValueError):
            return []

    def _read_cpu(self) -> CpuMetrics:
        usage = float(psutil.cpu_percent(interval=None))
        freq_obj = psutil.cpu_freq()
        freq_mhz = float(freq_obj.current) if freq_obj and freq_obj.current else None
        mem = psutil.virtual_memory()
        temp_c, note = self._read_lhm_cpu_temp()

        return CpuMetrics(
            usage_percent=usage,
            per_core_percent=[],
            freq_mhz=freq_mhz,
            temp_c=temp_c,
            temp_note=note,
            ram_used_gb=mem.used / (1024 ** 3),
            ram_total_gb=mem.total / (1024 ** 3),
            ram_percent=float(mem.percent),
        )

    def _read_gpu_nvml(self) -> GpuMetrics | None:
        if self._nvml is None or self._nvml_handle is None:
            # Periodically retry NVML so we never stay stuck on slow nvidia-smi
            if (time.monotonic() - self._nvml_last_try) >= 10.0:
                self._init_nvml()
            if self._nvml is None or self._nvml_handle is None:
                return None
        nv = self._nvml
        h = self._nvml_handle
        try:
            temp: float | None = None
            try:
                temp = float(nv.nvmlDeviceGetTemperature(h, nv.NVML_TEMPERATURE_GPU))
                self._last_nvml_temp = temp
            except Exception:
                temp = self._last_nvml_temp

            usage_pct: float | None = None
            try:
                util = nv.nvmlDeviceGetUtilizationRates(h)
                usage_pct = float(util.gpu)
                self._last_nvml_usage = usage_pct
            except Exception:
                # Laptop dGPUs transiently fail utilization queries when idle/switching P-states
                usage_pct = self._last_nvml_usage if self._last_nvml_usage is not None else 0.0

            vram_used_mb: float | None = None
            vram_total_mb: float | None = None
            try:
                mem = nv.nvmlDeviceGetMemoryInfo(h)
                vram_used_mb = mem.used / (1024 ** 2)
                vram_total_mb = mem.total / (1024 ** 2)
            except Exception:
                pass

            if temp is None and usage_pct is None and vram_total_mb is None:
                # Handle likely invalidated (driver reset/sleep) -> retry next window
                self._nvml_handle = None
                return None

            power_w: float | None = None
            try:
                power_w = nv.nvmlDeviceGetPowerUsage(h) / 1000.0
            except Exception:
                pass

            power_limit_w: float | None = None
            try:
                power_limit_w = nv.nvmlDeviceGetPowerManagementLimit(h) / 1000.0
            except Exception:
                pass

            core_clk: int | None = None
            mem_clk: int | None = None
            try:
                core_clk = int(nv.nvmlDeviceGetClockInfo(h, nv.NVML_CLOCK_GRAPHICS))
                mem_clk = int(nv.nvmlDeviceGetClockInfo(h, nv.NVML_CLOCK_MEM))
            except Exception:
                pass

            fan_pct: int | None = None
            try:
                fan_pct = int(nv.nvmlDeviceGetFanSpeed(h))
            except Exception:
                pass

            return GpuMetrics(
                available=True,
                name=self._nvml_name or "NVIDIA GPU",
                temp_c=temp,
                usage_percent=usage_pct,
                vram_used_mb=vram_used_mb,
                vram_total_mb=vram_total_mb,
                power_w=power_w,
                power_limit_w=power_limit_w,
                core_clock_mhz=core_clk,
                mem_clock_mhz=mem_clk,
                fan_percent=fan_pct,
                source="NVML",
            )
        except Exception:
            self._nvml_handle = None
            return None

    def _read_gpu_smi(self) -> GpuMetrics | None:
        # Throttle subprocess fallback to once per 2s so fast 500ms ticks stay smooth
        now = time.monotonic()
        if self._last_smi_metrics is not None and (now - self._last_smi_time) < 2.0:
            return self._last_smi_metrics
        self._last_smi_time = now
        try:
            out = subprocess.run(
                [
                    "nvidia-smi",
                    "--query-gpu=name,temperature.gpu,utilization.gpu,"
                    "memory.used,memory.total,power.draw,clocks.gr,clocks.mem,fan.speed",
                    "--format=csv,noheader,nounits",
                ],
                capture_output=True,
                text=True,
                creationflags=CREATE_NO_WINDOW,
                timeout=3,
            ).stdout.strip()
            if not out:
                return None
            parts = [p.strip() for p in out.splitlines()[0].split(",")]
            if len(parts) < 5:
                return None

            def _num(idx: int) -> float | None:
                if idx >= len(parts):
                    return None
                val = parts[idx]
                if not val or val.upper() in ("N/A", "[N/A]", "[NOT SUPPORTED]"):
                    return None
                try:
                    return float(val)
                except ValueError:
                    return None

            clk_gr = _num(6)
            clk_mem = _num(7)
            fan = _num(8)
            metrics = GpuMetrics(
                available=True,
                name=parts[0] or "NVIDIA GPU",
                temp_c=_num(1),
                usage_percent=_num(2),
                vram_used_mb=_num(3),
                vram_total_mb=_num(4),
                power_w=_num(5),
                core_clock_mhz=int(round(clk_gr)) if clk_gr is not None else None,
                mem_clock_mhz=int(round(clk_mem)) if clk_mem is not None else None,
                fan_percent=int(round(fan)) if fan is not None else None,
                source="nvidia-smi",
            )
            self._last_smi_metrics = metrics
            return metrics
        except (OSError, subprocess.SubprocessError):
            return None

    def read(self) -> TelemetrySnapshot:
        cpu = self._read_cpu()
        gpu = self._read_gpu_nvml()
        if gpu is None:
            gpu = self._read_gpu_smi()
        if gpu is None:
            gpu = self._read_lhm_gpu_fallback()
        if gpu is None:
            gpu = GpuMetrics(available=False, name="GPU", note="No compatible GPU sensor found")
        return TelemetrySnapshot(cpu=cpu, gpu=gpu)

    def close(self) -> None:
        if self._nvml is not None:
            try:
                self._nvml.nvmlShutdown()
            except Exception:
                pass
            self._nvml = None
            self._nvml_handle = None

        if self._lhm_storage_computer is not None:
            try:
                with self._lhm_lock:
                    self._lhm_storage_computer.Close()
            except Exception:
                pass
            self._lhm_storage_computer = None

        if self._lhm_computer is not None:
            try:
                with self._lhm_lock:
                    self._lhm_computer.Close()
            except Exception:
                pass
            self._lhm_computer = None
