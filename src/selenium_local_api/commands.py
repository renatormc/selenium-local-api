"""Every command: name, tag, summary, parameters, return type and behavior, in one registry."""

import json
import time
from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum, auto
from typing import Any

from selenium.common.exceptions import NoSuchElementException, StaleElementReferenceException
from selenium.webdriver.common.by import By
from selenium.webdriver.remote.command import Command as WireCommand
from selenium.webdriver.remote.webelement import WebElement

from . import actions
from .errors import ApiError, bad_request, timeout
from .params import Param, ParamType, WaitCondition, check, locator, optional, required
from .session import Args, Session

STRING = ParamType.STRING
INTEGER = ParamType.INTEGER
UNSIGNED = ParamType.UNSIGNED


class Returns(Enum):
    """Type of the ``value`` field of the response."""

    NULL = auto()
    STRING = auto()
    OPTIONAL_STRING = auto()
    BOOLEAN = auto()
    ELEMENT = auto()
    ELEMENTS = auto()
    STRINGS = auto()
    RECT = auto()
    COOKIE = auto()
    COOKIES = auto()
    TIMEOUTS = auto()
    ANY = auto()


Handler = Callable[[Args], Any]


@dataclass(frozen=True)
class Command:
    name: str
    tag: str
    get: bool
    summary: str
    returns: Returns
    params: tuple[Param, ...]
    handler: Handler

    @property
    def is_element_command(self) -> bool:
        return any(param.name == "element" and param.required for param in self.params)


ALL: dict[str, Command] = {}


def find(name: str) -> Command:
    command = ALL.get(name)
    if command is None:
        raise bad_request(f"unknown command: '{name}'")
    return command


def run(session: Session, name: str, values: dict[str, Any]) -> Any:
    """Runs a command. The values are the parameters (other fields are ignored)."""
    command = find(name)
    result = command.handler(Args(session, check(name, command.params, values)))
    return None if command.returns is Returns.NULL else session.to_api(result)


# ---- registration ----


def _get(name: str, tag: str, summary: str, returns: Returns, handler: Handler, *params: Param) -> None:
    """A command that takes no body parameters."""
    ALL[name] = Command(name, tag, True, summary, returns, params, handler)


def _post(name: str, tag: str, summary: str, returns: Returns, handler: Handler, *params: Param) -> None:
    ALL[name] = Command(name, tag, False, summary, returns, params, handler)


def _act(name: str, tag: str, summary: str, handler: Handler, *params: Param) -> None:
    """A command that returns nothing."""
    _post(name, tag, summary, Returns.NULL, handler, *params)


# ---- behavior of the longer commands ----


def _by(args: Args) -> tuple[str, str]:
    strategy = locator(args.string("by"))
    assert strategy is not None  # checked by the parameter type
    return strategy, args.string("value")


def _is_met(condition: WaitCondition, element: WebElement) -> bool:
    match condition:
        case WaitCondition.PRESENT:
            return True
        case WaitCondition.VISIBLE:
            return element.is_displayed()
        case WaitCondition.CLICKABLE:
            return element.is_displayed() and element.is_enabled()
        case WaitCondition.INVISIBLE:
            return not element.is_displayed()
        case WaitCondition.NOT_PRESENT:
            return False


def _wait(args: Args) -> WebElement | bool:
    condition = WaitCondition(args.string("condition"))
    timeout_ms = args.integer("timeout_ms")
    deadline = time.monotonic() + timeout_ms / 1000
    while True:
        try:
            element = args.session.context(args.get("parent")).find_element(*_by(args))
            if _is_met(condition, element):
                return True if condition is WaitCondition.INVISIBLE else element
        except NoSuchElementException:
            if condition in (WaitCondition.INVISIBLE, WaitCondition.NOT_PRESENT):
                return True
        except StaleElementReferenceException:
            pass  # replaced during the check: try again
        if time.monotonic() >= deadline:
            raise timeout(
                f"condition {condition} not met for {args['by']}='{args['value']}' within {timeout_ms}ms"
            )
        time.sleep(max(10, args.integer("poll_ms")) / 1000)


def _property(args: Args) -> str | None:
    value: Any = args.element().get_property(args.string("name"))
    if value is None or isinstance(value, str):
        return value
    if isinstance(value, WebElement):
        return value.id
    return json.dumps(value, ensure_ascii=False, default=str)


def _select(args: Args) -> None:
    if not any(name in args for name in ("index", "value", "text")):
        raise bad_request("provide value, text or index")
    for i, option in enumerate(args.element().find_elements(By.TAG_NAME, "option")):
        if "index" in args:
            chosen = i == args["index"]
        elif "value" in args:
            chosen = option.get_property("value") == args["value"]
        else:
            chosen = option.text.strip() == args.string("text").strip()
        if chosen:
            if not option.is_selected():
                option.click()
            return
    raise ApiError(404, "no_such_element", "option not found in the <select>")


def _script_args(args: Args) -> list[Any]:
    return [args.session.to_webdriver(value) for value in args["args"]]


def _new_window(args: Args) -> str:
    if args["kind"] not in ("tab", "window"):
        raise bad_request(f"invalid kind: {args['kind']}")
    args.driver.switch_to.new_window(args["kind"])
    return args.driver.current_window_handle


def _set_window_rect(args: Args) -> None:
    changes = {name: args[name] for name in ("x", "y", "width", "height") if name in args}
    if changes:
        # WebDriver takes x/y and width/height only in pairs
        args.driver.set_window_rect(**{**args.driver.get_window_rect(), **changes})


def _switch_to_frame(args: Args) -> None:
    if "element" in args:
        args.driver.switch_to.frame(args.element())
    elif "index" in args:
        args.driver.switch_to.frame(args.integer("index"))
    else:
        args.driver.switch_to.default_content()


def _get_cookie(args: Args) -> dict[str, Any]:
    cookie: dict[str, Any] | None = args.driver.get_cookie(args.string("name"))
    if cookie is None:
        raise ApiError(404, "no_such_cookie", f"no cookie named '{args['name']}'")
    return cookie


def _add_cookie(args: Args) -> None:
    cookie = {key: value for key, value in args["cookie"].items() if value is not None}
    # not driver.add_cookie: it checks sameSite with an assert; chromedriver answers with a proper error
    args.driver.execute(WireCommand.ADD_COOKIE, {"cookie": cookie})


def _print_page(args: Args) -> str:
    params = {key: value for key, value in args.get("params", {}).items() if value is not None}
    if isinstance(params.get("orientation"), str):
        params["orientation"] = params["orientation"].lower()
    return str(args.driver.execute(WireCommand.PRINT_PAGE, params)["value"])


def _set_timeouts(args: Args) -> None:
    names = {"implicit": "implicit_ms", "pageLoad": "page_load_ms", "script": "script_ms"}
    timeouts = {wire: args[name] for wire, name in names.items() if name in args}
    if timeouts:
        args.driver.execute(WireCommand.SET_TIMEOUTS, timeouts)


# ---- the commands ----

_ELEMENT = required("element", STRING, "element_id returned by find_element/wait.")
_PARENT = optional("parent", STRING, "element_id of an element to search inside of.")
_BY = required("by", ParamType.LOCATOR)

_TAG = "Navigation"
_act(
    "get",
    _TAG,
    "Open a URL — driver.get(url)",
    lambda a: a.driver.get(a.string("url")),
    required("url", STRING, "URL to open.", example="https://example.com"),
)
_get("current_url", _TAG, "Current URL — driver.current_url", Returns.STRING, lambda a: a.driver.current_url)
_get("title", _TAG, "Page title — driver.title", Returns.STRING, lambda a: a.driver.title)
_get("page_source", _TAG, "Page HTML — driver.page_source", Returns.STRING, lambda a: a.driver.page_source)
_act("back", _TAG, "Go back in history — driver.back()", lambda a: a.driver.back())
_act("forward", _TAG, "Go forward in history — driver.forward()", lambda a: a.driver.forward())
_act("refresh", _TAG, "Reload the page — driver.refresh()", lambda a: a.driver.refresh())

_TAG = "Finding elements"
_post(
    "find_element",
    _TAG,
    "Find an element — driver.find_element(by, value)",
    Returns.ELEMENT,
    lambda a: a.session.context(a.get("parent")).find_element(*_by(a)),
    _BY,
    required("value", STRING, "Selector, xpath, id... according to `by`.", example="h1"),
    _PARENT,
)
_post(
    "find_elements",
    _TAG,
    "Find several elements — driver.find_elements(by, value)",
    Returns.ELEMENTS,
    lambda a: a.session.context(a.get("parent")).find_elements(*_by(a)),
    _BY,
    required("value", STRING, example="a"),
    _PARENT,
)
_post(
    "wait",
    _TAG,
    "Wait for a condition — WebDriverWait(driver, t).until(EC...). Returns the element (or true for"
    " invisible/not_present); 408 when it times out",
    Returns.ANY,
    _wait,
    _BY,
    required("value", STRING, example="#login"),
    optional("condition", ParamType.CONDITION, default="present"),
    optional("timeout_ms", UNSIGNED, "Maximum time to wait.", default=10000),
    optional("poll_ms", UNSIGNED, "Interval between checks.", default=250),
    _PARENT,
)
_get(
    "active_element",
    _TAG,
    "Focused element — driver.switch_to.active_element",
    Returns.ELEMENT,
    lambda a: a.driver.switch_to.active_element,
)

_TAG = "Elements"
_act("click", _TAG, "Click the element — el.click()", lambda a: a.element().click(), _ELEMENT)
_act("clear", _TAG, "Clear a field — el.clear()", lambda a: a.element().clear(), _ELEMENT)
_act(
    "send_keys",
    _TAG,
    "Type into the element — el.send_keys(...)",
    lambda a: a.element().send_keys(a.typed()),
    _ELEMENT,
    optional("text", STRING, "Text typed first.", example="text to type"),
    optional(
        "keys",
        ParamType.STRINGS,
        "Special keys sent after the text (ENTER, TAB, ESCAPE, ARROW_DOWN, F5...).",
        example=["ENTER"],
    ),
)
_get("text", _TAG, "Visible text — el.text", Returns.STRING, lambda a: a.element().text, _ELEMENT)
_get(
    "attribute",
    _TAG,
    "HTML attribute — el.get_attribute(name)",
    Returns.OPTIONAL_STRING,
    lambda a: a.element().get_dom_attribute(a.string("name")),
    _ELEMENT,
    required("name", STRING, example="href"),
)
_get(
    "property",
    _TAG,
    "DOM property — el.get_property(name)",
    Returns.OPTIONAL_STRING,
    _property,
    _ELEMENT,
    required("name", STRING, example="value"),
)
_get(
    "css_value",
    _TAG,
    "Computed CSS value — el.value_of_css_property(name)",
    Returns.STRING,
    lambda a: a.element().value_of_css_property(a.string("name")),
    _ELEMENT,
    required("name", STRING, example="color"),
)
_get("tag_name", _TAG, "Tag name — el.tag_name", Returns.STRING, lambda a: a.element().tag_name, _ELEMENT)
_get("rect", _TAG, "Position and size — el.rect", Returns.RECT, lambda a: a.element().rect, _ELEMENT)
_get(
    "is_displayed",
    _TAG,
    "Is it visible? — el.is_displayed()",
    Returns.BOOLEAN,
    lambda a: a.element().is_displayed(),
    _ELEMENT,
)
_get(
    "is_enabled",
    _TAG,
    "Is it enabled? — el.is_enabled()",
    Returns.BOOLEAN,
    lambda a: a.element().is_enabled(),
    _ELEMENT,
)
_get(
    "is_selected",
    _TAG,
    "Is it selected? — el.is_selected()",
    Returns.BOOLEAN,
    lambda a: a.element().is_selected(),
    _ELEMENT,
)
_get(
    "inner_html",
    _TAG,
    "Element innerHTML",
    Returns.STRING,
    lambda a: a.element().get_property("innerHTML"),
    _ELEMENT,
)
_get(
    "outer_html",
    _TAG,
    "Element outerHTML",
    Returns.STRING,
    lambda a: a.element().get_property("outerHTML"),
    _ELEMENT,
)
_act(
    "scroll_into_view",
    _TAG,
    "Scroll the page to the element",
    lambda a: a.driver.execute_script("arguments[0].scrollIntoView({block: 'center'})", a.element()),
    _ELEMENT,
)
_act(
    "focus",
    _TAG,
    "Focus the element",
    lambda a: a.driver.execute_script("arguments[0].focus()", a.element()),
    _ELEMENT,
)
_get(
    "shadow_root",
    _TAG,
    "Element shadow root — el.shadow_root",
    Returns.ELEMENT,
    lambda a: a.element().shadow_root,
    _ELEMENT,
)
_get(
    "element_screenshot",
    _TAG,
    "Screenshot of the element only (base64 PNG) — el.screenshot_as_base64",
    Returns.STRING,
    lambda a: a.element().screenshot_as_base64,
    _ELEMENT,
)
_act(
    "select",
    _TAG,
    "Pick an option of a <select> — Select(el).select_by_value/visible_text/index",
    _select,
    required("element", STRING, "element_id of the <select>."),
    optional("value", STRING, "Pick by the option's value attribute."),
    optional("text", STRING, "Pick by the option's visible text."),
    optional("index", UNSIGNED, "Pick by position (starting at 0)."),
)

_TAG = "JavaScript"
_post(
    "execute_script",
    _TAG,
    "Run JavaScript — driver.execute_script(script, *args)",
    Returns.ANY,
    lambda a: a.driver.execute_script(a.string("script"), *_script_args(a)),
    required(
        "script",
        STRING,
        "Body of a JS function; use `return` to send back a value and `arguments[i]` for the args.",
        example="return document.title",
    ),
    optional(
        "args",
        ParamType.ANY_LIST,
        'Arguments; `{"element_id": "..."}` becomes the matching element.',
        default=[],
    ),
)
_post(
    "execute_async_script",
    _TAG,
    "Run asynchronous JavaScript — driver.execute_async_script",
    Returns.ANY,
    lambda a: a.driver.execute_async_script(a.string("script"), *_script_args(a)),
    required(
        "script",
        STRING,
        "The last argument is the callback: call `arguments[arguments.length - 1](result)`.",
        example="const done = arguments[arguments.length - 1]; setTimeout(() => done(42), 500)",
    ),
    optional("args", ParamType.ANY_LIST, default=[]),
)

_TAG = "Windows and tabs"
_get(
    "window_handles",
    _TAG,
    "List windows/tabs — driver.window_handles",
    Returns.STRINGS,
    lambda a: a.driver.window_handles,
)
_get(
    "current_window_handle",
    _TAG,
    "Current window — driver.current_window_handle",
    Returns.STRING,
    lambda a: a.driver.current_window_handle,
)
_act(
    "switch_to_window",
    _TAG,
    "Switch window/tab — driver.switch_to.window(handle)",
    lambda a: a.driver.switch_to.window(a.string("handle")),
    required("handle", STRING, "Handle from window_handles/new_window."),
)
_post(
    "new_window",
    _TAG,
    "Open a new tab/window and switch to it — driver.switch_to.new_window()",
    Returns.STRING,
    _new_window,
    optional("kind", STRING, '"tab" (default) or "window".', default="tab"),
)
_act(
    "close",
    _TAG,
    "Close the current tab/window (not the browser) — driver.close()",
    lambda a: a.driver.close(),
)
_get(
    "get_window_rect",
    _TAG,
    "Window position and size — driver.get_window_rect()",
    Returns.RECT,
    lambda a: a.driver.get_window_rect(),
)
_act(
    "set_window_rect",
    _TAG,
    "Move/resize the window — driver.set_window_rect()",
    _set_window_rect,
    optional("x", INTEGER),
    optional("y", INTEGER),
    optional("width", UNSIGNED, example=1280),
    optional("height", UNSIGNED, example=800),
)
_act("maximize", _TAG, "Maximize — driver.maximize_window()", lambda a: a.driver.maximize_window())
_act("minimize", _TAG, "Minimize — driver.minimize_window()", lambda a: a.driver.minimize_window())
_act("fullscreen", _TAG, "Full screen — driver.fullscreen_window()", lambda a: a.driver.fullscreen_window())

_TAG = "Frames"
_act(
    "switch_to_frame",
    _TAG,
    "Enter an iframe — driver.switch_to.frame(...). Without index or element, goes back to the main document",
    _switch_to_frame,
    optional("index", UNSIGNED, "Index of the frame in the page."),
    optional("element", STRING, "element_id of the <iframe>."),
)
_act(
    "switch_to_parent_frame",
    _TAG,
    "Go back to the parent frame — driver.switch_to.parent_frame()",
    lambda a: a.driver.switch_to.parent_frame(),
)
_act(
    "switch_to_default_content",
    _TAG,
    "Go back to the main document — driver.switch_to.default_content()",
    lambda a: a.driver.switch_to.default_content(),
)

_TAG = "Alerts"
_get(
    "alert_text",
    _TAG,
    "Text of the alert/confirm/prompt — alert.text",
    Returns.STRING,
    lambda a: a.driver.switch_to.alert.text,
)
_act("accept_alert", _TAG, "Accept (OK) — alert.accept()", lambda a: a.driver.switch_to.alert.accept())
_act(
    "dismiss_alert",
    _TAG,
    "Dismiss (Cancel) — alert.dismiss()",
    lambda a: a.driver.switch_to.alert.dismiss(),
)
_act(
    "send_alert_text",
    _TAG,
    "Type into a prompt — alert.send_keys(text)",
    lambda a: a.driver.switch_to.alert.send_keys(a.string("text")),
    required("text", STRING),
)

_TAG = "Cookies"
_get(
    "get_cookies",
    _TAG,
    "All cookies — driver.get_cookies()",
    Returns.COOKIES,
    lambda a: a.driver.get_cookies(),
)
_post(
    "get_cookie",
    _TAG,
    "One cookie by name — driver.get_cookie(name)",
    Returns.COOKIE,
    _get_cookie,
    required("name", STRING),
)
_act(
    "add_cookie",
    _TAG,
    "Add a cookie (the page must be on its domain) — driver.add_cookie()",
    _add_cookie,
    required("cookie", ParamType.COOKIE),
)
_act(
    "delete_cookie",
    _TAG,
    "Delete a cookie — driver.delete_cookie(name)",
    lambda a: a.driver.delete_cookie(a.string("name")),
    required("name", STRING),
)
_act(
    "delete_all_cookies",
    _TAG,
    "Delete all cookies — driver.delete_all_cookies()",
    lambda a: a.driver.delete_all_cookies(),
)

_TAG = "Misc"
_get(
    "screenshot",
    _TAG,
    "Page screenshot (base64 PNG) — driver.get_screenshot_as_base64()",
    Returns.STRING,
    lambda a: a.driver.get_screenshot_as_base64(),
)
_post(
    "print_page",
    _TAG,
    "Print the page to PDF (base64) — driver.print_page()",
    Returns.STRING,
    _print_page,
    optional(
        "params",
        ParamType.OBJECT,
        "W3C print parameters (orientation, scale, background, page, margin, pageRanges, shrinkToFit).",
    ),
)
_act(
    "set_timeouts",
    _TAG,
    "Set timeouts — implicitly_wait / set_page_load_timeout / set_script_timeout",
    _set_timeouts,
    optional("implicit_ms", UNSIGNED, "Implicit wait when looking up elements."),
    optional("page_load_ms", UNSIGNED, "Maximum time for a page to load."),
    optional("script_ms", UNSIGNED, "Maximum time for execute_script/execute_async_script."),
)
_get(
    "get_timeouts",
    _TAG,
    "Current timeouts",
    Returns.TIMEOUTS,
    lambda a: a.driver.execute(WireCommand.GET_TIMEOUTS)["value"],
)
_act(
    "actions",
    _TAG,
    "Run a chain of mouse/keyboard actions — ActionChains(...).perform()",
    lambda a: actions.perform(a.session, a["actions"]),
    required("actions", ParamType.ACTIONS, "Steps run in sequence as a single chain."),
)
_act(
    "sleep",
    _TAG,
    "Pause (useful inside /batch) — time.sleep",
    lambda a: time.sleep(a.integer("ms") / 1000),
    required("ms", UNSIGNED, example=1000),
)
