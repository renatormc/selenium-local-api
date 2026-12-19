"""The macOS login keychain, through the system's ``security`` tool.

Names and secrets are stored in base64, so they need no quoting and come back the same.
"""

import base64
import re
import subprocess

from . import VaultError

_NOT_FOUND = 44


def _run(*arguments: str, text: str = "") -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            ["/usr/bin/security", *arguments],
            input=text,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            encoding="utf-8",
            errors="replace",
        )
    except OSError as e:
        raise VaultError(str(e)) from e


def _encode(text: str) -> str:
    return base64.b64encode(text.encode()).decode()


def _decode(text: str) -> str:
    return base64.b64decode(text.strip()).decode()


class MacVault:
    def __init__(self, service: str) -> None:
        self._service = service

    def names(self) -> list[str]:
        # lists the attributes only, without the secrets
        result = _run("dump-keychain")
        if result.returncode != 0:
            raise VaultError(result.stdout.strip())
        names = []
        for item in re.split(r"(?m)^keychain: ", result.stdout):
            account = re.search(r'"acct"<blob>="([^"]*)"', item)
            if f'"svce"<blob>="{self._service}"' in item and account:
                names.append(_decode(account[1]))
        return names

    def get(self, name: str) -> str | None:
        result = _run("find-generic-password", "-s", self._service, "-a", _encode(name), "-w")
        if result.returncode == _NOT_FOUND:
            return None
        if result.returncode != 0:
            raise VaultError(result.stdout.strip())
        return _decode(result.stdout)

    def put(self, name: str, secret: str) -> None:
        # through the standard input: other users can see the arguments of a process
        entry = f'-s "{self._service}" -a {_encode(name)} -w {_encode(secret)}'
        _run("-i", text=f"add-generic-password -U {entry}\n")
        # the interactive mode doesn't report failures in its exit code
        if self.get(name) != secret:
            raise VaultError("the keychain did not save the password")

    def delete(self, name: str) -> None:
        result = _run("delete-generic-password", "-s", self._service, "-a", _encode(name))
        if result.returncode not in (0, _NOT_FOUND):
            raise VaultError(result.stdout.strip())
