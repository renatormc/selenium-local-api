"""What the window shows about the HTTP API."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Running:
    url: str


@dataclass(frozen=True)
class Failed:
    message: str
    # the settings file couldn't be read, so saving would overwrite what is there
    broken_settings: bool = False


ServerStatus = Running | Failed
