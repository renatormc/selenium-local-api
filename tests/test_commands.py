from typing import Any

import pytest

from selenium_local_api import commands, key_names, openapi
from selenium_local_api.errors import ApiError
from selenium_local_api.params import check


def test_every_command_is_documented_under_a_known_tag() -> None:
    document = openapi.document()
    tags = {tag["name"] for tag in document["tags"]}
    operations = {op["operationId"] for path in document["paths"].values() for op in path.values()}
    for command in commands.ALL.values():
        assert command.tag in tags
        assert command.name in operations


def test_commands_do_not_collide_with_fixed_routes() -> None:
    assert not commands.ALL.keys() & {"status", "browser", "command", "batch", "element"}


def test_get_commands_take_their_parameters_from_the_url() -> None:
    """GET requests have no body to carry parameters."""
    for command in commands.ALL.values():
        if command.get:
            in_url = {"element", "name"} if command.name in openapi.NAMED else {"element"}
            assert {param.name for param in command.params} <= in_url


def test_defaults_are_filled_in() -> None:
    params = commands.find("wait").params
    checked = check("wait", params, {"by": "css selector", "value": "#a", "parent": None, "other": 1})
    assert checked == {
        "by": "css selector",
        "value": "#a",
        "condition": "present",
        "timeout_ms": 10000,
        "poll_ms": 250,
    }


@pytest.mark.parametrize(
    "values",
    [
        {"by": "css"},
        {"by": "nope", "value": "a"},
        {"by": "css", "value": 1},
        {"by": "css", "value": "a", "timeout_ms": -1},
        {"by": "css", "value": "a", "timeout_ms": 1.5},
        {"by": "css", "value": "a", "timeout_ms": True},
        {"by": "css", "value": "a", "condition": ["present"]},
    ],
)
def test_parameters_are_checked(values: dict[str, Any]) -> None:
    with pytest.raises(ApiError) as error:
        check("wait", commands.find("wait").params, values)
    assert error.value.type == "invalid_argument"


def test_key_names() -> None:
    assert key_names.typed("a", ["enter"]) == "a\ue007"
    assert key_names.code("page down") == "\ue00f"
    assert key_names.code("ctrl") == key_names.code("CONTROL")
    assert key_names.code_or_character("x") == "x"
    assert key_names.typed(None, None) == ""
    with pytest.raises(ApiError):
        key_names.code("NOPE")
