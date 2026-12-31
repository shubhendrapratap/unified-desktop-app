import ctypes
import datetime
import os
import re
import subprocess
import time
from ctypes import wintypes

import psutil

# Process names of your games (lowercase). Add yours here.
GAMES = ["Expedition33_Steam.exe", "valorant.exe", "GTA5_Enhanced.exe"]

GAMING_PLAN = "8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c"  # High performance
GAMING_HZ = 144
POLL_SECONDS = 5
LOG_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "profile_switcher.log")

user32 = ctypes.WinDLL("user32", use_last_error=True)
ENUM_CURRENT_SETTINGS = -1
DM_PELSWIDTH = 0x00080000
DM_PELSHEIGHT = 0x00100000
DM_DISPLAYFREQUENCY = 0x00400000
CDS_UPDATEREGISTRY = 0x00000001
DISP_CHANGE_SUCCESSFUL = 0
CREATE_NO_WINDOW = 0x08000000


class DEVMODEW(ctypes.Structure):
    _fields_ = [
        ("dmDeviceName", wintypes.WCHAR * 32),
        ("dmSpecVersion", wintypes.WORD),
        ("dmDriverVersion", wintypes.WORD),
        ("dmSize", wintypes.WORD),
        ("dmDriverExtra", wintypes.WORD),
        ("dmFields", wintypes.DWORD),
        ("dmPositionX", ctypes.c_long),
        ("dmPositionY", ctypes.c_long),
        ("dmDisplayOrientation", wintypes.DWORD),
        ("dmDisplayFixedOutput", wintypes.DWORD),
        ("dmColor", ctypes.c_short),
        ("dmDuplex", ctypes.c_short),
        ("dmYResolution", ctypes.c_short),
        ("dmTTOption", ctypes.c_short),
        ("dmCollate", ctypes.c_short),
        ("dmFormName", wintypes.WCHAR * 32),
        ("dmLogPixels", wintypes.WORD),
        ("dmBitsPerPel", wintypes.DWORD),
        ("dmPelsWidth", wintypes.DWORD),
        ("dmPelsHeight", wintypes.DWORD),
        ("dmDisplayFlags", wintypes.DWORD),
        ("dmDisplayFrequency", wintypes.DWORD),
        ("dmICMMethod", wintypes.DWORD),
        ("dmICMIntent", wintypes.DWORD),
        ("dmMediaType", wintypes.DWORD),
        ("dmDitherType", wintypes.DWORD),
        ("dmReserved1", wintypes.DWORD),
        ("dmReserved2", wintypes.DWORD),
        ("dmPanningWidth", wintypes.DWORD),
        ("dmPanningHeight", wintypes.DWORD),
    ]


def log(message):
    stamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with open(LOG_FILE, "a", encoding="utf-8") as f:
        f.write(f"{stamp}  {message}\n")


def game_running():
    names = {p.info["name"].lower() for p in psutil.process_iter(["name"]) if p.info["name"]}
    for game in GAMES:
        if game in names:
            return game
    return None


def get_active_plan():
    out = subprocess.run(["powercfg", "/getactivescheme"], capture_output=True,
                         text=True, creationflags=CREATE_NO_WINDOW).stdout
    match = re.search(r"([0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12})", out)
    return match.group(1) if match else None


def set_power_plan(guid):
    subprocess.run(["powercfg", "/setactive", guid], check=False,
                   creationflags=CREATE_NO_WINDOW)


def get_current_mode():
    dm = DEVMODEW()
    dm.dmSize = ctypes.sizeof(DEVMODEW)
    if not user32.EnumDisplaySettingsW(None, ENUM_CURRENT_SETTINGS, ctypes.byref(dm)):
        return None
    return dm


def current_hz():
    mode = get_current_mode()
    return mode.dmDisplayFrequency if mode else None


def set_refresh_rate(hz):
    current = get_current_mode()
    if current is None:
        log("Could not read current display mode")
        return False
    if current.dmDisplayFrequency == hz:
        return True
    i = 0
    while True:
        mode = DEVMODEW()
        mode.dmSize = ctypes.sizeof(DEVMODEW)
        if not user32.EnumDisplaySettingsW(None, i, ctypes.byref(mode)):
            break
        if (mode.dmPelsWidth == current.dmPelsWidth
                and mode.dmPelsHeight == current.dmPelsHeight
                and mode.dmBitsPerPel == current.dmBitsPerPel
                and mode.dmDisplayFrequency == hz):
            mode.dmFields = DM_PELSWIDTH | DM_PELSHEIGHT | DM_DISPLAYFREQUENCY
            result = user32.ChangeDisplaySettingsExW(None, ctypes.byref(mode), None,
                                                     CDS_UPDATEREGISTRY, None)
            if result == DISP_CHANGE_SUCCESSFUL:
                return True
            log(f"ChangeDisplaySettingsExW returned {result}")
            return False
        i += 1
    log(f"No {hz} Hz mode found")
    return False


def set_refresh_rate_with_retry(hz, attempts=5):
    for _ in range(attempts):
        try:
            if set_refresh_rate(hz):
                return True
        except Exception as e:
            log(f"Error setting refresh rate: {e}")
        time.sleep(3)
    return False


def main():
    log("Profile switcher started")
    saved = None  # (power plan GUID, refresh rate) to restore after the game
    while True:
        try:
            game = game_running()
            if game and saved is None:
                saved = (get_active_plan(), current_hz())
                log(f"{game} detected. Saved plan {saved[0]} and {saved[1]} Hz")
                set_power_plan(GAMING_PLAN)
                if set_refresh_rate_with_retry(GAMING_HZ):
                    log(f"Gaming profile on: High performance, {GAMING_HZ} Hz")
                else:
                    log(f"Gaming profile partly applied: {GAMING_HZ} Hz failed")
            elif not game and saved is not None:
                plan, hz = saved
                if plan:
                    set_power_plan(plan)
                if hz:
                    set_refresh_rate_with_retry(hz)
                log(f"Game closed. Restored plan {plan} and {hz} Hz")
                saved = None
        except Exception as e:
            log(f"Unexpected error: {e}")
        time.sleep(POLL_SECONDS)


if __name__ == "__main__":
    main()