"""What the spec models share: ids, code names, sources, problems.

A *spec* is the declarative description of one thing the GUI edits (an
environment, a motor, a rocket, a flight configuration). Field names inside a
spec are RocketPy's argument names; units are SI. The specs are sent side by
side as a flight case (``engine.specs.case``) and turned into RocketPy objects
by ``engine.builders``.
"""

from __future__ import annotations

import keyword
import re
from typing import Annotated, Literal, Optional, Union

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

# An id is made by the app and never by the engine, which only echoes it back
# (in problems, in results).
Id = Annotated[str, StringConstraints(min_length=1, max_length=64)]

Stage = Literal["environment", "motor", "rocket", "flight"]

# A quantity given as one value, or as a table of (x, value) rows.
Table = list[tuple[float, float]]
ScalarOrTable = Union[float, Table]


class SpecModel(BaseModel):
    """Base of every spec model: unknown fields are an error, not ignored, so a
    misspelt name in a project file is caught instead of silently dropped."""

    model_config = ConfigDict(extra="forbid")


def code_name(name: str) -> str:
    """The name a part or a flight event goes by in code written by the user.

    It is RocketPy's own rule (``rocketpy.tools.snake_case_key``), so that
    ``parts.air_brakes`` is the same name RocketPy uses for the controls of
    that part (``context.controls.air_brakes``), for a sensor's readings and
    for a controller's records. "Apogee controller" and "ApogeeController"
    both give ``apogee_controller``.

    The rule is written out here, not imported, so the models can be loaded
    without importing RocketPy; a test checks the two never drift apart.
    """
    text = _ACRONYM_END.sub("_", _LOWER_TO_UPPER.sub("_", str(name)))
    key = _NOT_ALPHANUMERIC.sub("_", text).strip("_").lower()
    if not key:
        key = "controllable"
    if key[0].isdigit():
        key = f"controllable_{key}"
    return key


_LOWER_TO_UPPER = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")
_ACRONYM_END = re.compile(r"(?<=[A-Z])(?=[A-Z][a-z])")
_NOT_ALPHANUMERIC = re.compile(r"[^0-9a-zA-Z]+")


class SourceFile(SpecModel):
    """A file some values were read from. Only its name is kept: the values
    themselves are in the spec, so a project flies without the file."""

    name: str
    # First and last date the file holds data for (weather files), ISO dates.
    covers: Optional[tuple[str, str]] = None


class Curve1D(SpecModel):
    """A curve as the points that are flown, with where they came from."""

    points: Table = Field(min_length=1)
    source: Optional[SourceFile] = None


class WhenNever(SpecModel):
    kind: Literal["never"] = "never"


class WhenBurnout(SpecModel):
    kind: Literal["burnout"] = "burnout"


class WhenApogee(SpecModel):
    kind: Literal["apogee"] = "apogee"


class WhenTime(SpecModel):
    kind: Literal["time"] = "time"
    time: float = Field(ge=0)


class WhenCode(SpecModel):
    """Python defining the condition, as RocketPy takes it for ``enable_on``
    and ``disable_on``."""

    kind: Literal["code"] = "code"
    code: str


# When a controller or a flight event is switched on or off during the flight.
When = Annotated[
    Union[WhenNever, WhenBurnout, WhenApogee, WhenTime, WhenCode],
    Field(discriminator="kind"),
]


class Problem(BaseModel):
    """Something wrong with a case, placed as closely as the engine can tell.

    ``part`` is the id of a rocket part or of a flight event; ``field`` is the
    name of the field in its spec (``"code"`` for its code). A message is one
    sentence a person can act on.
    """

    stage: Stage
    part: Optional[Id] = None
    field: Optional[str] = None
    message: str
    severity: Literal["error", "warning"] = "error"


class BuildError(Exception):
    """A case that cannot be built or solved: carries its problems."""

    def __init__(self, problems: list[Problem]):
        self.problems = list(problems)
        super().__init__("; ".join(p.message for p in self.problems))


def problem(
    stage: Stage,
    message: str,
    *,
    part: Optional[str] = None,
    field: Optional[str] = None,
    severity: Literal["error", "warning"] = "error",
) -> Problem:
    """Shorthand used by the builders."""
    return Problem(
        stage=stage, part=part, field=field, message=message, severity=severity
    )


# Added for the specs of environment, motor, rocket and flight.

# Three numbers: a point (x, y, z) or a vector, in the frame its field names.
Vector3 = tuple[float, float, float]

# An inertia tensor as RocketPy takes it: (I11, I22, I33), or with the
# products of inertia, (I11, I22, I33, I12, I13, I23).
Inertia = Union[
    tuple[float, float, float],
    tuple[float, float, float, float, float, float],
]

# A value in the memory a controller or a flight event starts every flight
# with (RocketPy's ``memory``): what a project file can hold, unnested.
MemoryValue = Union[bool, float, str, list[float], None]


def check_names(names: list[str], what: str) -> None:
    """Raise ``ValueError`` unless every name can be read as an attribute in
    code written by the user, as RocketPy requires of the names of controls,
    outputs and states: letters, digits and underscores, not starting with a
    digit or an underscore, not a Python keyword, and no name twice."""
    for name in names:
        if (
            not name.isidentifier()
            or keyword.iskeyword(name)
            or name.startswith("_")
        ):
            raise ValueError(
                f"The {what} name '{name}' cannot be used: use letters, "
                "digits and underscores, starting with a letter."
            )
    if len(set(names)) != len(names):
        raise ValueError(f"Each {what} name must be used only once.")


def check_unique(values: list[str], message: str) -> None:
    """Raise ``ValueError`` with ``message`` (formatted with the first value
    found twice) if any value appears more than once."""
    seen: set[str] = set()
    for value in values:
        if value in seen:
            raise ValueError(message.format(value))
        seen.add(value)
