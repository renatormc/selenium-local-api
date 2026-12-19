"""Finding Chrome on this machine, its profile folders, and starting it as an independent process."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

_TEMPORARY_PREFIX = "selenium-local-api-"

# executable names searched in PATH, in order
_CANDIDATES = ("google-chrome-stable", "google-chrome", "chrome", "chromium", "chromium-browser")


def find() -> str | None:
    """The Chrome executable, in PATH or the usual install locations."""
    for name in _CANDIDATES:
        if found := shutil.which(name):
            return found
    locations: list[Path] = []
    if sys.platform == "win32":
        for variable in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
            if base := os.environ.get(variable):
                locations.append(Path(base, "Google", "Chrome", "Application", "chrome.exe"))
    elif sys.platform == "darwin":
        locations.append(Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"))
    return next((str(path) for path in locations if path.is_file()), None)


def default_profile_dir() -> Path:
    """The application's persistent Chrome profile."""
    home = Path.home()
    if sys.platform == "win32":
        data = Path(os.environ.get("APPDATA") or home / "AppData" / "Roaming")
    elif sys.platform == "darwin":
        data = home / "Library" / "Application Support"
    else:
        xdg = os.environ.get("XDG_DATA_HOME", "")
        data = Path(xdg) if xdg.startswith("/") else home / ".local" / "share"
    return data / "selenium-local-api" / "chrome-profile"


def create_temporary_profile() -> Path:
    return Path(tempfile.mkdtemp(prefix=_TEMPORARY_PREFIX))


def delete_temporary_profile(folder: Path) -> None:
    """Deletes a throw-away profile; does nothing for any other folder."""
    if folder.parent != Path(tempfile.gettempdir()) or not folder.name.startswith(_TEMPORARY_PREFIX):
        return
    # Chrome's child processes release their files a moment after it stops answering
    for _ in range(20):
        shutil.rmtree(folder, ignore_errors=True)
        if not folder.exists():
            return
        time.sleep(0.15)


def write_preferences(profile_dir: Path, restore_session: bool, extra: dict[str, Any]) -> None:
    """Writes preferences into ``<profile>/Default/Preferences`` before Chrome starts.

    In port mode chromedriver doesn't launch Chrome, so it can't pass ``prefs`` itself.
    """
    file = profile_dir / "Default" / "Preferences"
    prefs: dict[str, Any] = {}
    try:
        current = json.loads(file.read_text(encoding="utf-8"))
        if isinstance(current, dict):
            prefs = current
    except (OSError, ValueError):
        pass  # unreadable preferences: Chrome would reset them too
    changes: dict[str, Any] = {
        # keeps the "save password?" popup from getting in the way of automation
        "credentials_enable_service": False,
        "profile.password_manager_enabled": False,
        # no "Chrome didn't shut down correctly" bubble if it was closed abruptly
        "profile.exit_type": "Normal",
        "profile.exited_cleanly": True,
    }
    if restore_session:
        changes["session.restore_on_startup"] = 1  # "Continue where you left off"
    for name, value in {**changes, **extra}.items():
        _set(prefs, name, value)
    try:
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(json.dumps(prefs), encoding="utf-8")
    except OSError as e:
        print(f"could not write {file}: {e}", file=sys.stderr)


def _set(root: dict[str, Any], dotted_name: str, value: Any) -> None:
    *parents, last = dotted_name.split(".")
    node = root
    for part in parents:
        child = node.get(part)
        if not isinstance(child, dict):
            child = node[part] = {}
        node = child
    node[last] = value


def start_detached(binary: str, args: Sequence[str]) -> subprocess.Popen[bytes]:
    """Starts Chrome as a process that keeps running when this program exits."""
    flags = 0
    if sys.platform == "win32":
        flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    return subprocess.Popen(
        [binary, *args],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        # a new session: Ctrl+C in the terminal of this program doesn't reach Chrome
        start_new_session=True,
        creationflags=flags,
    )
