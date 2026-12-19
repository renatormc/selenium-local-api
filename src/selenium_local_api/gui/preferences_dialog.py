"""*File > Preferences*: edits the settings file."""

from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFrame,
    QLabel,
    QLineEdit,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

from ..activity_log import ActivityLog
from ..config import BrowserMode, Config, Settings
from ..errors import InvalidConfigError
from .widgets import SecretField, error_label, heading, hint, indented, row, set_text


class PreferencesDialog(QDialog):
    def __init__(self, parent: QWidget | None, settings: Settings, log: ActivityLog) -> None:
        super().__init__(parent)
        self._settings = settings
        self._log = log
        config = settings.config
        self.setWindowTitle("Preferences")
        self.setMinimumWidth(460)

        self._port = QRadioButton("Connect to Chrome through a port")
        self._bot = QRadioButton("Open Chrome as a bot")
        (self._port if config.browser_mode is BrowserMode.PORT else self._bot).setChecked(True)
        self._chrome_port = QLineEdit(str(config.chrome_port))
        self._chrome_port.setMaximumWidth(80)
        self._chrome_port.setEnabled(self._port.isChecked())
        self._port.toggled.connect(self._chrome_port.setEnabled)
        self._webdriver_url = QLineEdit(config.webdriver_url)
        self._webdriver_url.setPlaceholderText("automatic")
        self._bind = QLineEdit(config.bind)
        self._token = SecretField(config.token)
        self._token.setPlaceholderText("none: any local program can control the browser")
        self._allowed_origins = QLineEdit(", ".join(config.allowed_origins))
        self._allowed_origins.setPlaceholderText("localhost only")
        self._error = error_label()

        separator = QFrame()
        separator.setFrameShape(QFrame.Shape.HLine)
        separator.setFrameShadow(QFrame.Shadow.Sunken)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.addWidget(heading("Browser"))
        layout.addWidget(self._port)
        layout.addLayout(
            indented(
                hint("Chrome runs on its own and stays open when this app is closed."),
                row(QLabel("Port:"), self._chrome_port, None),
            )
        )
        layout.addWidget(self._bot)
        layout.addLayout(indented(hint("Chrome is closed when this app is closed.")))
        for widget in (
            hint("Applies the next time the browser is opened."),
            QLabel("External chromedriver URL"),
            self._webdriver_url,
            separator,
            heading("API"),
            QLabel("Listen address (restart the app to apply)"),
            self._bind,
            QLabel("Token"),
            self._token,
            self._token.show_box,
            QLabel("Allowed web origins (CORS)"),
            self._allowed_origins,
            hint("Separated by commas, e.g. https://app.example.com. * allows every website."),
            hint(f"Saved in {settings.path}"),
            self._error,
        ):
            layout.addWidget(widget)
        layout.addStretch()
        layout.addWidget(buttons)

    def _to_config(self) -> Config:
        port = self._chrome_port.text().strip()
        return Config(
            bind=self._bind.text(),
            token=self._token.text(),
            allowed_origins=tuple(self._allowed_origins.text().split(",")),
            webdriver_url=self._webdriver_url.text(),
            browser_mode=BrowserMode.PORT if self._port.isChecked() else BrowserMode.BOT,
            # 0 is refused with the right message
            chrome_port=int(port) if port.isascii() and port.isdigit() else 0,
        )

    def _save(self) -> None:
        try:
            self._settings.save(self._to_config())
        except InvalidConfigError as e:
            self._show_error(str(e))
        except OSError as e:
            self._show_error(f"could not write {self._settings.path}: {e}")
        else:
            self._log.add("preferences saved")
            self.accept()

    def _show_error(self, message: str) -> None:
        set_text(self._error, message)
        # a window doesn't grow by itself for texts that wrap
        layout = self.layout()
        if layout is not None:
            layout.activate()
            self.resize(self.width(), max(self.height(), layout.totalHeightForWidth(self.width())))
