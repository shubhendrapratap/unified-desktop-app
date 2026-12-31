# Windows Tools

A unified Windows desktop utility for **display refresh rate control**, **brightness control**, **power plan switching**, and **live CPU/GPU monitoring** in a single app — with **Light / Dark / System (Auto)** themes and automatic AC/battery + gaming profile switching.

## Features

- **Refresh Rate Control**: Lists only valid Hz modes for your active resolution and color depth (multi-monitor aware), validates modes with `CDS_TEST` before applying, and shows a **15-second auto-revert confirmation dialog** on manual switches.
- **Brightness Control**:
  - Built-in laptop displays via Windows **WMI** (fast persistent worker pipe).
  - External monitors via **DDC/CI** (`dxva2.dll`).
  - Smooth `0–100%` slider with `120 ms` debouncing.
- **Live CPU & GPU Monitoring**:
  - **CPU**: Temperature (°C via `LibreHardwareMonitorLib.dll`), total usage %, clock speed (GHz), RAM usage bar, and a rolling 60-second sparkline chart.
  - **GPU**: Temperature (°C), utilization %, VRAM bar, power draw (W), core clock, and fan speed via **NVML** (`nvidia-ml-py`), with automatic fallbacks to `nvidia-smi` and LibreHardwareMonitor.
- **Power Plans & Quick Presets**: Switch active Windows power plans and apply one-click presets (*Battery Saver*, *Balanced*, *Gaming*).
- **Unified Automation Engine** (no script conflicts):
  - Priority: **Manual Pause > Game Profile > AC/Battery Auto Hz**.
  - Detects configured game executables (case-insensitive), switches to your gaming power plan + target Hz, and restores your previous plan & Hz when the game closes.
- **System Tray Integration**: Close-to-tray support, live tooltip telemetry summary, quick refresh rate menu, brightness `±10%`, pause/resume automation, and single-instance lock.
- **Always-Admin Elevation**: Automatically requests Windows UAC elevation on launch so CPU temperature sensors work reliably.
- **Adaptive Themes**: Defaults to **System (Follow Windows)** — automatically switches live between Light and Dark mode when your Windows appearance setting changes. Also manually selectable in **Settings** or from the tray **Appearance** menu.

## Requirements

- Windows 10 or Windows 11
- Python 3.10+ (tested on Python 3.12)
- NVIDIA GPU optional (recommended for full NVML telemetry; other GPUs fall back to LibreHardwareMonitor where supported)

## Setup

1. **Install Python dependencies**:
   ```powershell
   pip install -r requirements.txt
   ```

2. **Add LibreHardwareMonitor DLLs** (ignored by git):
   - Download the latest release of [LibreHardwareMonitor](https://github.com/LibreHardwareMonitor/LibreHardwareMonitor/releases) and place `LibreHardwareMonitorLib.dll` and `HidSharp.dll` in the project root folder.
   - Run the dependency script to download and unblock the required `.NET` support DLLs:
     ```powershell
     .\get-deps.ps1
     ```

## Usage

- **From source**: Double-click `Run Windows Tools.bat` or run:
  ```powershell
  pythonw app.py
  ```
  *(Windows will prompt for Administrator approval via UAC so CPU temperature sensors can be read.)*

- **Build standalone `.exe`**:
  ```powershell
  .\build.ps1
  ```
  Outputs `dist\WinTools.exe` with an embedded `requireAdministrator` UAC manifest and bundled DLLs.

- **Optional flags**:
  - `--minimized` — start hidden in the system tray.
  - `--allow-non-admin` — skip automatic UAC elevation (for debugging/UI testing; CPU temperature will show `N/A`).

## Configuration

A `settings.json` file is auto-generated on first run and can be edited from the in-app **Settings** dialog:

- **Appearance**: `system` (follow Windows light/dark), `light`, or `dark`
- Refresh rate targets for **AC power**, **Battery**, and **Gaming**
- **Gaming power plan** GUID
- List of **game `.exe` names** (case-insensitive)
- Sensor poll interval and refresh-rate revert timeout
- Minimize-to-tray, start minimized, and launch-with-Windows toggle

## Project Structure

```text
windows-tools/
├── app.py                   # Entry point (UAC elevation, single-instance lock, tray startup)
├── build.ps1                # PyInstaller build script -> dist\WinTools.exe (--uac-admin)
├── get-deps.ps1             # Downloads required System.*.dll NuGet dependencies
├── requirements.txt         # Python dependencies
├── Run Windows Tools.bat    # Convenience launcher (pythonw app.py)
├── core/
│   ├── display.py           # Win32 multi-monitor & safe refresh rate switching
│   ├── brightness.py        # WMI laptop + DDC/CI external brightness controller
│   ├── power.py             # AC/battery status & powercfg management
│   ├── monitor.py           # LibreHardwareMonitorLib + psutil + NVML/nvidia-smi
│   ├── automation.py        # Unified Game Profile + AC/Battery engine
│   └── settings.py          # settings.json persistence, UAC & autostart helpers
└── ui/
    ├── main_window.py       # Main dashboard UI
    ├── charts.py            # Lightweight QPainter sparklines
    ├── revert_dialog.py     # 15s keep/revert confirmation dialog
    ├── settings_dialog.py   # Settings modal
    ├── tray.py              # Procedural tray icon & quick menu
    └── theme.py             # Light, Dark & System-adaptive palette + Qt stylesheet
```

*(Earlier standalone scripts — `launcher.py`, `temp-monitor.py`, `profile-switcher.pyw`, and `tools.json` — are kept in the folder as legacy reference. Avoid running separate refresh-rate scripts at the same time as `WinTools.exe`.)*

## Notes

- **CPU Temperature**: Windows restricts CPU sensor access to elevated processes; always running as Administrator enables `LibreHardwareMonitorLib.dll` temperature readings.
- **Hidden Power Plans**: On some Modern Standby laptops, `powercfg /list` only shows `Balanced` until the *High Performance* plan is manually enabled. You can pick any available plan inside **Settings**.
- **Logs**: Runtime automation events are written to `win_tools.log` (automatically rotated at 512 KB and excluded from git).
