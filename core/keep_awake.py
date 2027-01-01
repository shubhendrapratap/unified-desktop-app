"""Keep Awake (Caffeine) helper using Windows SetThreadExecutionState.

Prevents Windows from sleeping or turning off the display while active,
with an optional auto-expiring duration. Safe to call from a GUI thread;
always clears the execution state when stopped or when the app exits.
"""

from __future__ import annotations

import ctypes
import time
from dataclasses import dataclass

# Win32 EXECUTION_STATE flags
ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001
ES_DISPLAY_REQUIRED = 0x00000002

# Preset durations in minutes (0 means "until turned off")
DURATION_PRESETS: tuple[tuple[str, int], ...] = (
    ("30 minutes", 30),
    ("1 hour", 60),
    ("2 hours", 120),
    ("Until turned off", 0),
)


@dataclass(frozen=True)
class KeepAwakeState:
    active: bool = False
    keep_display: bool = True
    duration_minutes: int = 0
    remaining_seconds: int | None = None

    @property
    def label(self) -> str:
        if not self.active:
            return "Off"
        if self.remaining_seconds is None:
            return "On"
        mins, secs = divmod(max(0, self.remaining_seconds), 60)
        hours, mins = divmod(mins, 60)
        if hours > 0:
            return f"{hours}h {mins:02d}m"
        if mins > 0:
            return f"{mins}m {secs:02d}s"
        return f"{secs}s"


def _set_execution_state(flags: int) -> bool:
    try:
        res = ctypes.windll.kernel32.SetThreadExecutionState(ctypes.c_uint32(flags))
        return bool(res)
    except (AttributeError, OSError):
        return False


class KeepAwakeController:
    """Manages Windows sleep/display prevention on the calling thread."""

    def __init__(self) -> None:
        self._active = False
        self._keep_display = True
        self._duration_minutes = 0
        self._expires_at: float | None = None

    @property
    def active(self) -> bool:
        return self._active

    def enable(self, duration_minutes: int = 0, keep_display: bool = True) -> bool:
        """Keep the system (and optionally display) awake."""
        flags = ES_CONTINUOUS | ES_SYSTEM_REQUIRED
        if keep_display:
            flags |= ES_DISPLAY_REQUIRED
        ok = _set_execution_state(flags)
        self._active = ok
        self._keep_display = keep_display
        self._duration_minutes = max(0, int(duration_minutes))
        if ok and self._duration_minutes > 0:
            self._expires_at = time.monotonic() + (self._duration_minutes * 60)
        else:
            self._expires_at = None
        return ok

    def disable(self) -> bool:
        """Allow Windows to sleep normally again."""
        ok = _set_execution_state(ES_CONTINUOUS)
        self._active = False
        self._duration_minutes = 0
        self._expires_at = None
        return ok

    def refresh_and_state(self) -> KeepAwakeState:
        """Check expiration and re-assert the state if active.

        Call periodically (e.g. once per second or from a UI timer).
        Returns the updated KeepAwakeState.
        """
        if not self._active:
            return KeepAwakeState(active=False)

        remaining: int | None = None
        if self._expires_at is not None:
            left = self._expires_at - time.monotonic()
            if left <= 0:
                self.disable()
                return KeepAwakeState(active=False)
            remaining = int(left)

        flags = ES_CONTINUOUS | ES_SYSTEM_REQUIRED
        if self._keep_display:
            flags |= ES_DISPLAY_REQUIRED
        _set_execution_state(flags)

        return KeepAwakeState(
            active=True,
            keep_display=self._keep_display,
            duration_minutes=self._duration_minutes,
            remaining_seconds=remaining,
        )

    def close(self) -> None:
        if self._active:
            self.disable()
