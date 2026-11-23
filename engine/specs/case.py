"""A flight case: the four specs side by side, as they are sent to be solved
(``design/DECISIONS.md`` 14.6), and the problems a case that does not
validate gives (14.5).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Optional, get_args

from pydantic import BaseModel, ValidationError

from engine.specs.common import Problem, SpecModel, Stage
from engine.specs.environment import EnvironmentSpec
from engine.specs.flight import FlightSpec
from engine.specs.motor import MotorSpec
from engine.specs.rocket import RocketSpec


class FlightCase(SpecModel):
    """What is solved: the environment, the motor, the rocket and the flight
    configuration, side by side."""

    environment: EnvironmentSpec
    motor: MotorSpec
    rocket: RocketSpec
    flight: FlightSpec


def case_has_code(case: FlightCase) -> bool:
    """Whether the case carries Python written by the user: a controller, an
    effector, a parachute trigger, a ``When`` given as code, or a flight
    event. Such a case runs only in the desktop sidecar (14.4)."""
    return _carries_code(case)


def _carries_code(value: object) -> bool:
    if isinstance(value, BaseModel):
        if "code" in type(value).model_fields:
            return True
        return any(
            _carries_code(getattr(value, name))
            for name in type(value).model_fields
        )
    if isinstance(value, (list, tuple)):
        return any(_carries_code(item) for item in value)
    if isinstance(value, dict):
        return any(_carries_code(item) for item in value.values())
    return False


_STAGES = get_args(Stage)
# Where a location goes through an item with an id of its own, which a
# problem is then placed on: a part of the rocket, an event of the flight.
_ITEMS_WITH_IDS = (("rocket", "parts"), ("flight", "events"))
# The fields that tell the forms of a union apart. Pydantic puts the value
# of the one used in the location of an error inside that form.
_DISCRIMINATORS = ("kind", "fins_kind", "sensor_kind", "controller_kind")


def problems_from_validation(
    exc: ValidationError, data: object
) -> list[Problem]:
    """The problems of a flight case that does not validate.

    ``data`` is what was validated. Each error is placed on its stage (the
    first element of its location); on a part of the rocket or an event of
    the flight, by its id, when the location goes through one and ``data``
    has an id there; and on a field, the last field name in the location
    (for an error on a part as a whole, none). A location outside the four
    specs, such as an unknown field of the case, is put on the flight, the
    case being a flight's.

    One problem is kept for each place (stage, part and field): the first
    error found there. A value that fits none of the forms a field can take
    gives one error per form, all on that field.
    """
    problems: dict[tuple, Problem] = {}
    for error in exc.errors():
        problem = _problem(error, data)
        problems.setdefault(
            (problem.stage, problem.part, problem.field), problem
        )
    return list(problems.values())


def _problem(error: Mapping, data: object) -> Problem:
    loc = tuple(error["loc"])
    stage = loc[0] if loc and loc[0] in _STAGES else "flight"
    names, part = _walk(loc, data, error["type"] == "missing")
    field = names[-1] if names else None
    # The form of a union missing or unknown: on the part as a whole, the
    # field is the one telling the forms apart.
    discriminator = _discriminator(error)
    if discriminator is not None and field is None:
        field = discriminator
    return Problem(
        stage=stage,
        part=part,
        field=field,
        message=_message(error, field, discriminator),
    )


def _discriminator(error: Mapping) -> Optional[str]:
    """The field telling the forms of a union apart, for an error about
    which form was given (pydantic's ``union_tag_invalid`` and
    ``union_tag_not_found``, and the parts' own, which has their context)."""
    ctx = error.get("ctx") or {}
    if "discriminator" not in ctx:
        return None
    return str(ctx["discriminator"]).strip("'")


def _walk(
    loc: Sequence, data: object, missing: bool
) -> tuple[list[str], Optional[str]]:
    """Follow ``loc`` through ``data``: the field names it goes through
    (after the part or event it reaches, if any) and that part's id.

    An element that is not a key or an index of the data there is a label
    pydantic adds (the form of a union), and is passed over; so is a
    discriminator's value. The last element of an error for a missing field
    is that field, which the data does not have.
    """
    names: list[str] = []
    part: Optional[str] = None
    path: list = []
    current = data
    for i, element in enumerate(loc):
        last = i == len(loc) - 1
        # The stage the location starts with is not a field.
        is_field = not (i == 0 and element in _STAGES)
        if isinstance(element, int) and isinstance(current, list):
            if element >= len(current):
                break
            current = current[element]
            if tuple(path) in _ITEMS_WITH_IDS:
                part = _id_of(current)
                if part is not None:
                    names = []
            path.append(element)
            continue
        if not isinstance(element, str):
            break
        if isinstance(current, dict):
            is_tag = any(
                current.get(key) == element for key in _DISCRIMINATORS
            )
            if element in current and not (is_tag and not last):
                if is_field:
                    names.append(element)
                path.append(element)
                current = current[element]
                continue
        if last and missing and is_field:
            names.append(element)
    return names, part


def _id_of(item: object) -> Optional[str]:
    if isinstance(item, dict):
        value = item.get("id")
        if isinstance(value, str) and 1 <= len(value) <= 64:
            return value
    return None


def _message(
    error: Mapping, field: Optional[str], discriminator: Optional[str]
) -> str:
    """One plain sentence from a pydantic error."""
    kind = error["type"]
    label = f"the {field.replace('_', ' ')}" if field else "this value"
    if discriminator is not None:
        if field != discriminator:
            label = f"the {discriminator.replace('_', ' ')} of {label}"
        expected = error["ctx"].get("expected_tags")
        if expected:
            text = f"{label} must be one of {expected}"
        else:
            text = f"{label} is required"
    elif kind == "missing" and isinstance(error["loc"][-1], int):
        # An item missing from a fixed number of values.
        text = f"{label} has too few values"
    elif kind == "missing":
        text = f"{label} is required"
    elif kind == "too_short":
        text = f"{label} has too few values"
    elif kind == "too_long":
        text = f"{label} has too many values"
    elif kind == "extra_forbidden":
        text = f"'{field}' is not a known field here: remove it"
    elif kind == "value_error":
        text = str(error["ctx"]["error"])
    elif kind == "string_pattern_mismatch":
        text = f"{label} is not one of the names allowed here"
    elif error["msg"].startswith("Input should"):
        text = label + error["msg"][len("Input") :]
    else:
        text = f"{label} is not valid: {error['msg']}"
    text = " ".join(text.split()) or "This value is not valid"
    text = text[0].upper() + text[1:]
    return text if text.endswith(".") else text + "."
