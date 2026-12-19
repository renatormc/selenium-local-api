"""Entry point: arguments, startup, background tasks, then the window (``--no-gui`` skips it)."""

import argparse
import contextlib
import json
import os
import signal
import sys
import threading
from io import TextIOWrapper
from pathlib import Path
from typing import NoReturn

from . import devtools, openapi
from .activity_log import ActivityLog
from .api_server import Api, ApiServer
from .app_info import NAME, TITLE, VERSION
from .browser import Browser
from .config import BrowserMode, Config, Settings
from .errors import ApiError, InvalidConfigError
from .passwords import Passwords
from .status import Failed, Running, ServerStatus
from .vault import system_vault

# environment variables of the first versions, now replaced by the settings file
_OLD_VARIABLES = ("BOT_BIND", "BOT_TOKEN", "BOT_ALLOWED_ORIGINS", "BOT_WEBDRIVER_URL", "BOT_CHROME_PORT")


def main() -> None:
    for stream in (sys.stdout, sys.stderr):
        # (None when there is no console) a terminal that can't show a character must not stop the app
        if isinstance(stream, TextIOWrapper):
            stream.reconfigure(errors="replace")
    arguments = _parse_arguments()
    if arguments.print_openapi:
        # always UTF-8, as JSON requires: print would use the console's encoding
        text = json.dumps(openapi.document(), indent=2, ensure_ascii=False) + "\n"
        sys.stdout.buffer.write(text.encode())
        return

    window = not arguments.no_gui
    if window:
        try:
            from .gui import run_window
        except ImportError as e:
            # on Linux, Qt needs some system libraries that a server may not have
            _fail(
                f"could not load the window: {e}\n"
                "Install the missing library, or use --no-gui to run only the API."
            )
    path: Path = arguments.config
    config_error = None
    try:
        config = Config.load(path)
    except InvalidConfigError as e:
        if not window:
            _fail(str(e))
        # the window shows the problem; the API is not started, since its token would be unknown
        config = Config()
        config_error = str(e)

    passwords = Passwords(system_vault)
    log = ActivityLog(passwords.redact)
    settings = Settings(path, config)
    browser = Browser(settings, log)
    log.add(f"settings: {path}")
    for variable in _OLD_VARIABLES:
        if variable in os.environ:
            log.add(f"WARNING: the {variable} environment variable is ignored; use the preferences instead")

    stop = threading.Event()
    _handle_signals(stop)
    status: ServerStatus
    if config_error is not None:
        status = Failed(config_error, broken_settings=True)
    else:
        status = _start_server(settings, browser, passwords, log)
    if isinstance(status, Failed):
        log.add(f"ERROR {status.message}")
        if not window:
            _fail(status.message)
    else:
        _start_browser_watcher(config, browser, log)

    try:
        if window:
            run_window(settings, browser, passwords, log, status, stop)
        else:
            # with a timeout, or Ctrl+C would not be noticed on Windows
            while not stop.wait(0.5):
                pass
    finally:
        browser.shutdown()


def _parse_arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog=NAME, description=f"{TITLE}: controls Google Chrome through an HTTP API on this computer."
    )
    parser.add_argument("--no-gui", action="store_true", help="run only the API, without a window")
    parser.add_argument(
        "--config",
        type=Path,
        metavar="PATH",
        default=Config.default_path(),
        help="another settings file (default: %(default)s)",
    )
    parser.add_argument("--print-openapi", action="store_true", help="print the OpenAPI document and exit")
    parser.add_argument("-V", "--version", action="version", version=f"{NAME} {VERSION}")
    return parser.parse_args()


def _handle_signals(stop: threading.Event) -> None:
    """Ctrl+C, SIGTERM and closing the terminal end the app normally, so the browser is released."""
    for name in ("SIGINT", "SIGTERM", "SIGHUP", "SIGBREAK"):
        number = getattr(signal, name, None)  # not all of them exist in every system
        if number is not None:
            signal.signal(number, lambda *_: stop.set())


def _start_server(
    settings: Settings, browser: Browser, passwords: Passwords, log: ActivityLog
) -> ServerStatus:
    bind = settings.config.bind
    try:
        ApiServer(settings.config.address(), Api(settings, browser, passwords, log)).start()
    except OSError as e:
        return Failed(f"could not listen on {bind}: {e.strerror or e}")
    log.add(f"API listening on http://{bind}")
    if not settings.config.token:
        print("no token is set: any local process can control the browser", flush=True)
    return Running(f"http://{bind}")


def _start_browser_watcher(config: Config, browser: Browser, log: ActivityLog) -> None:
    def watch() -> None:
        # reconnects to the Chrome left open by a previous run
        if config.browser_mode is BrowserMode.PORT and devtools.is_running(config.chrome_port):
            log.add(f"found Chrome running on port {config.chrome_port}")
            with contextlib.suppress(ApiError):  # already in the log
                browser.open()
        pause = threading.Event()
        while not pause.wait(1.5):
            try:
                browser.prune_dead()
            except Exception as e:
                print(f"browser watcher: {e}", file=sys.stderr)

    threading.Thread(target=watch, name="browser-watcher", daemon=True).start()


def _fail(message: str) -> NoReturn:
    print(f"error: {message}", file=sys.stderr)
    sys.exit(1)
