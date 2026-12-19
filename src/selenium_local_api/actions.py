"""The steps of the ``actions`` command (ActionChains). The ``type`` field selects the step."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from selenium.webdriver.common.action_chains import ActionChains

from .errors import bad_request
from .key_names import code_or_character
from .params import Param, ParamType, check, optional, required
from .session import Args, Session

STRING = ParamType.STRING
INTEGER = ParamType.INTEGER


@dataclass(frozen=True)
class ActionStep:
    type: str
    params: tuple[Param, ...]
    handler: Callable[[ActionChains, Args], Any]


def _move_to(chain: ActionChains, args: Args) -> None:
    # ActionChains has no method for a position in the page; like its own, it keeps both devices in step
    pointer: Any = chain.w3c_actions.pointer_action
    pointer.move_to_location(args.integer("x"), args.integer("y"))
    chain.w3c_actions.key_action.pause()


def _send_keys(chain: ActionChains, args: Args) -> None:
    element = args.optional_element()
    if element is not None:
        chain.send_keys_to_element(element, args.typed())
    else:
        chain.send_keys(args.typed())


_ELEMENT = optional("element", STRING)
_POSITION = (required("x", INTEGER), required("y", INTEGER))

ALL: tuple[ActionStep, ...] = (
    ActionStep(
        "move_to_element",
        (required("element", STRING), optional("x_offset", INTEGER), optional("y_offset", INTEGER)),
        lambda c, a: c.move_to_element_with_offset(a.element(), a.get("x_offset", 0), a.get("y_offset", 0)),
    ),
    ActionStep("move_to", _POSITION, _move_to),
    ActionStep("move_by_offset", _POSITION, lambda c, a: c.move_by_offset(a.integer("x"), a.integer("y"))),
    ActionStep("click", (_ELEMENT,), lambda c, a: c.click(a.optional_element())),
    ActionStep("double_click", (_ELEMENT,), lambda c, a: c.double_click(a.optional_element())),
    ActionStep("context_click", (_ELEMENT,), lambda c, a: c.context_click(a.optional_element())),
    ActionStep("click_and_hold", (_ELEMENT,), lambda c, a: c.click_and_hold(a.optional_element())),
    ActionStep("release", (_ELEMENT,), lambda c, a: c.release(a.optional_element())),
    ActionStep(
        "key_down",
        (required("key", STRING), _ELEMENT),
        lambda c, a: c.key_down(code_or_character(a.string("key")), a.optional_element()),
    ),
    ActionStep(
        "key_up",
        (required("key", STRING), _ELEMENT),
        lambda c, a: c.key_up(code_or_character(a.string("key")), a.optional_element()),
    ),
    ActionStep(
        "send_keys", (optional("text", STRING), optional("keys", ParamType.STRINGS), _ELEMENT), _send_keys
    ),
    ActionStep(
        "drag_and_drop",
        (required("source", STRING), required("target", STRING)),
        lambda c, a: c.drag_and_drop(a.element("source"), a.element("target")),
    ),
    ActionStep(
        "drag_and_drop_by_offset",
        (required("source", STRING), *_POSITION),
        lambda c, a: c.drag_and_drop_by_offset(a.element("source"), a.integer("x"), a.integer("y")),
    ),
)
_BY_TYPE = {step.type: step for step in ALL}


def perform(session: Session, steps: list[dict[str, Any]]) -> None:
    """Runs the steps in sequence as a single chain."""
    chain = ActionChains(session.driver)
    for step in steps:
        type_ = step.get("type")
        action = _BY_TYPE.get(type_) if isinstance(type_, str) else None
        if action is None:
            raise bad_request(f"unknown action type: '{type_ or ''}'")
        action.handler(chain, Args(session, check(action.type, action.params, step)))
    if steps:
        chain.perform()
