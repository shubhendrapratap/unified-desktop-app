"""Cooldown-gated thermal and memory alert evaluator."""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

from core.monitor import TelemetrySnapshot


@dataclass(frozen=True)
class AlertEvent:
    key: str
    severity: str  # "warn" | "hot"
    title: str
    message: str


class AlertMonitor:
    """Fires sustained CPU/GPU temperature and RAM usage alerts with cooldown."""

    def __init__(self, required_consecutive: int = 2) -> None:
        self._required = max(1, int(required_consecutive))
        self._streaks: dict[str, int] = {}
        self._last_sent: dict[str, float] = {}

    def reset(self) -> None:
        self._streaks.clear()
        self._last_sent.clear()

    def evaluate(self, snap: TelemetrySnapshot, settings: dict[str, Any]) -> list[AlertEvent]:
        if not bool(settings.get("alerts_enabled", True)):
            self._streaks.clear()
            return []

        cooldown = max(30.0, float(settings.get("alert_cooldown_seconds", 180)))
        cpu_warn = float(settings.get("cpu_warn_temp", 80))
        cpu_hot = float(settings.get("cpu_hot_temp", 95))
        gpu_warn = float(settings.get("gpu_warn_temp", 75))
        gpu_hot = float(settings.get("gpu_hot_temp", 85))
        ram_warn = float(settings.get("ram_warn_percent", 90))

        now = time.monotonic()
        events: list[AlertEvent] = []

        def _check(key: str, triggered: bool, severity: str, title: str, message: str) -> None:
            if not triggered:
                self._streaks[key] = 0
                return
            streak = self._streaks.get(key, 0) + 1
            self._streaks[key] = streak
            if streak < self._required:
                return
            last = self._last_sent.get(key, 0.0)
            if last > 0.0 and (now - last) < cooldown:
                return
            self._last_sent[key] = now
            events.append(AlertEvent(key=key, severity=severity, title=title, message=message))

        cpu_t = snap.cpu.temp_c
        if cpu_t is not None:
            _check(
                "cpu_hot",
                cpu_t >= cpu_hot,
                "hot",
                "CPU Temperature Critical",
                f"CPU reached {cpu_t:.0f} °C (critical threshold {cpu_hot:.0f} °C).",
            )
            _check(
                "cpu_warn",
                cpu_warn <= cpu_t < cpu_hot,
                "warn",
                "CPU Running Warm",
                f"CPU is at {cpu_t:.0f} °C (warning threshold {cpu_warn:.0f} °C).",
            )
        else:
            self._streaks["cpu_hot"] = 0
            self._streaks["cpu_warn"] = 0

        gpu_t = snap.gpu.temp_c if snap.gpu.available else None
        if gpu_t is not None:
            _check(
                "gpu_hot",
                gpu_t >= gpu_hot,
                "hot",
                "GPU Temperature Critical",
                f"GPU reached {gpu_t:.0f} °C (critical threshold {gpu_hot:.0f} °C).",
            )
            _check(
                "gpu_warn",
                gpu_warn <= gpu_t < gpu_hot,
                "warn",
                "GPU Running Warm",
                f"GPU is at {gpu_t:.0f} °C (warning threshold {gpu_warn:.0f} °C).",
            )
        else:
            self._streaks["gpu_hot"] = 0
            self._streaks["gpu_warn"] = 0

        ram_pct = snap.cpu.ram_percent
        _check(
            "ram_warn",
            ram_pct >= ram_warn,
            "warn",
            "High Memory Usage",
            f"RAM usage is {ram_pct:.0f}% ({snap.cpu.ram_used_gb:.1f} / {snap.cpu.ram_total_gb:.1f} GB).",
        )

        return events
