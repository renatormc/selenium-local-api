"""The main window. It shows the state of the browser, which the API can change too, by polling it."""

from PySide6.QtCore import QTimer, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QFontDatabase, QKeySequence
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .. import chrome
from ..activity_log import ActivityLog
from ..app_info import TITLE
from ..browser import Browser, BrowserInfo, OpenBrowserRequest
from ..config import BrowserMode, Config, Settings
from ..passwords import Passwords
from ..status import Failed, Running, ServerStatus
from .passwords_dialog import PasswordsDialog
from .preferences_dialog import PreferencesDialog
from .widgets import (
    ERROR_COLOR,
    copy_button,
    error_label,
    heading,
    hint,
    in_background,
    mono,
    row,
    set_text,
)

_ON = "#3caa5a"
_OFF = "#808080"


def _button_style(color: str, hover: str) -> str:
    return (
        f"QPushButton {{ background: {color}; color: white; border: none; border-radius: 5px; padding: 9px;"
        f" font-size: 15px; }} QPushButton:hover {{ background: {hover}; }}"
        " QPushButton:focus { border: 1px solid palette(text); padding: 8px; }"
        " QPushButton:disabled { background: #808080; color: #e0e0e0; }"
    )


_OPEN_STYLE = _button_style("#286ec8", "#3a7fd8")
_CLOSE_STYLE = _button_style("#aa3232", "#bd4141")


class _Dot(QLabel):
    def __init__(self, color: str) -> None:
        super().__init__()
        self.setFixedSize(12, 12)
        self._color = ""
        self.set_color(color)

    def set_color(self, color: str) -> None:
        if color != self._color:
            self._color = color
            self.setStyleSheet(f"background: {color}; border-radius: 6px")


class MainWindow(QMainWindow):
    def __init__(
        self,
        settings: Settings,
        browser: Browser,
        passwords: Passwords,
        log: ActivityLog,
        status: ServerStatus,
    ) -> None:
        super().__init__()
        self._settings = settings
        self._browser = browser
        self._passwords = passwords
        self._log = log
        self._status = status
        self._shown_log_version = -1
        # text of the button while the browser is being opened or closed from here
        self._busy: str | None = None

        self.setWindowTitle(TITLE)
        self.setMinimumSize(440, 480)
        self.resize(560, 640)
        self._create_menu()
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(12)
        layout.addLayout(self._server_section())
        layout.addWidget(self._browser_section())
        layout.addLayout(self._log_section(), stretch=1)
        self.setCentralWidget(content)

        self.refresh()
        self._toggle.setFocus()
        timer = QTimer(self)
        timer.timeout.connect(self.refresh)
        timer.start(300)

    def _create_menu(self) -> None:
        menu = self.menuBar().addMenu("&File")
        preferences = menu.addAction("&Preferences…")
        preferences.setShortcut(QKeySequence("Ctrl+,"))
        preferences.triggered.connect(self._open_preferences)
        # with a broken settings file, saving would overwrite whatever the user has there
        preferences.setEnabled(not (isinstance(self._status, Failed) and self._status.broken_settings))
        menu.addAction("Pass&words…").triggered.connect(self._open_passwords)
        menu.addSeparator()
        close = menu.addAction("&Quit")
        close.setShortcut(QKeySequence("Ctrl+Q"))
        close.triggered.connect(self.close)

    def _open_preferences(self) -> None:
        dialog = PreferencesDialog(self, self._settings, self._log)
        dialog.exec()
        dialog.deleteLater()
        self.refresh()

    def _open_passwords(self) -> None:
        dialog = PasswordsDialog(self, self._passwords, self._log)
        dialog.exec()
        dialog.deleteLater()

    # ---- sections ----

    def _server_section(self) -> QVBoxLayout:
        layout = QVBoxLayout()
        self._token_notice = hint("(token required)")
        self._token_notice.setWordWrap(False)
        self._restart_notice = hint()
        match self._status:
            case Running(url):
                docs = QLabel(f'<a href="{url}/swagger-ui/">API docs (Swagger)</a>')
                docs.linkActivated.connect(lambda link: QDesktopServices.openUrl(QUrl(link)))
                layout.addLayout(
                    row(
                        QLabel("API:"), _Dot(_ON), mono(url), copy_button(url), docs, self._token_notice, None
                    )
                )
            case Failed(message, broken_settings):
                problem = error_label()
                layout.addWidget(problem)
                set_text(problem, f"The API was not started: {message}")
                if broken_settings:
                    layout.addWidget(hint("Fix the settings file (or delete it), then restart the app."))
        layout.addWidget(self._restart_notice)
        return layout

    def _browser_section(self) -> QFrame:
        card = QFrame()
        card.setObjectName("card")
        card.setStyleSheet(
            "#card { background: palette(base); border: 1px solid palette(mid); border-radius: 5px; }"
        )
        self._dot = _Dot(_OFF)
        self._title = heading()
        self._details = hint()
        self._note = hint()
        self._headless = QCheckBox("Headless (no visible window)")
        self._start_url = QLineEdit()
        self._start_url.setPlaceholderText("optional")
        self._options = QWidget()
        options = QVBoxLayout(self._options)
        options.setContentsMargins(0, 0, 0, 0)
        options.addWidget(self._headless)
        options.addLayout(row(QLabel("Open URL:"), self._start_url))
        self._toggle = QPushButton()
        self._toggle.clicked.connect(self._toggle_browser)
        self._start_url.returnPressed.connect(self._toggle.click)
        self._error = error_label()

        layout = QVBoxLayout(card)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)
        layout.addLayout(row(self._dot, self._title, None))
        for widget in (self._details, self._note, self._options, self._toggle, self._error):
            layout.addWidget(widget)
        return card

    def _log_section(self) -> QVBoxLayout:
        clear = QPushButton("Clear")
        clear.clicked.connect(self._clear_log)
        self._activity = QListWidget()
        self._activity.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        self._activity.setWordWrap(True)
        layout = QVBoxLayout()
        layout.addLayout(row(heading("Activity"), None, clear))
        layout.addWidget(self._activity)
        return layout

    def _clear_log(self) -> None:
        self._log.clear()
        self.refresh()

    # ---- state ----

    def refresh(self) -> None:
        config = self._settings.config
        info = self._browser.info
        opening = self._browser.opening

        self._token_notice.setVisible(isinstance(self._status, Running) and bool(config.token))
        restart = isinstance(self._status, Running) and self._status.url != f"http://{config.bind}"
        set_text(self._restart_notice, f"Restart the app to listen on {config.bind}." if restart else None)

        self._dot.set_color(_ON if info else _OFF)
        if info:
            self._title.setText("Chrome is open and ready for commands")
        else:
            self._title.setText("Connecting to Chrome…" if opening else "Browser closed")
        set_text(self._details, _facts(info) if info else None)
        self._note.setText(_note(info, config))
        profile = info.profile_dir if info else chrome.default_profile_dir()
        for label in (self._details, self._note):
            label.setToolTip(f"Profile: {profile}")

        self._options.setVisible(info is None)
        self._options.setEnabled(not opening and self._busy is None)
        self._toggle.setText(
            self._busy or ("Opening Chrome…" if opening else "Close browser" if info else "Open browser")
        )
        self._toggle.setEnabled(self._busy is None and not opening and isinstance(self._status, Running))
        style = _CLOSE_STYLE if info else _OPEN_STYLE
        if self._toggle.styleSheet() != style:
            self._toggle.setStyleSheet(style)

        snapshot = self._log.snapshot()
        if snapshot.version != self._shown_log_version:
            self._shown_log_version = snapshot.version
            self._activity.clear()
            for line in snapshot.lines:
                item = QListWidgetItem(line, self._activity)
                if "  ERROR " in line:
                    item.setForeground(QColor(ERROR_COLOR))
            self._activity.scrollToBottom()

    def _toggle_browser(self) -> None:
        close = self._browser.info is not None
        start_url = self._start_url.text().strip() or None
        request = OpenBrowserRequest(headless=self._headless.isChecked(), start_url=start_url)

        def operation() -> None:
            if close:
                self._browser.close()
            else:
                self._browser.open(request)

        def finish(error: str | None) -> None:
            self._busy = None
            set_text(self._error, error)
            self.refresh()

        self._busy = "Closing…" if close else "Opening Chrome…"
        set_text(self._error, None)
        self.refresh()
        in_background(self, operation, finish, finish)


def _facts(info: BrowserInfo) -> str:
    facts = []
    if info.headless:
        facts.append("headless")
    if info.reconnected:
        facts.append("reconnected")
    elif info.restore_session:
        facts.append("previous tabs restored")
    facts.append(f"debugging port {info.debug_port}")
    return " · ".join(facts)


def _note(info: BrowserInfo | None, config: Config) -> str:
    if info is None:
        on_exit = (
            "is closed together with this app (bot mode)"
            if config.browser_mode is BrowserMode.BOT
            else f"listens on port {config.chrome_port} and keeps running after this app is closed"
        )
        return (
            f"Opens with your saved profile (logins, cookies) and the tabs from last time. Chrome {on_exit}."
        )
    if info.mode is BrowserMode.BOT:
        return "Bot mode: Chrome is closed together with this app."
    if info.headless:
        return "A headless Chrome is closed together with this app."
    return "Chrome stays open if you close this app; it reconnects on the next start."
