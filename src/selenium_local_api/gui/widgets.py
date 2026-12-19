"""Small helpers shared by the window and the dialogs."""

import threading
from collections.abc import Callable
from typing import Any, TypeVar

import shiboken6
from PySide6.QtCore import QObject, Qt, Signal, Slot
from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QHBoxLayout,
    QLabel,
    QLayout,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ..errors import to_api_error

T = TypeVar("T")

ERROR_COLOR = "#c03a3a"


def heading(text: str = "") -> QLabel:
    label = QLabel(text)
    # it may be the name of a password
    label.setTextFormat(Qt.TextFormat.PlainText)
    font = label.font()
    font.setBold(True)
    label.setFont(font)
    return label


def hint(text: str = "") -> QLabel:
    """Secondary text."""
    label = QLabel(text)
    label.setWordWrap(True)
    label.setStyleSheet("color: palette(placeholder-text)")
    return label


def error_label() -> QLabel:
    label = QLabel()
    # it may quote what came from outside
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    label.setStyleSheet(f"color: {ERROR_COLOR}")
    label.hide()
    return label


def mono(text: str) -> QLabel:
    label = QLabel(text)
    label.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
    label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return label


def set_text(label: QLabel, text: str | None) -> None:
    """A label without text takes no space."""
    label.setText(text or "")
    label.setVisible(bool(text))


def copy_button(text: str) -> QPushButton:
    button = QPushButton("Copy")
    button.setAutoDefault(False)
    button.clicked.connect(lambda: QApplication.clipboard().setText(text))
    return button


def row(*items: QWidget | None) -> QHBoxLayout:
    """Widgets side by side; None is a space that stretches."""
    layout = QHBoxLayout()
    for item in items:
        if item is None:
            layout.addStretch()
        else:
            layout.addWidget(item)
    return layout


def indented(*items: QWidget | QLayout) -> QVBoxLayout:
    layout = QVBoxLayout()
    layout.setContentsMargins(24, 0, 0, 4)
    for item in items:
        if isinstance(item, QLayout):
            layout.addLayout(item)
        else:
            layout.addWidget(item)
    return layout


class SecretField(QLineEdit):
    """A field that hides its text, with a check box that shows it."""

    def __init__(self, text: str = "") -> None:
        super().__init__(text)
        self.show_box = QCheckBox("Show")
        self.show_box.toggled.connect(self._reveal)
        self._reveal(False)

    def _reveal(self, visible: bool) -> None:
        self.setEchoMode(QLineEdit.EchoMode.Normal if visible else QLineEdit.EchoMode.Password)


class _Task(QObject):
    _finished = Signal(object, object)

    def __init__(
        self,
        owner: QWidget,
        operation: Callable[[], Any],
        done: Callable[[Any], None],
        failed: Callable[[str], None],
    ) -> None:
        super().__init__()
        self._owner = owner
        self._operation = operation
        self._done = done
        self._failed = failed
        self._finished.connect(self._deliver, Qt.ConnectionType.QueuedConnection)

    def run(self) -> None:
        try:
            result = self._operation()
        except Exception as e:
            self._finished.emit(None, to_api_error(e).message)
        else:
            self._finished.emit(result, None)

    @Slot(object, object)
    def _deliver(self, result: Any, error: str | None) -> None:
        _tasks.discard(self)
        if not shiboken6.isValid(self._owner):
            return  # closed in the meantime
        if error is None:
            self._done(result)
        else:
            self._failed(error)


# the ones running, so that they aren't garbage collected
_tasks: set[_Task] = set()


def in_background(
    owner: QWidget, operation: Callable[[], T], done: Callable[[T], None], failed: Callable[[str], None]
) -> None:
    """Runs something slow without freezing the window; the callbacks run in the window's thread."""
    task = _Task(owner, operation, done, failed)
    _tasks.add(task)
    threading.Thread(target=task.run, name="gui-task", daemon=True).start()
