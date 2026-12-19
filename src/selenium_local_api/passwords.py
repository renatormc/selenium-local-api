"""Users and passwords saved in the system's vault, and their use in requests.

``${var:name.user}`` and ``${var:name.password}`` are replaced in every text of a JSON body. Names ignore
upper/lower case (the Windows vault does).
"""

import json
import re
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from .errors import ApiError, bad_request
from .vault import Vault

_PLACEHOLDER = re.compile(r"\$\{var:([^}]*)}")
_VALID_NAME = re.compile(r"\w[\w. -]{0,63}")


@dataclass(frozen=True)
class Login:
    user: str
    # not in its repr, in case that ends up in a log
    password: str = field(repr=False)


def placeholder(name: str, field_name: str) -> str:
    return f"${{var:{name}.{field_name}}}"


class Passwords:
    def __init__(self, vault_factory: Callable[[], Vault]) -> None:
        self._vault_factory = vault_factory
        self._opened_vault: Vault | None = None
        self._lock = threading.Lock()
        # placeholder of each password already used, by password, to keep them out of logs and errors
        self._used: dict[str, str] = {}

    @property
    def _vault(self) -> Vault:
        """Opened on first use: there may be no vault, and that only matters to who uses passwords."""
        with self._lock:
            if self._opened_vault is None:
                self._opened_vault = self._vault_factory()
            return self._opened_vault

    def names(self) -> list[str]:
        return sorted(self._vault.names(), key=str.casefold)

    def _saved_name(self, name: str) -> str | None:
        return next((n for n in self._vault.names() if n.casefold() == name.casefold()), None)

    def find(self, name: str) -> Login | None:
        saved = self._saved_name(name)
        text = None if saved is None else self._vault.get(saved)
        if text is None:
            return None
        login = json.loads(text)
        return Login(login.get("user", ""), login.get("password", ""))

    def save(self, previous_name: str | None, new_name: str, user: str, password: str | None) -> None:
        """Creates a login, or changes the one called ``previous_name``, which may be renamed.

        ``password=None`` keeps the current one.
        """
        name = new_name.strip()
        if not _VALID_NAME.fullmatch(name):
            raise bad_request(
                "the name must have up to 64 letters, numbers, spaces or _ . -"
                " and start with a letter or number"
            )
        same_entry = previous_name is not None and previous_name.casefold() == name.casefold()
        if not same_entry and self._saved_name(name) is not None:
            raise bad_request(f"there is already a password named '{name}'")
        if password is None and previous_name is not None:
            login = self.find(previous_name)
            password = login.password if login else None
        if not password:
            raise bad_request("enter the password")
        secret = json.dumps({"user": user, "password": password}, ensure_ascii=False, separators=(",", ":"))
        if same_entry and previous_name is not None and previous_name != name:
            # only the case changed: some vaults would keep the old name or both
            self._vault.delete(previous_name)
        self._vault.put(name, secret)
        if previous_name is not None and not same_entry:
            self._vault.delete(previous_name)

    def delete(self, name: str) -> None:
        self._vault.delete(name)

    def resolve(self, value: Any) -> Any:
        """The JSON value with the placeholders in its texts replaced."""
        return self._resolve(value, {})

    def _resolve(self, value: Any, logins: dict[str, Login]) -> Any:
        if isinstance(value, dict):
            return {key: self._resolve(item, logins) for key, item in value.items()}
        if isinstance(value, list):
            return [self._resolve(item, logins) for item in value]
        if isinstance(value, str) and "${var:" in value:
            return _PLACEHOLDER.sub(lambda match: self._value(match[1], logins), value)
        return value

    def _value(self, reference: str, logins: dict[str, Login]) -> str:
        name, _, field_name = reference.rpartition(".")
        if not name or field_name not in ("user", "password"):
            raise bad_request(
                f"invalid placeholder ${{var:{reference}}}: use ${{var:name.user}} or ${{var:name.password}}"
            )
        login = logins.get(name) or self.find(name)
        if login is None:
            raise ApiError(
                400,
                "unknown_password",
                f"no saved password named '{name}' (see File > Passwords in the app)",
            )
        logins[name] = login
        if field_name == "user":
            return login.user
        if login.password:
            self._used[login.password] = placeholder(name, field_name)
        return login.password

    def redact(self, text: str) -> str:
        """Puts the placeholders back in place of the passwords used so far."""
        # the longest first: a password may contain another one
        for password, shown in sorted(self._used.copy().items(), key=lambda item: -len(item[0])):
            # chromedriver's messages quote what was sent as JSON
            escaped = (json.dumps(password, ensure_ascii=ascii_only)[1:-1] for ascii_only in (True, False))
            for written in (*escaped, password):
                text = text.replace(written, shown)
        return text
