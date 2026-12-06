"""A flight case: the four specs side by side, as they are sent to be solved
(``design/DECISIONS.md`` 14.6), and the problems a case that does not
validate gives (14.5).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Optional, get_args

from pydantic import BaseModel, ValidationError

from engine.models.sub.tanks import FLUIDS, TIMED_FIELDS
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
    if stage == "motor" and names[:1] == ["thrust_from"] and len(names) > 1:
        # Where the thrust came from is a form of its own: its fields are
        # placed under it.
        field = ".".join(names)
    if stage == "rocket":
        field = _coefficient_field(names) or field
    message = _message(error, field, discriminator)
    tank = _tank_index(loc) if stage == "motor" else None
    if tank is not None and "tanks" in names:
        # A motor's tanks have no ids: placed by index, named from 1.
        inside = _formula_field(names[names.index("tanks") + 1 :])
        field = ".".join(["tanks", str(tank), *inside]) if inside else "tanks"
        said = _tank_message(error, inside) or message
        message = f"Tank {tank + 1}: {said[0].lower()}{said[1:]}"
    return Problem(stage=stage, part=part, field=field, message=message)


def _coefficient_field(names: list[str]) -> Optional[str]:
    """The key of the coefficient a location goes through, whatever inside
    it the error is about: ``coefficients.cN`` for a generic surface,
    ``aerodynamics.coefficients.cN`` for the model of the whole rocket.
    None for a location that goes through none."""
    for i, name in enumerate(names[:-1]):
        if name == "coefficients":
            return ".".join(names[: i + 2])
    return None


def _tank_index(loc: Sequence) -> Optional[int]:
    """The index of the motor's tank a location goes through, if any."""
    for i in range(len(loc) - 1):
        if loc[i] == "tanks" and isinstance(loc[i + 1], int):
            return loc[i + 1]
    return None


def _formula_field(inside: list[str]) -> list[str]:
    """The fields inside a tank a location goes through, those inside a
    formula left out: a formula's ``expression`` given wrong is placed on
    the field that holds the formula, as a number of the wrong kind there
    is."""
    if len(inside) > 1 and inside[0] in TIMED_FIELDS:
        return inside[:1]
    if len(inside) > 2 and inside[0] in FLUIDS and inside[1] == "density":
        return inside[:2]
    return inside


def _tank_message(error: Mapping, inside: list[str]) -> Optional[str]:
    """What a field of a tank that takes a number, a table or a formula
    must be: pydantic's own words name only the first form it tried. An
    error a validator words itself (an expression that cannot be read) is
    said in its own words."""
    if error["type"] in ("missing", "value_error"):
        return None
    if not inside:
        return "it must be a tank, with its fields."
    name = inside[-1]
    if name in TIMED_FIELDS and len(inside) == 1:
        words = name.replace("_", " ")
        return (
            f"the {words} must be a number, a table of (time in s, value) "
            "rows, or an expression of t (the time in s)."
        )
    if name == "density" and len(inside) == 2:
        return (
            f"the {inside[0]}'s density must be a number in kg/m^3, a table "
            "of (temperature in K, pressure in Pa, density in kg/m^3) rows, "
            "or an expression of T (the temperature in K) and p (the "
            "pressure in Pa)."
        )
    if name == "profile" and len(inside) == 1:
        return "the profile must be (height in m, radius in m) rows."
    if name == "geometry" and len(inside) == 1:
        return (
            "the geometry must be stretches of ((start in m, end in m), "
            "radius in m)."
        )
    return None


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
    # The data whose discriminator's value was passed over: a field of the
    # same name after it (the whole rocket's ``coefficients``, of the kind
    # "coefficients") is a field.
    tagged = None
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
            is_tag = current is not tagged and any(
                current.get(key) == element for key in _DISCRIMINATORS
            )
            if is_tag and not last:
                tagged = current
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


# What a field is called in a message, where its own name would not say.
_LABELS = {"thrust_from.text": "the thrust expression"}


def _message(
    error: Mapping, field: Optional[str], discriminator: Optional[str]
) -> str:
    """One plain sentence from a pydantic error."""
    kind = error["type"]
    if field is None:
        label = "this value"
    else:
        name = field.rsplit(".", 1)[-1].replace("_", " ")
        label = _LABELS.get(field, f"the {name}")
    ctx = error.get("ctx") or {}
    if discriminator is not None:
        if field != discriminator:
            label = f"the {discriminator.replace('_', ' ')} of {label}"
        expected = error["ctx"].get("expected_tags")
        if expected:
            text = f"{label} must be one of {expected}"
        else:
            text = f"{label} is required"
    elif kind == "missing" and "error" in ctx:
        # A field a validator found missing, with its own words.
        text = str(ctx["error"])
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
        known = field.rsplit(".", 1)[-1] if field else field
        text = f"'{known}' is not a known field here: remove it"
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
