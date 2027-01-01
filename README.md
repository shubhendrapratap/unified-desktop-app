# Windows Tools

A unified Windows desktop utility for **display refresh rate control**, **brightness control**, **power plan switching**, **live CPU/GPU monitoring**, **safe cleanup**, **system tools**, and an **anti-cheat-safe in-game FPS overlay** — with **Light / Dark / System (Auto)** themes.

> **[Download Windows Tools v1.0.0 (`WinTools.exe`)](https://github.com/shubhendrapratap/unified-desktop-app/releases/tag/v1.0.0)** · **[Visit Landing Page](https://shubhendrapratap.github.io/unified-desktop-app/)**

## Screenshots

| Dark Mode | Light Mode |
| :---: | :---: |
| ![Windows Tools Dark Mode](docs/screenshots/dashboard-dark.png) | ![Windows Tools Light Mode](docs/screenshots/dashboard-light.png) |

### Single-Line In-Game Overlay (`Ctrl+Shift+O`)

![Single-line In-Game Overlay](docs/screenshots/overlay.png)

### Scrollable Settings (Sticky Save Bars)

<p align="center">
  <img src="docs/screenshots/settings-dark.png" alt="Windows Tools Settings" width="460" />
</p>

## Features

- **Refresh Rate Control**: Lists only valid Hz modes for your active resolution and color depth (multi-monitor aware), validates modes with `CDS_TEST` before applying, and shows a **15-second auto-revert confirmation dialog** on manual switches.
- **Brightness Control**:
  - Built-in laptop displays via Windows **WMI** (fast persistent worker pipe).
  - External monitors via **DDC/CI** (`dxva2.dll`).
  - Smooth `0–100%` slider with `120 ms` debouncing.
- **Live CPU & GPU Monitoring**:
  - **CPU**: Temperature (°C via `LibreHardwareMonitorLib.dll`), radial arc gauge, utilization %, clock speed (GHz), RAM usage bar, and a smooth hoverable 60-second sparkline chart.
  - **GPU**: Temperature (°C), radial arc gauge, utilization %, VRAM bar, power draw (W), core clock, and fan speed via **NVML** (`nvidia-ml-py` with automatic retry & transient P-state caching), with throttled fallbacks to `nvidia-smi` and LibreHardwareMonitor.
- **Single-Line In-Game Overlay**: Frameless, always-on-top, click-through HUD bar showing live **FPS · GPU °C/% · CPU °C/% · RAM** while gaming.
  - Toggle anytime with **`Ctrl+Shift+O`** (customizable global Win32 hotkey), the **Overlay** header button, the **System Tray**, or automatically when a configured game launches.
  - Reads live anti-cheat-safe FPS via bundled **Intel PresentMon v2.6.1** (Windows ETW, zero DLL injection) or **RTSS / MSI Afterburner** if running.
- **Power Plans & Quick Presets**: Switch active Windows power plans and apply one-click presets (*Battery Saver*, *Balanced*, *Gaming*) with animated pill toggles.
- **C: Drive Cleanup & Space Analyzer**: Built-in safe scanner & cleaner (header button, system tray menu, or `python -m core.cleanup --scan`) for temp files, leftover NVIDIA driver installer caches, GPU shader caches, browser caches (keeps logins/bookmarks/history), Recycle Bin, and optional developer caches (`uv`, `pip`, `npm`/`Yarn`) — never touches personal folders, installed apps, symlinks/junctions, or `Windows\Installer`. Includes a multi-drive **Space Analyzer** tab to drill down into large folders and open them in Explorer.
- **Keep Awake (Caffeine) Mode**: Quick toggle in the header and system tray (`30m`, `1h`, `2h`, or *Until turned off*) using Windows `SetThreadExecutionState` to prevent sleep and display shutoff during downloads, builds, or presentations. Automatically releases on exit.
- **Thermal & RAM Alerts**: Sustained CPU/GPU temperature and high-memory toast notifications with configurable thresholds and cooldowns in **Settings**.
- **System Tools** (*Processes*, *Startup*, *Battery & Drives*, *Network & Fix*):
  - **Processes**: Top CPU/RAM resource hogs with safe *End Task* (protects critical Windows system processes and the app itself).
  - **Startup Manager**: Inspects `HKCU`/`HKLM` `Run` keys and Startup folders using Windows' native `StartupApproved` flags for reversible enable/disable, *Open Location*, and delete.
  - **Battery & Drives Health**: OS/uptime overview, battery design vs. full-charge capacity, wear %, cycle count, live charge/discharge rate, official `powercfg /batteryreport` shortcut, and SSD/HDD SMART temps & wear via native Windows Storage CIM (or LibreHardwareMonitor when available).
  - **Network & Quick Fix**: Live download/upload speed readout, ping diagnostics (Router / `1.1.1.1` / `dns.google`), *Flush DNS*, *Restart Explorer*, and streaming *DISM CheckHealth*, *sfc /scannow*, and *DISM RestoreHealth* runners.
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

3. **Optional live FPS binary** (already bundled inside Release `WinTools.exe`):
   - Download `PresentMon-*-x64.exe` from [GameTechDev/PresentMon Releases](https://github.com/GameTechDev/PresentMon/releases), rename it to `PresentMon64.exe`, and place it in the project root folder (ignored by git).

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
- Sensor poll interval, thermal/RAM alert thresholds, and refresh-rate revert timeout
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
│   ├── alerts.py            # Cooldown-gated thermal & RAM alert evaluator
│   ├── automation.py        # Unified Game Profile + AC/Battery engine
│   ├── brightness.py        # WMI laptop + DDC/CI external brightness controller
│   ├── cleanup.py           # Safe C: cleanup & multi-drive Space Analyzer (also CLI)
│   ├── display.py           # Win32 multi-monitor & safe refresh rate switching
│   ├── fps.py               # Read-only FPS reader (RTSS shared memory + Intel PresentMon v2)
│   ├── health.py            # Battery health (CIM/WMI) & system overview helpers
│   ├── hotkey.py            # Win32 RegisterHotKey global shortcut manager
│   ├── keep_awake.py        # SetThreadExecutionState Keep Awake controller
│   ├── monitor.py           # LibreHardwareMonitorLib + psutil + NVML/nvidia-smi + process hogs + SMART
│   ├── netfix.py            # Live net speed, ping test, Flush DNS, Explorer restart, SFC/DISM
│   ├── power.py             # AC/battery status & powercfg management
│   ├── settings.py          # settings.json persistence, UAC & autostart helpers
│   └── startup.py           # Registry & Startup folder manager (StartupApproved flags)
└── ui/
    ├── main_window.py       # Main dashboard UI (scrollable, navigation pills, radial gauges)
    ├── overlay.py           # Single-line click-through in-game FPS/temp/usage HUD
    ├── widgets.py           # RadialGauge, animated ToggleSwitch, InteractiveCard
    ├── cleanup_dialog.py    # Tabbed C: Drive Cleanup & Space Analyzer dialog
    ├── tools_dialog.py      # Tabbed System Tools (Processes, Startup, Health, Net & Fix)
    ├── charts.py            # Smooth hoverable QPainter sparklines
    ├── revert_dialog.py     # 15s keep/revert confirmation dialog
    ├── settings_dialog.py   # Scrollable Settings modal with sticky Save bars
    ├── tray.py              # Procedural tray icon & quick menu
    └── theme.py             # Light, Dark & System-adaptive palette + Qt stylesheet
```

*(Earlier standalone scripts — `launcher.py`, `temp-monitor.py`, `profile-switcher.pyw`, and `tools.json` — are kept in the folder as legacy reference. Avoid running separate refresh-rate scripts at the same time as `WinTools.exe`.)*

## Notes

- **CPU Temperature**: Windows restricts CPU sensor access to elevated processes; always running as Administrator enables `LibreHardwareMonitorLib.dll` temperature readings.
- **Hidden Power Plans**: On some Modern Standby laptops, `powercfg /list` only shows `Balanced` until the *High Performance* plan is manually enabled. You can pick any available plan inside **Settings**.
- **Windows SmartScreen**: Prebuilt `WinTools.exe` releases are currently unsigned PyInstaller executables requesting Administrator privileges. On first run Windows may show *"Windows protected your PC"* — click **More info → Run anyway**, or verify the SHA-256 checksum on the Releases page / build from source.
- **Logs**: Runtime automation events are written to `win_tools.log` (automatically rotated at 512 KB and excluded from git).

## Third-Party Credits & Licenses

- **[LibreHardwareMonitor](https://github.com/LibreHardwareMonitor/LibreHardwareMonitor)** (`LibreHardwareMonitorLib.dll`) — MPL-2.0
- **[Intel PresentMon](https://github.com/GameTechDev/PresentMon)** (`PresentMon64.exe`, v2.6.1) — MIT
- **PySide6** (LGPL-3.0), **psutil** (BSD-3-Clause), **nvidia-ml-py** (BSD-3-Clause)
