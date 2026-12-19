"""Errors of the API and the mapping from Selenium's exceptions."""

import re

from selenium.common import exceptions as se


class ApiError(Exception):
    """Standard API error, sent as ``{"ok": false, "error": {"type", "message"}}``.

    ``type`` is a stable snake_case code, e.g. ``no_such_element``.
    """

    def __init__(self, status: int, type_: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.type = type_
        self.message = message


class InvalidConfigError(Exception):
    """A problem in the settings, with a message for the user."""


def bad_request(message: str) -> ApiError:
    return ApiError(400, "invalid_argument", message)


def browser_not_open() -> ApiError:
    return ApiError(
        409,
        "browser_not_open",
        'no browser is open: click "Open browser" in the window or call POST /browser',
    )


def timeout(message: str) -> ApiError:
    return ApiError(408, "timeout", message)


# subclasses come before their parents
_SELENIUM_ERRORS: list[tuple[type[Exception], int, str]] = [
    (se.InvalidSelectorException, 400, "invalid_selector"),
    (se.NoSuchElementException, 404, "no_such_element"),
    (se.NoAlertPresentException, 404, "no_such_alert"),
    (se.NoSuchCookieException, 404, "no_such_cookie"),
    (se.NoSuchFrameException, 404, "no_such_frame"),
    (se.NoSuchWindowException, 404, "no_such_window"),
    (se.NoSuchShadowRootException, 404, "not_found"),
    (se.StaleElementReferenceException, 404, "stale_element_reference"),
    (se.InvalidSessionIdException, 404, "invalid_session_id"),
    (se.ElementClickInterceptedException, 409, "element_click_intercepted"),
    (se.ElementNotInteractableException, 409, "element_not_interactable"),
    (se.InvalidElementStateException, 409, "invalid_element_state"),
    (se.MoveTargetOutOfBoundsException, 409, "move_target_out_of_bounds"),
    (se.InvalidArgumentException, 400, "invalid_argument"),
    (se.InvalidCookieDomainException, 400, "invalid_cookie_domain"),
    (se.JavascriptException, 422, "javascript_error"),
    (se.TimeoutException, 408, "timeout"),
    (se.SessionNotCreatedException, 500, "session_not_created"),
    (se.WebDriverException, 500, "webdriver_error"),
    (ValueError, 400, "invalid_argument"),
]


def to_api_error(error: BaseException) -> ApiError:
    """Maps any exception raised while serving a call."""
    if isinstance(error, ApiError):
        return error
    raw = error.msg if isinstance(error, se.WebDriverException) else str(error)
    message = _clean_message(raw or "") or type(error).__name__
    if isinstance(error, se.NoSuchDriverException) and error.__cause__ is not None:
        # why Selenium Manager failed, e.g. no network to download chromedriver
        message += f" | {_clean_message(str(error.__cause__))}"
    for exception, status, type_ in _SELENIUM_ERRORS:
        if isinstance(error, exception):
            if type_ == "timeout" and message.startswith("script timeout"):
                type_ = "script_timeout"
            return ApiError(status, type_, message)
    return ApiError(500, "internal_error", message)


def _clean_message(message: str) -> str:
    """Strips the chromedriver stack trace, Selenium's help links and redundant whitespace."""
    text = re.split(r"Stacktrace:|;?\s*For documentation on this error", message, maxsplit=1)[0]
    text = text.removeprefix("Message: ")
    return " | ".join(line for line in map(str.strip, text.splitlines()) if line)
