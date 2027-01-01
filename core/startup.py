"""Windows Startup App Manager.

Lists startup entries from:
- HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run
- HKLM\\Software\\Microsoft\\Windows\\CurrentVersion\\Run
- HKLM\\Software\\WOW6432Node\\Microsoft\\Windows\\CurrentVersion\\Run
- User & All-Users Startup folders

Respects Windows Task Manager's StartupApproved binary flags so toggling
enables/disables entries non-destructively without deleting the command.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import winreg
from dataclasses import dataclass

_RUN_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
_RUN_WOW_PATH = r"Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Run"
_APPROVED_RUN_PATH = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run"
_APPROVED_RUN32_PATH = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run32"
_APPROVED_FOLDER_PATH = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\StartupFolder"

_EXE_EXTRACT_RE = re.compile(r'^\s*"([^"]+)"|^\s*(\S+\.exe)\b', re.IGNORECASE)


@dataclass(frozen=True)
class StartupEntry:
    name: str
    command: str
    source: str       # "HKCU Run" | "HKLM Run" | "HKLM (x86) Run" | "User Folder" | "Common Folder"
    enabled: bool
    kind: str         # "registry" | "folder"
    hive_name: str    # "HKCU" | "HKLM" | ""
    reg_path: str     # Run subkey path (registry only)
    approved_path: str
    file_path: str = ""
    can_toggle: bool = True

    @property
    def target_executable(self) -> str:
        if self.kind == "folder" and self.file_path:
            return self.file_path
        m = _EXE_EXTRACT_RE.match(self.command or "")
        if m:
            return m.group(1) or m.group(2) or ""
        return self.command


def _hive_from_name(name: str) -> int:
    return winreg.HKEY_CURRENT_USER if name == "HKCU" else winreg.HKEY_LOCAL_MACHINE


def _read_approved_map(hive: int, subkey: str) -> dict[str, bool]:
    """Read Explorer StartupApproved entries. Even first byte (0x02/0x06) => enabled."""
    result: dict[str, bool] = {}
    try:
        with winreg.OpenKey(hive, subkey, 0, winreg.KEY_READ) as key:
            idx = 0
            while True:
                try:
                    name, val, reg_type = winreg.EnumValue(key, idx)
                    idx += 1
                    if reg_type == winreg.REG_BINARY and isinstance(val, (bytes, bytearray)) and len(val) >= 1:
                        # Task Manager uses 0x02/0x06 for enabled, 0x03/0x01 for disabled
                        result[name] = (val[0] & 1) == 0
                except OSError:
                    break
    except OSError:
        pass
    return result


def _write_approved_state(hive: int, approved_path: str, name: str, enabled: bool) -> tuple[bool, str]:
    # Standard 12-byte Explorer StartupApproved payload
    flag = 0x02 if enabled else 0x03
    payload = bytes([flag, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00])
    try:
        with winreg.CreateKeyEx(hive, approved_path, 0, winreg.KEY_SET_VALUE) as key:
            winreg.SetValueEx(key, name, 0, winreg.REG_BINARY, payload)
        return True, f"{'Enabled' if enabled else 'Disabled'} '{name}'."
    except PermissionError:
        return False, f"Administrator permission required to change '{name}'."
    except OSError as exc:
        return False, f"Failed to update '{name}': {exc}"


def _list_run_key(
    hive_name: str,
    run_path: str,
    approved_path: str,
    source_label: str,
) -> list[StartupEntry]:
    hive = _hive_from_name(hive_name)
    approved = _read_approved_map(hive, approved_path)
    entries: list[StartupEntry] = []
    try:
        with winreg.OpenKey(hive, run_path, 0, winreg.KEY_READ) as key:
            idx = 0
            while True:
                try:
                    name, val, reg_type = winreg.EnumValue(key, idx)
                    idx += 1
                    if reg_type not in (winreg.REG_SZ, winreg.REG_EXPAND_SZ):
                        continue
                    command = str(val or "").strip()
                    if not name:
                        continue
                    enabled = approved.get(name, True)
                    entries.append(
                        StartupEntry(
                            name=name,
                            command=command,
                            source=source_label,
                            enabled=enabled,
                            kind="registry",
                            hive_name=hive_name,
                            reg_path=run_path,
                            approved_path=approved_path,
                        )
                    )
                except OSError:
                    break
    except OSError:
        pass
    return entries


def _list_startup_folder(folder_path: str, hive_name: str, source_label: str) -> list[StartupEntry]:
    if not folder_path or not os.path.isdir(folder_path):
        return []
    hive = _hive_from_name(hive_name)
    approved = _read_approved_map(hive, _APPROVED_FOLDER_PATH)
    entries: list[StartupEntry] = []
    try:
        with os.scandir(folder_path) as it:
            for item in it:
                if item.name.lower() == "desktop.ini":
                    continue
                if not item.is_file(follow_symlinks=False):
                    continue
                enabled = approved.get(item.name, True)
                entries.append(
                    StartupEntry(
                        name=item.name,
                        command=item.path,
                        source=source_label,
                        enabled=enabled,
                        kind="folder",
                        hive_name=hive_name,
                        reg_path="",
                        approved_path=_APPROVED_FOLDER_PATH,
                        file_path=item.path,
                    )
                )
    except OSError:
        pass
    return entries


def list_startup_entries() -> list[StartupEntry]:
    """Return all user and machine startup entries sorted by enabled then name."""
    entries: list[StartupEntry] = []
    entries.extend(_list_run_key("HKCU", _RUN_PATH, _APPROVED_RUN_PATH, "HKCU Run"))
    entries.extend(_list_run_key("HKLM", _RUN_PATH, _APPROVED_RUN_PATH, "HKLM Run"))
    entries.extend(_list_run_key("HKLM", _RUN_WOW_PATH, _APPROVED_RUN32_PATH, "HKLM (x86) Run"))

    user_startup = os.path.join(
        os.environ.get("APPDATA", ""),
        "Microsoft",
        "Windows",
        "Start Menu",
        "Programs",
        "Startup",
    )
    common_startup = os.path.join(
        os.environ.get("PROGRAMDATA", r"C:\ProgramData"),
        "Microsoft",
        "Windows",
        "Start Menu",
        "Programs",
        "Startup",
    )
    entries.extend(_list_startup_folder(user_startup, "HKCU", "User Folder"))
    entries.extend(_list_startup_folder(common_startup, "HKLM", "Common Folder"))

    entries.sort(key=lambda e: (not e.enabled, e.name.lower(), e.source))
    return entries


def set_startup_enabled(entry: StartupEntry, enabled: bool) -> tuple[bool, str]:
    """Enable or disable a startup entry via Explorer's StartupApproved key."""
    hive = _hive_from_name(entry.hive_name)
    return _write_approved_state(hive, entry.approved_path, entry.name, enabled)


def remove_startup_entry(entry: StartupEntry) -> tuple[bool, str]:
    """Permanently delete a startup entry (registry value or Startup folder file)."""
    if entry.kind == "folder":
        if not entry.file_path or not os.path.isfile(entry.file_path):
            return False, "Startup file no longer exists."
        try:
            os.remove(entry.file_path)
            return True, f"Removed '{entry.name}' from Startup folder."
        except PermissionError:
            return False, f"Administrator permission required to remove '{entry.name}'."
        except OSError as exc:
            return False, f"Failed to remove '{entry.name}': {exc}"

    hive = _hive_from_name(entry.hive_name)
    try:
        with winreg.OpenKey(hive, entry.reg_path, 0, winreg.KEY_SET_VALUE) as key:
            winreg.DeleteValue(key, entry.name)
        return True, f"Removed '{entry.name}' from {entry.source}."
    except FileNotFoundError:
        return True, f"'{entry.name}' was already removed."
    except PermissionError:
        return False, f"Administrator permission required to remove '{entry.name}'."
    except OSError as exc:
        return False, f"Failed to remove '{entry.name}': {exc}"


def open_startup_location(entry: StartupEntry) -> bool:
    """Open the executable/shortcut location in Explorer when available."""
    target = os.path.expandvars(entry.target_executable or "").strip()
    if target and os.path.exists(target):
        try:
            if os.path.isdir(target):
                os.startfile(target)
            else:
                subprocess.Popen(["explorer.exe", f"/select,{target}"])
            return True
        except OSError:
            pass
    if entry.kind == "folder" and entry.file_path:
        parent = os.path.dirname(entry.file_path)
        if os.path.isdir(parent):
            try:
                os.startfile(parent)
                return True
            except OSError:
                pass
    return False
