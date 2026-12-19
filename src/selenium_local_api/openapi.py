"""Builds the OpenAPI (Swagger) document.

The fixed routes and schemas come from ``resources/openapi-base.json``; the routes of the commands are
generated from ``commands.py``.
"""

import json
from collections.abc import Sequence
from typing import Any

from . import actions, commands
from .app_info import RESOURCES, VERSION
from .commands import Command, Returns
from .params import Param, object_schema, tagged_schema

# element commands that also have a GET route with the name in the URL
NAMED = frozenset({"attribute", "property", "css_value"})

_ELEMENT_REF = {"$ref": "#/components/schemas/ElementRef"}
_COOKIE_REF = {"$ref": "#/components/schemas/CookieDoc"}
_VALUE_SCHEMAS: dict[Returns, dict[str, Any]] = {
    Returns.NULL: {"type": "null"},
    Returns.STRING: {"type": "string"},
    Returns.OPTIONAL_STRING: {"type": ["string", "null"]},
    Returns.BOOLEAN: {"type": "boolean"},
    Returns.ELEMENT: _ELEMENT_REF,
    Returns.ELEMENTS: {"type": "array", "items": _ELEMENT_REF},
    Returns.STRINGS: {"type": "array", "items": {"type": "string"}},
    Returns.RECT: {"$ref": "#/components/schemas/Rect"},
    Returns.COOKIE: _COOKIE_REF,
    Returns.COOKIES: {"type": "array", "items": _COOKIE_REF},
    Returns.TIMEOUTS: {
        "type": "object",
        "properties": {name: {"type": ["integer", "null"]} for name in ("script", "pageLoad", "implicit")},
    },
    Returns.ANY: {"description": 'Any JSON value. Elements come as {"element_id": "..."}.'},
}


def document() -> dict[str, Any]:
    base: dict[str, Any] = json.loads((RESOURCES / "openapi-base.json").read_text(encoding="utf-8"))
    base["info"]["version"] = VERSION
    schemas = base["components"]["schemas"]
    schemas["Command"] = {
        "description": "A bot command. The `cmd` field selects the command;"
        " the other fields are its parameters.",
        "oneOf": [tagged_schema("cmd", command.name, command.params) for command in commands.ALL.values()],
    }
    schemas["Action"] = {
        "description": "An ActionChains step. The `type` field selects the action. `element` is always an"
        ' element_id; `key` takes a key name ("CONTROL", "SHIFT"...) or a single character ("a").',
        "oneOf": [tagged_schema("type", step.type, step.params) for step in actions.ALL],
    }
    for command in commands.ALL.values():
        path, operation = _route(command)
        base["paths"][path] = {"get" if command.get else "post": operation}
    return base


def _route(command: Command) -> tuple[str, dict[str, Any]]:
    path = f"/{command.name}"
    body: Sequence[Param] = command.params
    parameters: list[dict[str, Any]] = []
    if command.is_element_command:
        path = "/element/{element_id}" + path
        body = _without(body, "element")
        parameters.append(
            _path_parameter("element_id", "element_id returned by find_element / find_elements / wait")
        )
        if command.name in NAMED:
            path += "/{name}"
            body = _without(body, "name")
            parameters.append(_path_parameter("name", "Attribute/property name"))

    operation: dict[str, Any] = {
        "tags": [command.tag],
        "summary": command.summary,
        "description": f'Can also be sent to `/command` or `/batch` as `{{"cmd": "{command.name}", ...}}`.',
        "operationId": command.name,
        "parameters": parameters,
    }
    if body:
        operation["requestBody"] = {
            "required": any(param.required for param in body),
            "content": {"application/json": {"schema": object_schema(body)}},
        }
    operation["responses"] = _responses(command.returns)
    return path, operation


def _without(params: Sequence[Param], name: str) -> list[Param]:
    return [param for param in params if param.name != name]


def _path_parameter(name: str, description: str) -> dict[str, Any]:
    return {
        "name": name,
        "in": "path",
        "required": True,
        "description": description,
        "schema": {"type": "string"},
    }


def _responses(returns: Returns) -> dict[str, Any]:
    schema = {
        "type": "object",
        "required": ["ok", "value"],
        "properties": {"ok": {"type": "boolean", "const": True}, "value": _VALUE_SCHEMAS[returns]},
    }
    return {
        "200": {"description": "Success", "content": {"application/json": {"schema": schema}}},
        "400": {"$ref": "#/components/responses/BadRequest"},
        "401": {"$ref": "#/components/responses/Unauthorized"},
        "404": {"$ref": "#/components/responses/NotFound"},
        "409": {"$ref": "#/components/responses/NotOpen"},
        "default": {"$ref": "#/components/responses/Error"},
    }
