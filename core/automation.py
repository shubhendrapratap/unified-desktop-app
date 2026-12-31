"""Unified conflict-free automation engine: Game Profile > AC/Battery > Idle."""

from __future__ import annotations

import datetime
import os
import threading
import time
from dataclasses import dataclass
from typing import Any, Callable

import psutil

from core.display import get_current_hz, get_primary_device_name, set_refresh_rate_with_retry
from core.power import get_active_plan, on_ac_power, set_power_plan
from core.settings import LOG_PATH

MAX_LOG_BYTES = 512 * 1024


@dataclass
class AutomationState:
    mode: str = "idle"          # "paused" | "gaming" | "ac" | "battery" | "idle"
    active_game: str | None = None
    last_action: str = "Watching power & games"
    paused: bool = False


def _append_log(message: str) -> None:
    try:
        if os.path.isfile(LOG_PATH) and os.path.getsize(LOG_PATH) > MAX_LOG_BYTES:
            os.replace(LOG_PATH, LOG_PATH + ".old")
        stamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(f"{stamp}  {message}\n")
    except OSError:
        pass


class AutomationEngine:
    """Runs in a background thread and coordinates Game Profile + AC/Battery switching."""

    def __init__(
        self,
        settings: dict[str, Any],
        on_state_change: Callable[[AutomationState], None] | None = None,
    ) -> None:
        self._lock = threading.Lock()
        self._settings = settings
        self._on_state_change = on_state_change
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._paused = False
        self._saved_before_game: tuple[str | None, int | None] | None = None
        self._state = AutomationState()

    def update_settings(self, settings: dict[str, Any]) -> None:
        with self._lock:
            self._settings = settings

    @property
    def state(self) -> AutomationState:
        with self._lock:
            return AutomationState(
                mode=self._state.mode,
                active_game=self._state.active_game,
                last_action=self._state.last_action,
                paused=self._paused,
            )

    def set_paused(self, paused: bool) -> None:
        with self._lock:
            self._paused = paused
            if paused:
                self._state.mode = "paused"
                self._state.paused = True
                self._state.last_action = "Automation paused (manual override)"
            else:
                self._state.paused = False
                self._state.last_action = "Automation resumed"
        self._emit()

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run_loop, name="AutomationEngine", daemon=True)
        self._thread.start()
        _append_log("Automation engine started")

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=2.0)
        self._thread = None

    def _emit(self) -> None:
        if self._on_state_change is not None:
            try:
                self._on_state_change(self.state)
            except Exception:
                pass

    def _set_state(self, mode: str, last_action: str, active_game: str | None = None) -> None:
        with self._lock:
            changed = (
                self._state.mode != mode
                or self._state.last_action != last_action
                or self._state.active_game != active_game
            )
            self._state.mode = mode
            self._state.active_game = active_game
            self._state.last_action = last_action
            self._state.paused = self._paused
        if changed:
            self._emit()

    @staticmethod
    def _find_running_game(games: list[str]) -> str | None:
        # Case-insensitive matching (fixes original uppercase game name bug)
        targets = {g.strip().lower(): g.strip() for g in games if g and g.strip()}
        if not targets:
            return None
        try:
            for proc in psutil.process_iter(["name"]):
                name = proc.info.get("name")
                if not name:
                    continue
                lower = name.lower()
                if lower in targets:
                    return targets[lower]
        except psutil.Error:
            pass
        return None

    def _tick(self) -> None:
        with self._lock:
            if self._paused:
                return
            cfg = dict(self._settings)

        auto_game = bool(cfg.get("auto_game_profile", True))
        auto_power = bool(cfg.get("auto_power_hz", True))
        games = list(cfg.get("games", []))
        gaming_hz = int(cfg.get("gaming_hz", 144))
        gaming_plan = str(cfg.get("gaming_power_plan", ""))
        ac_hz = int(cfg.get("ac_hz", 144))
        battery_hz = int(cfg.get("battery_hz", 60))

        primary = get_primary_device_name()

        # Priority 1: Game Profile
        game = self._find_running_game(games) if auto_game else None
        if game:
            if self._saved_before_game is None:
                prev_plan, _ = get_active_plan()
                prev_hz = get_current_hz(primary)
                self._saved_before_game = (prev_plan, prev_hz)
                _append_log(f"Game detected: {game} (saved plan={prev_plan}, hz={prev_hz})")

                if gaming_plan:
                    set_power_plan(gaming_plan)
                ok, msg = set_refresh_rate_with_retry(gaming_hz, device_name=primary, attempts=3, delay=1.5)
                if ok:
                    self._set_state("gaming", f"Gaming: {game} ({gaming_hz} Hz + Gaming plan)", game)
                    _append_log(f"Applied gaming profile for {game}: {gaming_hz} Hz")
                else:
                    self._set_state("gaming", f"Gaming: {game} (Hz failed: {msg})", game)
                    _append_log(f"Gaming profile Hz failed: {msg}")
            else:
                self._set_state("gaming", f"Gaming: {game} ({gaming_hz} Hz)", game)
            return

        # Exiting game mode -> restore power plan & target refresh rate
        if self._saved_before_game is not None:
            saved_plan, saved_hz = self._saved_before_game
            self._saved_before_game = None
            if saved_plan:
                set_power_plan(saved_plan)
            target_hz = saved_hz
            if auto_power:
                ac = on_ac_power()
                if ac is True:
                    target_hz = ac_hz
                elif ac is False:
                    target_hz = battery_hz
            if target_hz:
                set_refresh_rate_with_retry(target_hz, device_name=primary, attempts=3, delay=1.5)
            _append_log(f"Game closed; restored plan={saved_plan}, hz={target_hz}")

        # Priority 2: AC / Battery auto refresh rate
        if auto_power:
            ac = on_ac_power()
            if ac is None:
                self._set_state("idle", "Power state unknown")
                return
            target = ac_hz if ac else battery_hz
            mode = "ac" if ac else "battery"
            source_label = "AC power" if ac else "Battery"
            current = get_current_hz(primary)
            if current is not None and current != target:
                ok, msg = set_refresh_rate_with_retry(target, device_name=primary, attempts=3, delay=1.5)
                if ok:
                    _append_log(f"{source_label}: switched {current} Hz -> {target} Hz")
                    self._set_state(mode, f"{source_label} · {target} Hz")
                else:
                    _append_log(f"{source_label}: failed switching to {target} Hz ({msg})")
                    self._set_state(mode, f"{source_label} · Failed ({msg})")
            else:
                self._set_state(mode, f"{source_label} · {target} Hz")
        else:
            self._set_state("idle", "Auto switching disabled")

    def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                self._tick()
            except Exception as exc:
                _append_log(f"Automation error: {exc}")
            with self._lock:
                interval = max(2.0, float(self._settings.get("automation_poll_seconds", 4)))
            self._stop_event.wait(timeout=interval)
