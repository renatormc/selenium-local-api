"""The operating system's password vault.

Every entry belongs to a service (this app) and has a name and a secret text. Any failure is a ``VaultError``.
"""

import os
import sys
from typing import Protocol

from ..errors import ApiError

# Entries saved by the app. The variable lets tests keep away from the user's real ones.
SERVICE = os.environ.get("SELENIUM_LOCAL_API_VAULT") or "Selenium Local API"


class VaultError(ApiError):
    def __init__(self, message: str) -> None:
        super().__init__(500, "vault_error", f"password vault: {message}")


class Vault(Protocol):
    def names(self) -> list[str]: ...

    def get(self, name: str) -> str | None: ...

    def put(self, name: str, secret: str) -> None:
        """Creates or replaces an entry."""

    def delete(self, name: str) -> None:
        """Does nothing if there is no such entry."""


def system_vault() -> Vault:
    if sys.platform == "win32":
        from .windows import WindowsVault

        return WindowsVault(SERVICE)
    elif sys.platform == "darwin":
        from .mac import MacVault

        return MacVault(SERVICE)
    else:
        from .linux import LinuxVault

        return LinuxVault(SERVICE)
