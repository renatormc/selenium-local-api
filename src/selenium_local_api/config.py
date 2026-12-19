"""Settings, kept in a TOML file in the user's home folder (``~/.selenium-local-api.toml``)."""

import contextlib
import ipaddress
import json
import os
import re
import sys
import tomllib
from dataclasses import dataclass, fields
from enum import StrEnum
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from .errors import InvalidConfigError

_HEADER = """\
# Selenium Local API settings. Also editable in the app: File > Preferences (which rewrites this file).
#
# bind             listen address of the API (restart the app to apply)
# token            if not empty, calls need `Authorization: Bearer <token>` or `X-Api-Key: <token>`
# allowed_origins  CORS origins, or ["*"]. Empty: only localhost / 127.0.0.1
# webdriver_url    external chromedriver / Selenium Grid. Empty: chromedriver is managed automatically
# browser_mode     "port": Chrome runs on its own, listening on chrome_port; the app connects to it and
#                          leaves it open on exit
#                  "bot":  Chrome is started by chromedriver and closed together with the app
# chrome_port      Chrome remote-debugging port (only used when browser_mode = "port")

"""


class BrowserMode(StrEnum):
    """Who starts Chrome, and whether it outlives the app (see ``browser.py``)."""

    PORT = "port"
    BOT = "bot"


@dataclass(frozen=True)
class Config:
    bind: str = "127.0.0.1:4555"
    token: str = ""
    allowed_origins: tuple[str, ...] = ()
    webdriver_url: str = ""
    browser_mode: BrowserMode = BrowserMode.PORT
    # 9222 is avoided: other tools commonly use it
    chrome_port: int = 9230

    def __post_init__(self) -> None:
        for name in ("bind", "token", "webdriver_url"):
            object.__setattr__(self, name, getattr(self, name).strip())
        origins = tuple(o.strip() for o in self.allowed_origins if o.strip())
        object.__setattr__(self, "allowed_origins", origins)

    @staticmethod
    def default_path() -> Path:
        return Path.home() / ".selenium-local-api.toml"

    @staticmethod
    def load(path: Path) -> "Config":
        """Reads the settings. A missing file is created with the defaults."""
        if not path.exists():
            config = Config()
            try:
                config.save(path)
            except OSError as e:
                print(f"could not write {path}: {e}; using the default settings", file=sys.stderr)
            return config
        try:
            # some Windows editors add a byte order mark
            values = tomllib.loads(path.read_text(encoding="utf-8-sig"))
            config = _from_toml(values)
            config.validate()
            return config
        except OSError as e:
            raise InvalidConfigError(f"could not read {path}: {e}") from e
        except (InvalidConfigError, ValueError) as e:
            raise InvalidConfigError(f"invalid settings in {path}: {e}") from e

    def save(self, path: Path) -> None:
        """Validates and writes the settings (through a temporary file, so a failure can't truncate them)."""
        self.validate()
        lines = [f"{field.name} = {_toml_value(getattr(self, field.name))}\n" for field in fields(self)]
        target = path.absolute()
        tmp = target.with_name(target.name + ".tmp")
        tmp.unlink(missing_ok=True)
        # readable only by its owner: it may hold the API token
        descriptor = os.open(tmp, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with open(descriptor, "w", encoding="utf-8", newline="\n") as file:
            file.write(_HEADER + "".join(lines))
            file.flush()
            os.fsync(file.fileno())
        os.replace(tmp, target)

    def validate(self) -> None:
        _, api_port = self.address()
        if not 1 <= self.chrome_port <= 65535:
            raise InvalidConfigError("the Chrome port must be between 1 and 65535")
        if self.browser_mode == BrowserMode.PORT and self.chrome_port == api_port:
            raise InvalidConfigError("the Chrome port must be different from the API port")
        if self.webdriver_url and not re.match(r"https?://.", self.webdriver_url):
            raise InvalidConfigError("the chromedriver URL must start with http:// or https://")

    def address(self) -> tuple[str, int]:
        """``bind`` as an IP address (without brackets) and a port."""
        host, _, port = self.bind.rpartition(":")
        bracketed = re.fullmatch(r"\[(.+)]", host)
        with contextlib.suppress(ValueError):
            ip = ipaddress.ip_address(bracketed[1] if bracketed else host)
            if (
                bool(bracketed) == (ip.version == 6)
                and re.fullmatch("[0-9]{1,5}", port)
                and int(port) <= 65535
            ):
                return str(ip), int(port)
        raise InvalidConfigError("the API address must be an IP address and a port, like 127.0.0.1:4555")

    def origin_allowed(self, origin: str) -> bool:
        """Whether a page of this origin may call the API.

        With no configured origins, only pages served from localhost are allowed, so that external sites
        open in the user's browser cannot drive the bot.
        """
        if self.allowed_origins:
            return "*" in self.allowed_origins or origin in self.allowed_origins
        try:
            url = urlsplit(origin)
            return url.scheme in ("http", "https") and url.hostname in ("localhost", "127.0.0.1", "::1")
        except ValueError:
            return False


def _from_toml(values: dict[str, Any]) -> Config:
    # A misspelled key is an error instead of being ignored: a silently dropped `token` would leave
    # the API open.
    unknown = values.keys() - {field.name for field in fields(Config)}
    if unknown:
        raise InvalidConfigError(f"unknown setting `{min(unknown)}`")
    for name, value in values.items():
        if name == "chrome_port":
            if type(value) is not int:
                raise InvalidConfigError("`chrome_port` must be a number")
        elif name == "allowed_origins":
            if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
                raise InvalidConfigError("`allowed_origins` must be a list of texts")
        elif not isinstance(value, str):
            raise InvalidConfigError(f"`{name}` must be a text in quotes")
    converted = dict(values)
    if "allowed_origins" in converted:
        converted["allowed_origins"] = tuple(converted["allowed_origins"])
    if "browser_mode" in converted:
        if converted["browser_mode"] not in list(BrowserMode):
            raise InvalidConfigError('`browser_mode` must be "port" or "bot"')
        converted["browser_mode"] = BrowserMode(converted["browser_mode"])
    return Config(**converted)


def _toml_value(value: str | int | tuple[str, ...]) -> str:
    # JSON strings, numbers and lists of strings are written the same way in TOML, except for DEL
    return json.dumps(value, ensure_ascii=False).replace("\x7f", "\\u007f")


class Settings:
    """The settings in use.

    Read ``config`` when needed instead of keeping a copy, so changes made in the preferences apply
    without a restart (``bind`` is the exception: it is read at startup).
    """

    def __init__(self, path: Path, config: Config) -> None:
        self.path = path
        self.config = config

    def save(self, changed: Config) -> None:
        """Writes the settings to disk and starts using them. An open browser keeps its mode and port."""
        changed.save(self.path)
        self.config = changed
