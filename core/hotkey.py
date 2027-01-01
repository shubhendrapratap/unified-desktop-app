"""Native Win32 global hotkey registration integrated with Qt's event loop."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from typing import Callable

from PySide6.QtCore import QAbstractNativeEventFilter, QCoreApplication

WM_HOTKEY = 0x0312
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000

_SPECIAL_VKS: dict[str, int] = {
    "SPACE": 0x20,
    "TAB": 0x09,
    "ENTER": 0x0D,
    "ESC": 0x1B,
    "ESCAPE": 0x1B,
    "HOME": 0x24,
    "END": 0x23,
    "INSERT": 0x2D,
    "DELETE": 0x2E,
    "DEL": 0x2E,
    "PGUP": 0x21,
    "PGDN": 0x22,
    "UP": 0x26,
    "DOWN": 0x28,
    "LEFT": 0x25,
    "RIGHT": 0x27,
    "~": 0xC0,
    "`": 0xC0,
}


def parse_hotkey(shortcut: str) -> tuple[int, int] | None:
    """Parse a string like 'Ctrl+Shift+O' or 'F9' into (win32_mods, vk_code)."""
    raw = (shortcut or "").strip()
    if not raw:
        return None
    parts = [p.strip() for p in raw.replace("-", "+").split("+") if p.strip()]
    if not parts:
        return None

    mods = MOD_NOREPEAT
    vk: int | None = None
    for part in parts:
        up = part.upper()
        if up in ("CTRL", "CONTROL"):
            mods |= MOD_CONTROL
        elif up == "SHIFT":
            mods |= MOD_SHIFT
        elif up == "ALT":
            mods |= MOD_ALT
        elif up in ("WIN", "SUPER", "META"):
            mods |= MOD_WIN
        elif up.startswith("F") and up[1:].isdigit():
            num = int(up[1:])
            if 1 <= num <= 24:
                vk = 0x70 + (num - 1)
        elif up in _SPECIAL_VKS:
            vk = _SPECIAL_VKS[up]
        elif len(up) == 1 and ("A" <= up <= "Z" or "0" <= up <= "9"):
            vk = ord(up)
        else:
            return None

    if vk is None:
        return None
    return mods, vk


class _HotKeyFilter(QAbstractNativeEventFilter):
    def __init__(self, callbacks: dict[int, Callable[[], None]]) -> None:
        super().__init__()
        self._callbacks = callbacks

    def nativeEventFilter(self, event_type, message):
        if event_type in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
            try:
                msg = wintypes.MSG.from_address(int(message))
                if msg.message == WM_HOTKEY:
                    hk_id = int(msg.wParam)
                    cb = self._callbacks.get(hk_id)
                    if cb is not None:
                        cb()
                        return True, 0
            except Exception:
                pass
        return False, 0


class GlobalHotkeyManager:
    """Registers and cleans up Win32 global hotkeys on the Qt GUI thread."""

    def __init__(self) -> None:
        self._callbacks: dict[int, Callable[[], None]] = {}
        self._next_id = 1001
        self._filter = _HotKeyFilter(self._callbacks)
        self._installed = False

    def _ensure_installed(self) -> None:
        if not self._installed:
            app = QCoreApplication.instance()
            if app is not None:
                app.installNativeEventFilter(self._filter)
                self._installed = True

    def register(self, shortcut: str, callback: Callable[[], None]) -> tuple[bool, int | None]:
        parsed = parse_hotkey(shortcut)
        if parsed is None:
            return False, None
        mods, vk = parsed
        self._ensure_installed()
        hk_id = self._next_id
        self._next_id += 1
        try:
            ok = bool(ctypes.windll.user32.RegisterHotKey(None, hk_id, mods, vk))
        except OSError:
            return False, None
        if not ok:
            return False, None
        self._callbacks[hk_id] = callback
        return True, hk_id

    def unregister(self, hk_id: int | None) -> None:
        if hk_id is None:
            return
        self._callbacks.pop(hk_id, None)
        try:
            ctypes.windll.user32.UnregisterHotKey(None, int(hk_id))
        except OSError:
            pass

    def close(self) -> None:
        for hk_id in list(self._callbacks.keys()):
            self.unregister(hk_id)
        if self._installed:
            app = QCoreApplication.instance()
            if app is not None:
                app.removeNativeEventFilter(self._filter)
            self._installed = False
