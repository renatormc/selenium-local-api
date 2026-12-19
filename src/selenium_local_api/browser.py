"""The single browser.

Chrome is started in one of two ways (``Config.browser_mode``):

- ``port``: by this program, as an independent process with ``--remote-debugging-port``. chromedriver only
  attaches to it (``debuggerAddress``), so Chrome keeps running when this program exits; the next time it
  starts (or "Open browser" is clicked) it reconnects.
- ``bot``: by chromedriver, as Selenium does, on a random debugging port. It is closed with this program.

Both use the same persistent profile by default.
"""

import contextlib
import re
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any

from selenium.common.exceptions import (
    InvalidSessionIdException,
    NoSuchWindowException,
    WebDriverException,
)
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.driver_finder import DriverFinder
from selenium.webdriver.common.proxy import Proxy, ProxyType
from selenium.webdriver.remote.client_config import ClientConfig
from selenium.webdriver.remote.command import Command as WireCommand
from selenium.webdriver.remote.file_detector import UselessFileDetector
from selenium.webdriver.remote.webdriver import WebDriver
from urllib3.exceptions import MaxRetryError, NewConnectionError, ProtocolError

from . import chrome, devtools
from .activity_log import ActivityLog
from .config import BrowserMode, Config, Settings
from .errors import ApiError, bad_request, browser_not_open, timeout, to_api_error
from .session import Session

_CHROME_STARTUP_TIMEOUT = 20


@dataclass(frozen=True)
class OpenBrowserRequest:
    """Options for opening Chrome, all optional (documented in ``openapi-base.json``)."""

    headless: bool = False
    args: list[str] = field(default_factory=list)
    binary: str | None = None
    profile_dir: str | None = None
    temporary_profile: bool = False
    restore_session: bool = True
    prefs: dict[str, Any] = field(default_factory=dict)
    capabilities: dict[str, Any] = field(default_factory=dict)
    remote_url: str | None = None
    accept_insecure_certs: bool | None = None
    page_load_timeout_ms: int | None = None
    implicit_wait_ms: int | None = None
    script_timeout_ms: int | None = None
    start_url: str | None = None

    @staticmethod
    def from_json(values: dict[str, Any]) -> "OpenBrowserRequest":
        """Unknown fields are ignored; null and blank texts mean "not given"."""
        given: dict[str, Any] = {}
        for option in fields(OpenBrowserRequest):
            value = values.get(option.name)
            if isinstance(value, str):
                value = value.strip() or None
            if value is None:
                continue
            expected, check = _OPTION_TYPES[option.name]
            if not check(value):
                raise bad_request(f"invalid options: `{option.name}` must be {expected}")
            given[option.name] = value
        return OpenBrowserRequest(**given)


_OptionType = tuple[str, Callable[[Any], bool]]
_BOOLEAN: _OptionType = ("true or false", lambda v: isinstance(v, bool))
_TEXT: _OptionType = ("a string", lambda v: isinstance(v, str))
_OBJECT: _OptionType = ("an object", lambda v: isinstance(v, dict))
_MILLISECONDS: _OptionType = ("a non-negative integer", lambda v: type(v) is int and v >= 0)
_OPTION_TYPES: dict[str, _OptionType] = {
    "headless": _BOOLEAN,
    "args": ("a list of strings", lambda v: isinstance(v, list) and all(isinstance(a, str) for a in v)),
    "binary": _TEXT,
    "profile_dir": _TEXT,
    "temporary_profile": _BOOLEAN,
    "restore_session": _BOOLEAN,
    "prefs": _OBJECT,
    "capabilities": _OBJECT,
    "remote_url": _TEXT,
    "accept_insecure_certs": _BOOLEAN,
    "page_load_timeout_ms": _MILLISECONDS,
    "implicit_wait_ms": _MILLISECONDS,
    "script_timeout_ms": _MILLISECONDS,
    "start_url": _TEXT,
}


@dataclass(frozen=True)
class BrowserInfo:
    """Information about the open browser (fields documented in ``openapi-base.json``)."""

    session_id: str
    mode: BrowserMode
    headless: bool
    profile_dir: str | None
    debug_port: int
    reconnected: bool
    restore_session: bool
    remote_url: str | None
    opened_at: int
    capabilities: dict[str, Any]

    def to_json(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class _Connection:
    session: Session
    service: Service | None  # None when an external chromedriver is used
    info: BrowserInfo

    @property
    def has_local_port(self) -> bool:
        """The Chrome of an external chromedriver may be on another machine: its port means nothing here."""
        return self.info.debug_port > 0 and (self.info.mode is BrowserMode.PORT or self.service is not None)

    def release(self) -> None:
        _release(self.session.driver, self.service)


@dataclass(frozen=True)
class _Target:
    """How to connect to Chrome, once it is ready for it."""

    chrome_options: dict[str, Any]
    reconnected: bool
    restore_session: bool


class _RawOptions(Options):
    """Sends the capabilities exactly as given."""

    def __init__(self, capabilities: dict[str, Any]) -> None:
        super().__init__()
        self._raw = capabilities
        # these two let Selenium Manager pick the chromedriver that matches this Chrome
        chrome_options = capabilities.get("goog:chromeOptions", {})
        if binary := chrome_options.get("binary"):
            self.binary_location = binary
        if version := capabilities.get("browserVersion"):
            self.browser_version = version

    def to_capabilities(self) -> dict[str, Any]:
        return self._raw


class Browser:
    def __init__(self, settings: Settings, log: ActivityLog) -> None:
        self._settings = settings
        self._log = log
        # Held while a command (or batch) runs, since WebDriver runs one at a time, and while
        # opening/closing. Whatever must not wait for it reads `info` and `opening` instead.
        self._lock = threading.Lock()
        self._connection: _Connection | None = None
        self._opening = False
        self._shutting_down = False
        # profile of the Chrome started by this program (chromedriver doesn't report it when attaching)
        self._launched_profile: Path | None = None

    @property
    def info(self) -> BrowserInfo | None:
        """Browser info, or None if not connected. Never waits for a running command."""
        connection = self._connection
        return connection.info if connection else None

    @property
    def opening(self) -> bool:
        return self._opening

    @contextlib.contextmanager
    def use(self) -> Iterator[Session]:
        """Exclusive access to the browser."""
        with self._lock:
            if self._connection is None:
                raise browser_not_open()
            yield self._connection.session

    # ---- opening ----

    def open(self, request: OpenBrowserRequest | None = None) -> BrowserInfo:
        """Opens Chrome (or reconnects to the one already running). If connected already, returns its info."""
        with self._lock:
            if self._connection is not None:
                return self._connection.info
            if self._shutting_down:
                raise ApiError(503, "shutting_down", "the app is closing")
            self._opening = True
            try:
                self._connection = self._connect(request or OpenBrowserRequest())
            except Exception as e:
                error = to_api_error(e)
                self._log.add(f"ERROR could not open the browser: {error.message}")
                raise error from e
            finally:
                self._opening = False
            info = self._connection.info
            if info.reconnected:
                self._log.add("connected to the running Chrome")
            else:
                self._log.add("browser opened" + (" in bot mode" if info.mode is BrowserMode.BOT else ""))
            return info

    def _connect(self, request: OpenBrowserRequest) -> _Connection:
        config = self._settings.config
        mode = config.browser_mode
        remote_url = request.remote_url or config.webdriver_url or None
        if mode is BrowserMode.PORT:
            target = self._port_target(config.chrome_port, request)
        else:
            target = self._bot_target(request, local_driver=remote_url is None)
        options = _RawOptions(_capabilities(target.chrome_options, request))

        service: Service | None = None
        driver: WebDriver | None = None
        try:
            proxy: Proxy | None = None
            if remote_url is None:
                service = _start_chromedriver(options)
                # not through the proxy of the environment
                proxy = Proxy({"proxyType": ProxyType.DIRECT})
            url = service.service_url if service else str(remote_url)
            driver = WebDriver(
                url,
                options=options,
                # the default one would upload a file when the text typed happens to be the name of one
                file_detector=UselessFileDetector(),
                client_config=ClientConfig(url, proxy=proxy),
            )
            self._prepare(driver, request)
            info = self._describe(driver, config, request, target, remote_url)
            return _Connection(Session(driver), service, info)
        except Exception as e:
            _release(driver, service)
            message = to_api_error(e).message
            # like in _launch, Chrome exits right away when the profile is in use; chromedriver reports
            # it in one of these ways
            in_use = any(
                text in message
                for text in (
                    "user data directory is already in use",
                    "DevToolsActivePort file doesn't exist",
                    "Chrome instance exited",
                )
            )
            if mode is BrowserMode.BOT and remote_url is None and in_use:
                raise self._profile_in_use() from e
            raise

    def _prepare(self, driver: WebDriver, request: OpenBrowserRequest) -> None:
        timeouts = {
            "pageLoad": request.page_load_timeout_ms,
            "implicit": request.implicit_wait_ms,
            "script": request.script_timeout_ms,
        }
        given = {name: value for name, value in timeouts.items() if value is not None}
        if given:
            driver.execute(WireCommand.SET_TIMEOUTS, given)
        if request.start_url:
            try:
                driver.get(request.start_url)
            except WebDriverException as e:
                self._log.add(f"ERROR could not open {request.start_url}: {to_api_error(e).message}")

    def _describe(
        self,
        driver: WebDriver,
        config: Config,
        request: OpenBrowserRequest,
        target: _Target,
        remote_url: str | None,
    ) -> BrowserInfo:
        capabilities: dict[str, Any] = driver.capabilities
        mode = config.browser_mode
        port = config.chrome_port
        if mode is BrowserMode.BOT:
            # picked by Chrome; chromedriver reports it as "localhost:<port>"
            address = (capabilities.get("goog:chromeOptions") or {}).get("debuggerAddress") or ""
            match = re.search(r":(\d+)$", address)
            port = int(match[1]) if match else 0
        headless = request.headless
        if port > 0 and (mode is BrowserMode.PORT or remote_url is None):
            version = devtools.version(port)
            if version is not None:
                headless = "HeadlessChrome" in version.get("User-Agent", "")
        profile = (capabilities.get("chrome") or {}).get("userDataDir")
        if profile is None and self._launched_profile is not None:
            profile = str(self._launched_profile)
        return BrowserInfo(
            session_id=str(driver.session_id),
            mode=mode,
            headless=headless,
            profile_dir=profile,
            debug_port=port,
            reconnected=target.reconnected,
            restore_session=target.restore_session,
            remote_url=remote_url,
            opened_at=int(time.time()),
            capabilities=capabilities,
        )

    def _port_target(self, port: int, request: OpenBrowserRequest) -> _Target:
        """Chrome on the debugging port: the one already running, or a new independent process."""
        running = devtools.is_running(port)
        restore_session = False
        if running:
            self._log.add(f"Chrome is already running on port {port}; reconnecting")
        else:
            restore_session = self._launch(port, request)
        options: dict[str, Any] = {"debuggerAddress": f"127.0.0.1:{port}"}
        if request.binary:
            options["binary"] = request.binary
        return _Target(options, running, restore_session)

    def _bot_target(self, request: OpenBrowserRequest, *, local_driver: bool) -> _Target:
        """Options that make chromedriver start Chrome itself."""
        options: dict[str, Any] = {}
        # an external chromedriver may know better where Chrome is
        if local_driver or request.binary:
            options["binary"] = _binary(request)
        profile, restore_session = self._prepare_profile(request)
        headless = " (headless)" if request.headless else ""
        self._log.add(f"starting Chrome{headless} in bot mode with profile {profile}")
        options["args"] = _chrome_args(request, profile, restore_session)
        # chromedriver adds these two, which change how cookies and passwords are encrypted on Linux and
        # macOS: the logins saved in the profile by port mode would be unreadable
        options["excludeSwitches"] = ["password-store", "use-mock-keychain"]
        return _Target(options, False, restore_session)

    def _launch(self, port: int, request: OpenBrowserRequest) -> bool:
        """Starts Chrome independently of this process and waits for the debugging port.

        Returns whether the previous session is being restored.
        """
        binary = _binary(request)
        profile, restore_session = self._prepare_profile(request)
        # No automation flags (--enable-automation, --disable-blink-features=...): Chrome shows an
        # "unsupported command-line flag" bar for some of them. Launched like this, Chrome already
        # reports navigator.webdriver = false.
        args = [f"--remote-debugging-port={port}", "--no-first-run", "--no-default-browser-check"]
        args += _chrome_args(request, profile, restore_session)
        headless = " (headless)" if request.headless else ""
        self._log.add(f"starting Chrome{headless} on port {port} with profile {profile}")
        try:
            process = chrome.start_detached(binary, args)
        except OSError as e:
            raise bad_request(f"could not start Chrome ({binary}): {e}") from e
        # so that it doesn't stay as a zombie after it is closed (Linux and macOS)
        threading.Thread(target=process.wait, name="chrome-exit", daemon=True).start()
        deadline = time.monotonic() + _CHROME_STARTUP_TIMEOUT
        while not devtools.is_running(port):
            # Chrome exits right away when another Chrome already uses the profile: it hands the request
            # over to that instance, which has no debugging port
            if process.poll() is not None and not devtools.is_running(port):
                raise self._profile_in_use()
            if time.monotonic() > deadline:
                raise timeout(f"Chrome did not open the debugging port {port} in time")
            time.sleep(0.1)
        return restore_session

    def _prepare_profile(self, request: OpenBrowserRequest) -> tuple[Path, bool]:
        """Creates the profile folder for a new Chrome and writes its preferences.

        Returns it, and whether the previous session is being restored.
        """
        restore_session = request.restore_session and not request.temporary_profile
        try:
            if request.temporary_profile:
                profile = chrome.create_temporary_profile()
            elif request.profile_dir:
                profile = Path(request.profile_dir).absolute()
            else:
                profile = chrome.default_profile_dir()
            self._launched_profile = profile
            profile.mkdir(parents=True, exist_ok=True)
        except (OSError, ValueError) as e:
            raise bad_request(f"could not create the profile folder: {e}") from e
        chrome.write_preferences(profile, restore_session, request.prefs)
        return profile, restore_session

    def _profile_in_use(self) -> ApiError:
        return ApiError(
            409,
            "profile_in_use",
            f"Chrome closed right after starting. The profile {self._launched_profile} is probably"
            " already in use by another Chrome window that this app is not connected to; close that window"
            " and try again.",
        )

    # ---- closing ----

    def close(self) -> bool:
        """Closes Chrome itself. In port mode, also works when Chrome is running but not connected.

        Returns false if there was nothing to close.
        """
        with self._lock:
            return self._close_current()

    def _close_current(self) -> bool:
        connection, self._connection = self._connection, None
        config = self._settings.config
        closed = connection is not None
        if connection is not None:
            # gracefully, so the open tabs are saved; just ending the session would leave Chrome open in
            # port mode
            if connection.has_local_port:
                devtools.close_browser(connection.info.debug_port)
            connection.release()
        elif config.browser_mode is BrowserMode.PORT:
            # (in bot mode, a Chrome on the port isn't ours to close)
            closed = devtools.close_browser(config.chrome_port)
        if closed:
            self._log.add("browser closed")
        if self._launched_profile is not None:
            chrome.delete_temporary_profile(self._launched_profile)
            self._launched_profile = None
        return closed

    def shutdown(self) -> None:
        """Called when this program exits.

        In port mode Chrome is left running, unless it is headless (nobody could see or close it). In bot
        mode it is closed.
        """
        self._shutting_down = True
        # a long command must not hold up the exit, but a Chrome being opened has to be waited for
        locked = self._lock.acquire(timeout=40 if self._opening else 3)
        try:
            connection = self._connection
            if connection is None:
                return
            if connection.info.headless or connection.info.mode is BrowserMode.BOT:
                self._close_current()
            else:
                self._connection = None
                # with debuggerAddress, ending the session stops chromedriver but leaves Chrome open
                connection.release()
                self._log.add("disconnected; Chrome stays open")
        finally:
            if locked:
                self._lock.release()

    def prune_dead(self) -> None:
        """Detects when the user closes the Chrome window by hand. Never waits for a running command."""
        if not self._lock.acquire(blocking=False):
            return
        try:
            connection = self._connection
            if connection is not None and _is_dead(connection):
                self._connection = None
                connection.release()
                self._log.add("the browser was closed by the user")
        finally:
            self._lock.release()


def _binary(request: OpenBrowserRequest) -> str:
    binary = request.binary or chrome.find()
    if binary is None:
        raise bad_request("Google Chrome was not found; pass its path in `binary`")
    return binary


def _chrome_args(request: OpenBrowserRequest, profile: Path, restore_session: bool) -> list[str]:
    """Chrome command-line arguments common to both modes."""
    args = [f"--user-data-dir={profile}"]
    if restore_session:
        args.append("--restore-last-session")
    if request.headless and not any("headless" in arg for arg in request.args):
        args.append("--headless=new")
    return args + request.args


def _capabilities(chrome_options: dict[str, Any], request: OpenBrowserRequest) -> dict[str, Any]:
    capabilities: dict[str, Any] = {"browserName": "chrome", "goog:chromeOptions": chrome_options}
    if request.accept_insecure_certs is not None:
        # applied by chromedriver; the --ignore-certificate-errors flag would trigger Chrome's
        # "unsupported command-line flag" warning
        capabilities["acceptInsecureCerts"] = request.accept_insecure_certs
    merge(capabilities, request.capabilities)
    return capabilities


def merge(base: dict[str, Any], extra: dict[str, Any]) -> None:
    """Deep merge: objects are combined, lists are concatenated, everything else is replaced."""
    for key, value in extra.items():
        current = base.get(key)
        if isinstance(current, dict) and isinstance(value, dict):
            merge(current, value)
        elif isinstance(current, list) and isinstance(value, list):
            current.extend(value)
        else:
            base[key] = value


def _start_chromedriver(options: Options) -> Service:
    """Starts the chromedriver that matches the Chrome version (downloaded by Selenium Manager)."""
    # its own console (hidden) or session: Ctrl+C must reach this program only, which closes Chrome first
    popen: dict[str, Any] = {"start_new_session": True}
    if sys.platform == "win32":
        popen["creation_flags"] = subprocess.CREATE_NO_WINDOW
    service = Service(popen_kw=popen)
    service.path = DriverFinder(service, options).get_driver_path()
    try:
        service.start()
    except Exception:
        _release(None, service)
        raise
    return service


def _release(driver: WebDriver | None, service: Service | None) -> None:
    """Ends the session and chromedriver; either may be gone already."""
    if driver is not None:
        with contextlib.suppress(Exception):
            driver.quit()
    if service is not None:
        with contextlib.suppress(Exception):
            service.stop()


def _is_dead(connection: _Connection) -> bool:
    if connection.has_local_port and not devtools.is_running(connection.info.debug_port):
        return True
    try:
        return not connection.session.driver.window_handles
    except (InvalidSessionIdException, NoSuchWindowException):
        return True
    except (MaxRetryError, NewConnectionError, ProtocolError, ConnectionError):
        return True  # chromedriver is gone
    except Exception:
        return False
