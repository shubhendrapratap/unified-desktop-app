"""Network throughput meter, diagnostics, and safe Windows Quick Fix utilities."""

from __future__ import annotations

import re
import subprocess
import time
from dataclasses import dataclass
from typing import Callable

import psutil

CREATE_NO_WINDOW = 0x08000000

_PING_MS_RE = re.compile(r"Average\s*=\s*(\d+)\s*ms", re.IGNORECASE)
_PING_LT_RE = re.compile(r"time[=<](\d+)\s*ms", re.IGNORECASE)
_GATEWAY_RE = re.compile(r"Default Gateway[ .]*:\s*([0-9]{1,3}(?:\.[0-9]{1,3}){3})", re.IGNORECASE)


@dataclass(frozen=True)
class NetSpeed:
    down_bps: float = 0.0
    up_bps: float = 0.0


@dataclass(frozen=True)
class PingResult:
    label: str
    target: str
    reachable: bool
    latency_ms: float | None
    summary: str


def format_speed(bps: float) -> str:
    val = max(0.0, bps)
    if val >= 1024 ** 2:
        return f"{val / (1024 ** 2):.1f} MB/s"
    if val >= 1024:
        return f"{val / 1024:.0f} KB/s"
    return f"{val:.0f} B/s"


class NetSpeedMeter:
    """Calculates rolling download/upload bytes per second via psutil."""

    def __init__(self) -> None:
        self._last_time = time.monotonic()
        counters = self._safe_counters()
        self._last_recv = counters[0]
        self._last_sent = counters[1]

    @staticmethod
    def _safe_counters() -> tuple[int, int]:
        try:
            c = psutil.net_io_counters()
            if c is None:
                return 0, 0
            return int(c.bytes_recv), int(c.bytes_sent)
        except OSError:
            return 0, 0

    def sample(self) -> NetSpeed:
        now = time.monotonic()
        recv, sent = self._safe_counters()
        dt = now - self._last_time
        if dt <= 0.1:
            return NetSpeed(0.0, 0.0)
        down = max(0.0, (recv - self._last_recv) / dt)
        up = max(0.0, (sent - self._last_sent) / dt)
        self._last_time = now
        self._last_recv = recv
        self._last_sent = sent
        return NetSpeed(down_bps=down, up_bps=up)


def get_default_gateway() -> str | None:
    try:
        out = subprocess.run(
            ["ipconfig"],
            capture_output=True,
            text=True,
            creationflags=CREATE_NO_WINDOW,
            timeout=5,
        ).stdout
        for m in _GATEWAY_RE.finditer(out):
            ip = m.group(1)
            if ip and ip != "0.0.0.0":
                return ip
    except (OSError, subprocess.SubprocessError):
        pass
    return None


def ping_host(label: str, target: str, count: int = 2) -> PingResult:
    try:
        res = subprocess.run(
            ["ping", "-n", str(max(1, int(count))), "-w", "1500", target],
            capture_output=True,
            text=True,
            creationflags=CREATE_NO_WINDOW,
            timeout=8,
        )
        out = (res.stdout or "") + "\n" + (res.stderr or "")
        avg_match = _PING_MS_RE.search(out)
        if avg_match:
            ms = float(avg_match.group(1))
            return PingResult(label=label, target=target, reachable=True, latency_ms=ms, summary=f"{ms:.0f} ms")
        one_match = _PING_LT_RE.search(out)
        if one_match and res.returncode == 0:
            ms = float(one_match.group(1))
            return PingResult(label=label, target=target, reachable=True, latency_ms=ms, summary=f"{ms:.0f} ms")
        if res.returncode == 0:
            return PingResult(label=label, target=target, reachable=True, latency_ms=None, summary="Reachable")
        return PingResult(label=label, target=target, reachable=False, latency_ms=None, summary="Unreachable")
    except (OSError, subprocess.SubprocessError) as exc:
        return PingResult(label=label, target=target, reachable=False, latency_ms=None, summary=str(exc))


def run_network_diagnostics() -> list[PingResult]:
    results: list[PingResult] = []
    gw = get_default_gateway()
    if gw:
        results.append(ping_host("Router / Gateway", gw, count=2))
    else:
        results.append(PingResult("Router / Gateway", "N/A", False, None, "No default gateway"))
    results.append(ping_host("Internet (IP)", "1.1.1.1", count=2))
    results.append(ping_host("DNS Resolution", "dns.google", count=2))
    return results


def flush_dns() -> tuple[bool, str]:
    try:
        res = subprocess.run(
            ["ipconfig", "/flushdns"],
            capture_output=True,
            text=True,
            creationflags=CREATE_NO_WINDOW,
            timeout=10,
        )
        out = (res.stdout or res.stderr or "").strip()
        return res.returncode == 0, out or ("DNS cache flushed." if res.returncode == 0 else "Flush DNS failed.")
    except (OSError, subprocess.SubprocessError) as exc:
        return False, str(exc)


def restart_explorer() -> tuple[bool, str]:
    """Safely restart Windows Explorer to fix frozen taskbar/tray/icons."""
    try:
        subprocess.run(
            ["taskkill", "/F", "/IM", "explorer.exe"],
            capture_output=True,
            text=True,
            creationflags=CREATE_NO_WINDOW,
            timeout=10,
        )
        subprocess.Popen(["explorer.exe"])
        return True, "Windows Explorer restarted."
    except (OSError, subprocess.SubprocessError) as exc:
        return False, f"Failed to restart Explorer: {exc}"


def run_command_streaming(
    args: list[str],
    on_line: Callable[[str], None],
    cancel_check: Callable[[], bool] | None = None,
) -> int:
    """Run a system repair command (e.g. sfc /scannow or DISM) and stream output lines."""
    try:
        proc = subprocess.Popen(
            args,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            errors="replace",
            creationflags=CREATE_NO_WINDOW,
        )
    except OSError as exc:
        on_line(f"Error starting command: {exc}")
        return -1

    try:
        assert proc.stdout is not None
        for raw_line in proc.stdout:
            if cancel_check and cancel_check():
                proc.terminate()
                on_line("--- Cancelled ---")
                return -2
            # SFC emits UTF-16-like null bytes occasionally on some locales
            line = raw_line.replace("\x00", "").rstrip()
            if line:
                on_line(line)
        return proc.wait(timeout=30)
    except Exception as exc:
        on_line(f"Error reading output: {exc}")
        try:
            proc.terminate()
        except OSError:
            pass
        return -1
