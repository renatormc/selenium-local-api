"""The desktop's keyring (GNOME Keyring, KWallet...) through the Secret Service."""

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import secretstorage
from jeepney.wrappers import DBusErrorResponse
from secretstorage.exceptions import SecretStorageException

from . import VaultError

_SCHEMA = {"xdg:schema": "io.github.renatormc.SeleniumLocalApi"}


class LinuxVault:
    def __init__(self, service: str) -> None:
        self._service = service

    @contextmanager
    def _collection(self) -> Iterator[Any]:
        """The default keyring, unlocked (the desktop asks the user for its password if needed)."""
        try:
            connection = secretstorage.dbus_init()
            try:
                collection = secretstorage.get_default_collection(connection)
                if collection.is_locked() and collection.unlock():
                    raise VaultError("the keyring is locked")
                yield collection
            finally:
                connection.close()
        except (SecretStorageException, DBusErrorResponse, OSError) as e:
            raise VaultError(str(e) or type(e).__name__) from e

    def _attributes(self, name: str) -> dict[str, str]:
        return {**_SCHEMA, "service": self._service, "name": name}

    def names(self) -> list[str]:
        with self._collection() as collection:
            items = collection.search_items({**_SCHEMA, "service": self._service})
            return [item.get_attributes()["name"] for item in items]

    def get(self, name: str) -> str | None:
        with self._collection() as collection:
            for item in collection.search_items(self._attributes(name)):
                secret: bytes = item.get_secret()
                return secret.decode()
        return None

    def put(self, name: str, secret: str) -> None:
        with self._collection() as collection:
            label = f"{self._service}: {name}"
            collection.create_item(label, self._attributes(name), secret.encode(), replace=True)

    def delete(self, name: str) -> None:
        with self._collection() as collection:
            for item in list(collection.search_items(self._attributes(name))):
                item.delete()
