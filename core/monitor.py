"""CPU & GPU telemetry reusing LibreHardwareMonitorLib.dll, psutil, and NVML/nvidia-smi."""

from __future__ import annotations

import os
import subprocess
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


class HardwareMonitor:
    """Low-overhead CPU and GPU monitor."""

    def __init__(self) -> None:
        self._lhm_computer = None
        self._lhm_hardware_mod = None
        self._lhm_error = ""
        self._nvml = None
        self._nvml_handle = None
        self._nvml_name = ""

        # Prime psutil cpu_percent so first real read isn't 0.0
        psutil.cpu_percent(interval=None)
        psutil.cpu_percent(interval=None, percpu=True)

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

            computer = Hardware.Computer()
            computer.IsCpuEnabled = True
            computer.IsGpuEnabled = True
            computer.Open()
            self._lhm_computer = computer
            self._lhm_hardware_mod = Hardware
        except Exception as exc:
            self._lhm_error = str(exc)
            self._lhm_computer = None

    def _init_nvml(self) -> None:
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

    def _read_cpu(self) -> CpuMetrics:
        usage = float(psutil.cpu_percent(interval=None))
        per_core = [float(x) for x in psutil.cpu_percent(interval=None, percpu=True)]
        freq_obj = psutil.cpu_freq()
        freq_mhz = float(freq_obj.current) if freq_obj and freq_obj.current else None
        mem = psutil.virtual_memory()
        temp_c, note = self._read_lhm_cpu_temp()

        return CpuMetrics(
            usage_percent=usage,
            per_core_percent=per_core,
            freq_mhz=freq_mhz,
            temp_c=temp_c,
            temp_note=note,
            ram_used_gb=mem.used / (1024 ** 3),
            ram_total_gb=mem.total / (1024 ** 3),
            ram_percent=float(mem.percent),
        )

    def _read_gpu_nvml(self) -> GpuMetrics | None:
        if self._nvml is None or self._nvml_handle is None:
            return None
        nv = self._nvml
        h = self._nvml_handle
        try:
            temp = float(nv.nvmlDeviceGetTemperature(h, nv.NVML_TEMPERATURE_GPU))
            util = nv.nvmlDeviceGetUtilizationRates(h)
            mem = nv.nvmlDeviceGetMemoryInfo(h)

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
                usage_percent=float(util.gpu),
                vram_used_mb=mem.used / (1024 ** 2),
                vram_total_mb=mem.total / (1024 ** 2),
                power_w=power_w,
                power_limit_w=power_limit_w,
                core_clock_mhz=core_clk,
                mem_clock_mhz=mem_clk,
                fan_percent=fan_pct,
                source="NVML",
            )
        except Exception:
            return None

    def _read_gpu_smi(self) -> GpuMetrics | None:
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
            return GpuMetrics(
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

        if self._lhm_computer is not None:
            try:
                self._lhm_computer.Close()
            except Exception:
                pass
            self._lhm_computer = None
