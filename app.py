"""Windows Tools — Unified refresh rate, brightness, power & CPU/GPU monitor.

Always requests Administrator privileges on launch so CPU temperature sensors
can be read through LibreHardwareMonitorLib.dll.
"""

from __future__ import annotations

import ctypes
import sys

from PySide6.QtWidgets import QApplication, QMessageBox

from core.settings import ensure_admin, load_settings
from ui.main_window import MainWindow
from ui.theme import build_stylesheet, get_palette, resolve_theme
from ui.tray import build_app_icon

ERROR_ALREADY_EXISTS = 183
_MUTEX_NAME = "Local\\WindowsToolsUnifiedAppMutex"


def _acquire_single_instance() -> int | None:
    handle = ctypes.windll.kernel32.CreateMutexW(None, False, _MUTEX_NAME)
    if not handle:
        return None
    if ctypes.windll.kernel32.GetLastError() == ERROR_ALREADY_EXISTS:
        ctypes.windll.kernel32.CloseHandle(handle)
        return None
    return int(handle)


def main() -> int:
    # Always launch with Administrator privileges unless explicitly bypassed for debugging
    if "--allow-non-admin" not in sys.argv:
        if not ensure_admin():
            tmp_app = QApplication(sys.argv)
            QMessageBox.critical(
                None,
                "Administrator Rights Required",
                "Windows Tools needs Administrator privileges to read CPU temperatures "
                "and manage display/power settings.\n\nPlease approve the UAC prompt and try again.",
            )
            tmp_app.quit()
            return 1

    mutex = _acquire_single_instance()
    if mutex is None:
        tmp_app = QApplication(sys.argv)
        QMessageBox.information(
            None,
            "Windows Tools",
            "Windows Tools is already running (check your system tray).",
        )
        tmp_app.quit()
        return 0

    app = QApplication(sys.argv)
    app.setApplicationName("Windows Tools")
    app.setQuitOnLastWindowClosed(False)
    settings = load_settings()
    pal = get_palette(resolve_theme(settings.get("theme", "system")))
    app.setWindowIcon(build_app_icon(color_hex=pal.accent, is_light=(pal.name == "light")))
    app.setStyleSheet(build_stylesheet(pal))

    win = MainWindow(settings)

    start_min = bool(settings.get("start_minimized", False)) or ("--minimized" in sys.argv)
    if not start_min:
        win.show()

    exit_code = app.exec()
    ctypes.windll.kernel32.CloseHandle(mutex)
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
