"""WebDriver special keys, by their Selenium names: ENTER, TAB, CONTROL, ARROW_DOWN, F5..."""

import re
from collections.abc import Iterable

from selenium.webdriver.common.keys import Keys

from .errors import bad_request

_CODES: dict[str, str] = {
    **{name: code for name, code in vars(Keys).items() if name.isupper() and isinstance(code, str)},
    "CTRL": Keys.CONTROL,
    "ESC": Keys.ESCAPE,
}


def code(name: str) -> str:
    """The WebDriver code of a key name."""
    found = _CODES.get(re.sub("[- ]", "_", name.upper()))
    if found is None:
        raise bad_request(f"unknown key: '{name}'")
    return found


def code_or_character(key: str) -> str:
    """A key name or a single character."""
    return key if len(key) == 1 else code(key)


def typed(text: str | None, keys: Iterable[str] | None) -> str:
    """Text followed by special keys, as a single string to type."""
    return (text or "") + "".join(map(code, keys or ()))
