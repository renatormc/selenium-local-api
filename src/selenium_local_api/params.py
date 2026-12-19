"""Parameters of the commands and actions: their checks and their description in the OpenAPI document."""

import copy
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from enum import Enum, StrEnum
from typing import Any

from selenium.webdriver.common.by import By

from .errors import bad_request

_LOCATORS: dict[str, str] = {
    "css": By.CSS_SELECTOR,
    "xpath": By.XPATH,
    "id": By.ID,
    "name": By.NAME,
    "tag_name": By.TAG_NAME,
    "class_name": By.CLASS_NAME,
    "link_text": By.LINK_TEXT,
    "partial_link_text": By.PARTIAL_LINK_TEXT,
}
_LOCATOR_ALIASES = {"css_selector": "css", "tag": "tag_name", "class": "class_name"}


def locator(text: str) -> str | None:
    """The Selenium strategy. Accepts its own spellings too ("css selector", "TAG_NAME"...)."""
    name = text.lower().replace(" ", "_")
    return _LOCATORS.get(_LOCATOR_ALIASES.get(name, name))


class WaitCondition(StrEnum):
    """Expected condition of the ``wait`` command (like Selenium's ``expected_conditions``)."""

    PRESENT = "present"  # in the DOM
    VISIBLE = "visible"  # displayed
    CLICKABLE = "clickable"  # displayed and enabled
    INVISIBLE = "invisible"  # hidden or missing
    NOT_PRESENT = "not_present"  # not in the DOM


def _is_integer(value: Any, minimum: int, maximum: int) -> bool:
    # bool is a subclass of int
    return type(value) is int and minimum <= value <= maximum


def _is_list_of(value: Any, item_type: type) -> bool:
    return isinstance(value, list) and all(isinstance(item, item_type) for item in value)


def _is_cookie(value: Any) -> bool:
    return isinstance(value, dict) and all(isinstance(value.get(key), str) for key in ("name", "value"))


@dataclass(frozen=True)
class _TypeInfo:
    schema: str
    expected: str
    check: Callable[[Any], bool]


class ParamType(Enum):
    STRING = _TypeInfo("string", "a string", lambda v: isinstance(v, str))
    INTEGER = _TypeInfo("integer", "an integer", lambda v: _is_integer(v, -(2**63), 2**63 - 1))
    # an integer that can't be negative (milliseconds, indexes, sizes)
    UNSIGNED = _TypeInfo("integer", "a non-negative integer", lambda v: _is_integer(v, 0, 2**31 - 1))
    OBJECT = _TypeInfo("object", "an object", lambda v: isinstance(v, dict))
    STRINGS = _TypeInfo("array", "a list of strings", lambda v: _is_list_of(v, str))
    ANY_LIST = _TypeInfo("array", "a list", lambda v: isinstance(v, list))
    ACTIONS = _TypeInfo("array", "a list of actions", lambda v: _is_list_of(v, dict))
    COOKIE = _TypeInfo("CookieDoc", "a cookie", _is_cookie)
    LOCATOR = _TypeInfo(
        "Locator",
        "one of " + ", ".join(_LOCATORS),
        lambda v: isinstance(v, str) and locator(v) is not None,
    )
    CONDITION = _TypeInfo(
        "WaitCondition", "one of " + ", ".join(WaitCondition), lambda v: v in list(WaitCondition)
    )


@dataclass(frozen=True)
class Param:
    name: str
    type: ParamType
    required: bool
    doc: str | None = None
    example: Any = None
    default: Any = None

    def schema(self) -> dict[str, Any]:
        info = self.type.value
        schema: dict[str, Any]
        if info.schema[0].isupper():
            schema = {"$ref": f"#/components/schemas/{info.schema}"}
        elif self.required or self.default is not None:
            schema = {"type": info.schema}
        else:
            schema = {"type": [info.schema, "null"]}
        if self.type is ParamType.UNSIGNED:
            schema["minimum"] = 0
        elif self.type is ParamType.STRINGS:
            schema["items"] = {"type": "string"}
        elif self.type is ParamType.ANY_LIST:
            schema["items"] = {}
        elif self.type is ParamType.ACTIONS:
            schema["items"] = {"$ref": "#/components/schemas/Action"}
        if self.doc is not None:
            schema["description"] = self.doc
        if self.default is not None:
            schema["default"] = self.default
        if self.example is not None:
            schema["example"] = self.example
        return schema


def required(name: str, type_: ParamType, doc: str | None = None, *, example: Any = None) -> Param:
    return Param(name, type_, True, doc, example)


def optional(
    name: str, type_: ParamType, doc: str | None = None, *, example: Any = None, default: Any = None
) -> Param:
    return Param(name, type_, False, doc, example, default)


def check(owner: str, params: Sequence[Param], values: dict[str, Any]) -> dict[str, Any]:
    """The parameters among the values received, checked and with the defaults filled in.

    ``owner`` is the command name, for the messages. Other fields are ignored.
    """
    checked: dict[str, Any] = {}
    for param in params:
        value = values.get(param.name)
        if value is None:
            if param.required:
                raise bad_request(f"{owner}: missing field `{param.name}`")
            if param.default is not None:
                checked[param.name] = copy.copy(param.default)
        elif param.type.value.check(value):
            checked[param.name] = value
        else:
            expected = param.type.value.expected
            raise bad_request(f"{owner}: invalid value for `{param.name}`: expected {expected}")
    return checked


def object_schema(params: Sequence[Param]) -> dict[str, Any]:
    """Schema of an object with these parameters."""
    schema: dict[str, Any] = {"type": "object"}
    names = [param.name for param in params if param.required]
    if names:
        schema["required"] = names
    schema["properties"] = {param.name: param.schema() for param in params}
    return schema


def tagged_schema(tag_field: str, tag: str, params: Sequence[Param]) -> dict[str, Any]:
    """Schema of a command or action: its parameters plus the field that selects it."""
    schema = object_schema(params)
    schema["required"] = [*schema.get("required", []), tag_field]
    schema["properties"][tag_field] = {"type": "string", "enum": [tag]}
    return schema
