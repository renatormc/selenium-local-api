"""*File > Passwords*: users and passwords kept in the system's vault, to use in requests."""

from collections.abc import Callable
from typing import TypeVar

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ..activity_log import ActivityLog
from ..passwords import Login, Passwords, placeholder
from .widgets import SecretField, copy_button, error_label, heading, hint, in_background, mono, row, set_text

T = TypeVar("T")


class PasswordsDialog(QDialog):
    def __init__(self, parent: QWidget | None, passwords: Passwords, log: ActivityLog) -> None:
        super().__init__(parent)
        self._passwords = passwords
        self._log = log
        # name of the saved login in the form; None while adding a new one
        self._editing: str | None = None
        self.setWindowTitle("Passwords")
        self.resize(640, 500)

        self._list = QListWidget()
        self._list.setMaximumWidth(210)
        self._list.currentTextChanged.connect(self._selection_changed)
        new = QPushButton("New")
        new.setAutoDefault(False)
        new.clicked.connect(self._start_new)

        self._heading = heading()
        self._name = QLineEdit()
        self._name.setPlaceholderText("e.g. mysite")
        self._user = QLineEdit()
        self._password = SecretField()
        save = QPushButton("Save")
        save.setDefault(True)
        save.clicked.connect(self._save)
        self._delete_button = QPushButton("Delete")
        self._delete_button.setAutoDefault(False)
        self._delete_button.clicked.connect(self._delete)
        self._error = error_label()
        self._message = QLabel()
        self._usage = QVBoxLayout()
        close = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        close.button(QDialogButtonBox.StandardButton.Close).setAutoDefault(False)
        close.rejected.connect(self.reject)

        left = QVBoxLayout()
        left.addWidget(self._list)
        left.addWidget(new, alignment=Qt.AlignmentFlag.AlignLeft)
        form = QVBoxLayout()
        for widget in (
            self._heading,
            QLabel("Name"),
            self._name,
            QLabel("User"),
            self._user,
            QLabel("Password"),
            self._password,
            self._password.show_box,
        ):
            form.addWidget(widget)
        form.addLayout(row(save, self._delete_button, None))
        form.addWidget(self._error)
        form.addWidget(self._message)
        form.addLayout(self._usage)
        form.addWidget(hint("Stored in the password vault of your operating system."))
        form.addStretch()

        self._content = QWidget()
        columns = QHBoxLayout(self._content)
        columns.setContentsMargins(0, 0, 0, 0)
        columns.setSpacing(14)
        columns.addLayout(left)
        columns.addLayout(form, stretch=1)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.addWidget(self._content)
        layout.addWidget(close)

        self._start_new()
        self._in_background(passwords.names, lambda names: self._show_names(names, None))

    # ---- form ----

    def _start_new(self) -> None:
        self._select(None)
        self._show_login(None, "")
        self._name.setFocus()

    def _selection_changed(self, selected: str) -> None:
        if selected:
            self._in_background(
                lambda: self._passwords.find(selected), lambda login: self._edit(selected, login)
            )

    def _edit(self, selected: str, login: Login | None) -> None:
        if login is None:
            self._show_error(f"'{selected}' is no longer in the vault")
        else:
            self._show_login(selected, login.user)

    def _show_login(self, saved_name: str | None, saved_user: str) -> None:
        """Fills the form. The saved password isn't shown: an empty field keeps it."""
        self._editing = saved_name
        self._heading.setText(saved_name or "New password")
        self._name.setText(saved_name or "")
        self._user.setText(saved_user)
        self._password.clear()
        self._password.setPlaceholderText("unchanged" if saved_name else "")
        self._password.show_box.setChecked(False)
        self._delete_button.setEnabled(saved_name is not None)
        set_text(self._error, None)
        set_text(self._message, None)
        self._show_usage(saved_name)

    def _show_usage(self, name: str | None) -> None:
        """How to use the login in the requests."""
        while item := self._usage.takeAt(0):
            if widget := item.widget():
                widget.hide()
                widget.deleteLater()
        if name is None:
            return
        self._usage.addWidget(QLabel("Use in the requests:"))
        for field in ("user", "password"):
            text = placeholder(name, field)
            line = QWidget()
            layout = row(mono(text), copy_button(text), None)
            layout.setContentsMargins(0, 0, 0, 0)
            line.setLayout(layout)
            self._usage.addWidget(line)

    def _show_error(self, message: str) -> None:
        set_text(self._message, None)
        set_text(self._error, message)

    # ---- list ----

    def _show_names(self, names: list[str], selected: str | None) -> None:
        with QSignalBlocker(self._list):
            self._list.clear()
            self._list.addItems(names)
        self._select(selected)

    def _select(self, name: str | None) -> None:
        """Changes the selection without loading the login."""
        names = [self._list.item(i).text() for i in range(self._list.count())]
        with QSignalBlocker(self._list):
            # -1: nothing selected
            self._list.setCurrentRow(names.index(name) if name in names else -1)

    # ---- changes ----

    def _save(self) -> None:
        previous, name, user = self._editing, self._name.text().strip(), self._user.text()
        password = self._password.text() or None

        def operation() -> list[str]:
            self._passwords.save(previous, name, user, password)
            self._log.add(f"password '{name}' saved")
            return self._passwords.names()

        def done(names: list[str]) -> None:
            self._show_names(names, name)
            self._show_login(name, user)
            set_text(self._message, "Saved")

        self._in_background(operation, done)

    def _delete(self) -> None:
        name = self._editing
        if name is None:
            return
        answer = QMessageBox.question(self, "Passwords", f"Delete the password '{name}'?")
        if answer != QMessageBox.StandardButton.Yes:
            return

        def operation() -> list[str]:
            self._passwords.delete(name)
            self._log.add(f"password '{name}' deleted")
            return self._passwords.names()

        def done(names: list[str]) -> None:
            self._show_names(names, None)
            self._start_new()

        self._in_background(operation, done)

    def _in_background(self, operation: Callable[[], T], done: Callable[[T], None]) -> None:
        """Runs a vault operation, which may wait for the user to unlock the vault."""
        self._content.setEnabled(False)

        def finish(result: T) -> None:
            self._content.setEnabled(True)
            done(result)

        def fail(message: str) -> None:
            self._content.setEnabled(True)
            self._show_error(message)

        in_background(self, operation, finish, fail)
