"""A flight case as RocketPy code, one cell per stage, for a notebook that
runs with RocketPy alone.

Each stage is validated and written on its own: a stage that is not given
has no code, and one whose spec does not validate, or that cannot be
written, has its problems instead. The cells share the variables
``environment``, ``motor``, ``rocket`` and ``flight``; the first cell
imports what the others use. Nothing is built or run here: the user's code
goes into its cell as it was written.
"""

from __future__ import annotations

import builtins
import functools
import keyword
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field, ValidationError

from engine.script.code import Piece, piece_problems
from engine.script.environment import write_environment
from engine.script.flight import flight_pieces, write_flight
from engine.script.motor import write_motor
from engine.script.rocket import rocket_pieces, write_rocket
from engine.script.writer import WIDTH, Cell, Imports, Names
from engine.specs.case import problems_from_validation
from engine.specs.common import BuildError, Problem, SpecModel
from engine.specs.environment import EnvironmentSpec
from engine.specs.flight import FlightSpec
from engine.specs.motor import MotorSpec
from engine.specs.rocket import RocketSpec

CellStage = Literal["setup", "environment", "motor", "rocket", "flight"]

_STAGES = (
    ("environment", "Environment", EnvironmentSpec),
    ("motor", "Motor", MotorSpec),
    ("rocket", "Rocket", RocketSpec),
    ("flight", "Flight", FlightSpec),
)

# The notebook's own variables, which the user's code must not bind.
FIXED = {"environment", "motor", "rocket", "flight", "parts", "events"}

# The modules a notebook may import whole, by the name each is bound to.
_MODULES = {"math": "math", "numpy": "np"}
_STANDARD = ("math", "datetime", "types")
# RocketPy's names for the dynamics of a flight phase, which the user's
# code can use as it can in the engine.
_DYNAMICS = "rocketpy.simulation.helpers.dynamics"


class CasePythonRequest(SpecModel):
    """The stages of a flight case, each the spec its field of
    ``FlightCase`` takes, or None for a stage not finished. Each is
    validated on its own."""

    environment: Optional[dict[str, Any]] = None
    motor: Optional[dict[str, Any]] = None
    rocket: Optional[dict[str, Any]] = None
    flight: Optional[dict[str, Any]] = None


class PythonCell(BaseModel):
    """One cell of the notebook: the code of a stage, or the problems that
    keep it from being written."""

    stage: CellStage
    title: str
    code: Optional[str] = None
    problems: list[Problem] = Field(default_factory=list)


class CasePython(BaseModel):
    """The case as RocketPy code: the imports, then a cell per stage."""

    cells: list[PythonCell]


class _Listed:
    """Validation errors in the shape ``problems_from_validation`` reads."""

    def __init__(self, errors):
        self._errors = errors

    def errors(self):
        return self._errors


def _validated(stage: str, model, data) -> tuple[Any, list[Problem]]:
    try:
        return model.model_validate(data), []
    except ValidationError as error:
        errors = [{**e, "loc": (stage, *e["loc"])} for e in error.errors()]
        return None, problems_from_validation(_Listed(errors), {stage: data})


def case_python(request: CasePythonRequest) -> CasePython:
    """The cells of ``request``: the imports, then the environment, the
    motor, the rocket and the flight."""
    specs: dict[str, Any] = {}
    problems: dict[str, list[Problem]] = {}
    for stage, _, model in _STAGES:
        data = getattr(request, stage)
        if data is None:
            continue
        spec, found = _validated(stage, model, data)
        if found:
            problems[stage] = found
        else:
            specs[stage] = spec

    pieces: list[Piece] = []
    if "rocket" in specs:
        pieces += rocket_pieces(specs["rocket"])
    if "flight" in specs:
        pieces += flight_pieces(specs["flight"])
    for found in piece_problems(pieces, FIXED, _library()):
        problems.setdefault(found.stage, []).append(found)
        specs.pop(found.stage, None)

    names = Names(
        FIXED
        | _library()
        | set(keyword.kwlist)
        | set(dir(builtins))
        | {name for piece in pieces for name in piece.defined}
    )
    with_code = bool(pieces)
    codes: dict[str, str] = {}
    imports = Imports()
    for stage, _, _ in _STAGES:
        if stage not in specs:
            continue
        cell = Cell(names)
        try:
            _write(stage, specs[stage], cell, with_code)
        except BuildError as error:
            problems[stage] = error.problems
            continue
        _code_imports(
            [piece for piece in pieces if piece.stage == stage], cell
        )
        codes[stage] = cell.source()
        imports.update(cell.imports)

    cells = [
        PythonCell(
            stage="setup",
            title="Imports",
            code=imports_source(imports) or None,
        )
    ]
    for stage, title, _ in _STAGES:
        cells.append(
            PythonCell(
                stage=stage,
                title=title,
                code=codes.get(stage),
                problems=problems.get(stage, []),
            )
        )
    return CasePython(cells=cells)


def _write(stage: str, spec, cell: Cell, with_code: bool) -> None:
    if stage == "environment":
        write_environment(spec, cell)
    elif stage == "motor":
        write_motor(spec, cell)
    elif stage == "rocket":
        write_rocket(spec, cell, with_code)
    else:
        write_flight(spec, cell)


@functools.cache
def _library() -> frozenset[str]:
    """Every name a notebook may import: RocketPy's, ``math``, ``np`` and
    the few of the standard library the cells use."""
    import inspect

    import rocketpy
    from rocketpy.simulation.helpers import dynamics

    return frozenset(
        {
            name
            for name in dir(rocketpy)
            if not name.startswith("_")
            and not inspect.ismodule(getattr(rocketpy, name))
        }
        | _dynamics_names(dynamics)
        | {"math", "np", "SimpleNamespace", "datetime", "timedelta"}
        | {"timezone", "euler313_to_quaternions"}
    )


def _dynamics_names(dynamics) -> set[str]:
    return {
        name
        for name in dir(dynamics)
        if name.endswith("_DYNAMICS") and name.isupper()
    }


def _code_imports(pieces: list[Piece], cell: Cell) -> None:
    """What the user's code reads of what the engine gives it: ``np``,
    ``math`` and RocketPy's dynamics of a flight phase."""
    from rocketpy.simulation.helpers import dynamics

    read = set()
    for piece in pieces:
        read |= piece.read - piece.imported
    if "np" in read:
        cell.imports.module("numpy")
    if "math" in read:
        cell.imports.module("math")
    used = sorted(read & _dynamics_names(dynamics))
    if used:
        cell.imports.add(_DYNAMICS, *used)


def imports_source(imports: Imports) -> str:
    """The import statements, the standard library's first, as isort
    orders them."""
    groups: list[list[str]] = [[], []]
    for third in (False, True):
        lines = groups[third]
        for module in sorted(imports.modules):
            if (module not in _STANDARD) == third:
                bound = _MODULES.get(module, module)
                alias = f" as {bound}" if bound != module else ""
                lines.append(f"import {module}{alias}")
        for module in sorted(imports.names):
            if (module.split(".")[0] not in _STANDARD) == third:
                lines.append(_from(module, imports.names[module]))
    return "\n\n".join("\n".join(lines) for lines in groups if lines)


def _from(module: str, names: set[str]) -> str:
    ordered = sorted(names, key=_isort_key)
    line = f"from {module} import {', '.join(ordered)}"
    if len(line) <= WIDTH:
        return line
    inside = "".join(f"    {name},\n" for name in ordered)
    return f"from {module} import (\n{inside})"


def _isort_key(name: str) -> tuple[int, str]:
    """Constants, then classes, then the rest, as isort orders them."""
    if name.isupper():
        return (0, name)
    if name[:1].isupper():
        return (1, name)
    return (2, name)
