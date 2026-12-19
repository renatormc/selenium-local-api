"""The WebDriver connection, and the conversion of elements to and from the API.

Elements cross the API as ``{"element_id": "..."}``, with WebDriver's own element id.
"""

from collections.abc import Iterable
from typing import Any

from selenium.webdriver.remote.shadowroot import ShadowRoot
from selenium.webdriver.remote.webdriver import WebDriver
from selenium.webdriver.remote.webelement import WebElement

from . import key_names
from .errors import bad_request

_ELEMENT_ID = "element_id"
_SHADOW_PREFIX = "shadow-"


class Session:
    def __init__(self, driver: WebDriver) -> None:
        self.driver = driver
        # shadow roots get ids of our own, to tell them from elements
        self._shadow_roots: dict[str, ShadowRoot] = {}

    def element(self, element_id: str) -> WebElement:
        if element_id.startswith(_SHADOW_PREFIX):
            raise bad_request("a shadow root can only be searched (find_element, find_elements, wait)")
        return self.driver.create_web_element(element_id)

    def context(self, parent_id: str | None) -> WebDriver | WebElement | ShadowRoot:
        """Where to search: the page (None), an element or a shadow root."""
        if parent_id is None:
            return self.driver
        return self._shadow_roots.get(parent_id) or self.element(parent_id)

    def to_api(self, value: Any) -> Any:
        """WebDriver result -> API."""
        if isinstance(value, WebElement):
            return {_ELEMENT_ID: value.id}
        if isinstance(value, ShadowRoot):
            for known_id, root in self._shadow_roots.items():
                if root == value:
                    return {_ELEMENT_ID: known_id}
            new_id = f"{_SHADOW_PREFIX}{len(self._shadow_roots) + 1}"
            self._shadow_roots[new_id] = value
            return {_ELEMENT_ID: new_id}
        if isinstance(value, dict):
            return {str(key): self.to_api(item) for key, item in value.items()}
        if isinstance(value, list):
            return [self.to_api(item) for item in value]
        return value

    def to_webdriver(self, value: Any) -> Any:
        """API script argument -> WebDriver: ``{"element_id": X}`` becomes the element."""
        if isinstance(value, dict):
            if len(value) == 1 and isinstance(value.get(_ELEMENT_ID), str):
                return self.context(value[_ELEMENT_ID])
            return {key: self.to_webdriver(item) for key, item in value.items()}
        if isinstance(value, list):
            return [self.to_webdriver(item) for item in value]
        return value


class Args:
    """Parameters of a command or action, already checked against its ``Param`` list."""

    def __init__(self, session: Session, values: dict[str, Any]) -> None:
        self.session = session
        self.driver = session.driver
        self._values = values

    def __contains__(self, name: str) -> bool:
        return name in self._values

    def __getitem__(self, name: str) -> Any:
        return self._values[name]

    def get(self, name: str, default: Any = None) -> Any:
        return self._values.get(name, default)

    def string(self, name: str) -> str:
        return str(self._values[name])

    def integer(self, name: str) -> int:
        return int(self._values[name])

    def element(self, name: str = "element") -> WebElement:
        """The element whose id is in the parameter."""
        return self.session.element(self.string(name))

    def optional_element(self) -> WebElement | None:
        return self.element() if "element" in self else None

    def typed(self) -> str:
        """The ``text`` and ``keys`` parameters as a single string to type."""
        keys: Iterable[str] | None = self.get("keys")
        return key_names.typed(self.get("text"), keys)
