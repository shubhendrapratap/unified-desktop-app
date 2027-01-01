"""Settings persistence, paths, UAC admin elevation, and autostart helpers."""

from __future__ import annotations

import copy
import ctypes
import json
import os
import sys
import winreg
from typing import Any

APP_NAME = "Windows Tools"
AUTOSTART_VALUE_NAME = "WindowsToolsUnified"
AUTOSTART_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"

HIGH_PERFORMANCE_PLAN_GUID = "8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c"
BALANCED_PLAN_GUID = "381b4222-f694-41f0-9685-ff5bb260df2e"

if getattr(sys, "frozen", False):
    APP_DIR = os.path.dirname(os.path.abspath(sys.executable))
    RESOURCE_DIR = getattr(sys, "_MEIPASS", APP_DIR)
else:
    APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    RESOURCE_DIR = APP_DIR

SETTINGS_PATH = os.path.join(APP_DIR, "settings.json")
LOG_PATH = os.path.join(APP_DIR, "win_tools.log")

DEFAULT_SETTINGS: dict[str, Any] = {
    "theme": "system",
    "games": [
        "Expedition33_Steam.exe",
        "valorant.exe",
        "GTA5_Enhanced.exe",
    ],
    "ac_hz": 144,
    "battery_hz": 60,
    "gaming_hz": 144,
    "gaming_power_plan": HIGH_PERFORMANCE_PLAN_GUID,
    "auto_power_hz": True,
    "auto_game_profile": True,
    "poll_interval_ms": 1500,
    "automation_poll_seconds": 4,
    "confirm_revert_seconds": 15,
    "minimize_to_tray": True,
    "start_minimized": False,
    "cpu_warn_temp": 80,
    "cpu_hot_temp": 95,
    "gpu_warn_temp": 75,
    "gpu_hot_temp": 85,
    "alerts_enabled": True,
    "ram_warn_percent": 90,
    "alert_cooldown_seconds": 180,
    "overlay_enabled": False,
    "overlay_auto_game": True,
    "overlay_hotkey": "Ctrl+Shift+O",
    "overlay_position": "top-left",
    "overlay_opacity": 82,
    "presets": [
        {"name": "Battery Saver", "hz": 60, "brightness": 35, "plan": BALANCED_PLAN_GUID},
        {"name": "Balanced", "hz": 144, "brightness": 65, "plan": BALANCED_PLAN_GUID},
        {"name": "Gaming", "hz": 144, "brightness": 100, "plan": HIGH_PERFORMANCE_PLAN_GUID},
    ],
}


def find_resource(filename: str) -> str:
    """Locate a bundled DLL/resource in either APP_DIR or PyInstaller _MEIPASS."""
    candidate_app = os.path.join(APP_DIR, filename)
    if os.path.isfile(candidate_app):
        return candidate_app
    candidate_res = os.path.join(RESOURCE_DIR, filename)
    if os.path.isfile(candidate_res):
        return candidate_res
    return candidate_app


def load_settings() -> dict[str, Any]:
    """Load settings.json merged onto DEFAULT_SETTINGS."""
    data = copy.deepcopy(DEFAULT_SETTINGS)
    if not os.path.isfile(SETTINGS_PATH):
        save_settings(data)
        return data
    try:
        with open(SETTINGS_PATH, "r", encoding="utf-8") as f:
            loaded = json.load(f)
        if isinstance(loaded, dict):
            for key, value in loaded.items():
                if key in data:
                    data[key] = value
                else:
                    data[key] = value
    except (OSError, json.JSONDecodeError):
        pass
    return data


def save_settings(settings: dict[str, Any]) -> bool:
    """Persist settings to settings.json."""
    try:
        tmp = SETTINGS_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(settings, f, indent=2)
        os.replace(tmp, SETTINGS_PATH)
        return True
    except OSError:
        return False


def is_admin() -> bool:
    """Return True if the current process has Administrator privileges."""
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except OSError:
        return False


def _quote_arg(arg: str) -> str:
    if not arg:
        return '""'
    if any(ch in arg for ch in (' ', '\t', '"')):
        return '"' + arg.replace('"', '\\"') + '"'
    return arg


def relaunch_as_admin(extra_args: list[str] | None = None) -> bool:
    """Relaunch the current script/executable with Windows UAC elevation."""
    args_list: list[str] = []
    if not getattr(sys, "frozen", False):
        script = os.path.join(APP_DIR, "app.py")
        args_list.append(script)
        for a in sys.argv[1:]:
            args_list.append(a)
    else:
        for a in sys.argv[1:]:
            args_list.append(a)

    if extra_args:
        for a in extra_args:
            if a not in args_list:
                args_list.append(a)

    params = " ".join(_quote_arg(a) for a in args_list)
    ret = ctypes.windll.shell32.ShellExecuteW(
        None,
        "runas",
        sys.executable,
        params,
        APP_DIR,
        1,
    )
    return ret > 32


def ensure_admin() -> bool:
    """Ensure the process runs elevated.

    Returns True if already admin (caller should continue).
    If not admin, attempts UAC relaunch and exits the unprivileged process
    on success. Returns False only if elevation was denied/failed.
    """
    if is_admin():
        return True
    if relaunch_as_admin():
        sys.exit(0)
    return False


def _autostart_command() -> str:
    if getattr(sys, "frozen", False):
        return f'"{os.path.abspath(sys.executable)}" --minimized'
    pythonw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    exe = pythonw if os.path.isfile(pythonw) else sys.executable
    script = os.path.join(APP_DIR, "app.py")
    return f'"{exe}" "{script}" --minimized'


def is_autostart_enabled() -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, AUTOSTART_REG_PATH, 0, winreg.KEY_READ) as key:
            val, _ = winreg.QueryValueEx(key, AUTOSTART_VALUE_NAME)
            return bool(val)
    except OSError:
        return False


def set_autostart(enabled: bool) -> bool:
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            AUTOSTART_REG_PATH,
            0,
            winreg.KEY_SET_VALUE,
        ) as key:
            if enabled:
                winreg.SetValueEx(key, AUTOSTART_VALUE_NAME, 0, winreg.REG_SZ, _autostart_command())
            else:
                try:
                    winreg.DeleteValue(key, AUTOSTART_VALUE_NAME)
                except FileNotFoundError:
                    pass
        return True
    except OSError:
        return False
