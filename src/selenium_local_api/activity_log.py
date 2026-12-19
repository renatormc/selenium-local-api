"""The activity shown in the window, also printed to the console."""

import threading
from collections import deque
from collections.abc import Callable
from datetime import datetime
from typing import NamedTuple


class Snapshot(NamedTuple):
    """The lines, and a number that changes whenever they do."""

    version: int
    lines: list[str]


class ActivityLog:
    def __init__(self, redactor: Callable[[str], str] = str) -> None:
        """``redactor`` takes the passwords out of every message."""
        self._redactor = redactor
        self._lines: deque[str] = deque(maxlen=300)
        self._version = 0
        self._lock = threading.Lock()

    def add(self, message: str) -> None:
        line = f"{datetime.now():%H:%M:%S}  {self._redactor(message)}"
        print(line, flush=True)
        with self._lock:
            self._lines.append(line)
            self._version += 1

    def clear(self) -> None:
        with self._lock:
            self._lines.clear()
            self._version += 1

    def snapshot(self) -> Snapshot:
        with self._lock:
            return Snapshot(self._version, list(self._lines))
