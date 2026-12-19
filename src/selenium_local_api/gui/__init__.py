"""The window (PySide6)."""

import sys
import threading

from PySide6.QtCore import QTimer
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import QApplication

from ..activity_log import ActivityLog
from ..app_info import NAME, RESOURCES, TITLE
from ..browser import Browser
from ..config import Settings
from ..passwords import Passwords
from ..status import ServerStatus
from .main_window import MainWindow


def run_window(
    settings: Settings,
    browser: Browser,
    passwords: Passwords,
    log: ActivityLog,
    status: ServerStatus,
    stop: threading.Event,
) -> None:
    """Shows the window and returns when it is closed, or when ``stop`` is set."""
    if sys.platform == "win32":
        import ctypes

        # otherwise the taskbar shows the window with Python's icon
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(NAME)
    app = QApplication([NAME])
    app.setApplicationDisplayName(TITLE)
    app.setDesktopFileName(NAME)
    icon = QPixmap()
    icon.loadFromData((RESOURCES / "icon.png").read_bytes())
    app.setWindowIcon(QIcon(icon))

    window = MainWindow(settings, browser, passwords, log, status)
    window.show()
    # (the timer also gives Python a chance to run its signal handlers, which set `stop`)
    timer = QTimer()
    timer.timeout.connect(lambda: app.quit() if stop.is_set() else None)
    timer.start(200)
    app.exec()
