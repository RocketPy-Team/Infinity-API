"""An expression a person is typing, read at points for a small plot of it:
an expression of the time at evenly spaced times, one of the Mach number
at evenly spaced Mach numbers, or one of the temperature and the pressure
at every temperature at every pressure.

The text is read by ``engine.builders.expressions``, as a tank's formula
is, never run as code; no RocketPy is needed. What cannot be read is a
problem on the request's ``text``, in the evaluator's own words. So is a
point with no finite value: such points are left out of the rows, and the
first of them is named.
"""

from __future__ import annotations

from typing import Optional

import numpy as np

from engine.builders.expressions import (
    OF_MACH,
    OF_STATE,
    OF_TIME,
    ExpressionValueError,
    expression_function,
    expression_problems,
)
from engine.results.motor import ExpressionPoints, ExpressionPointsRequest
from engine.specs.common import problem

# What the messages call the text.
NAME = "The expression"


_VARIABLES = {"time": OF_TIME, "state": OF_STATE, "mach": OF_MACH}


def expression_points(request: ExpressionPointsRequest) -> ExpressionPoints:
    """The rows of ``request``'s expression at its points: (t, value) for
    an expression of the time, (M, value) for one of the Mach number,
    (T, p, value) for one of the state, every temperature at each pressure
    in turn."""
    variables = _VARIABLES[request.of]
    problems = expression_problems(request.text, variables, NAME)
    if problems:
        return ExpressionPoints(
            message="The expression could not be read",
            problems=[problem("motor", problems[0], field="text")],
        )
    function = expression_function(request.text, variables, NAME)
    rows: list[list[float]] = []
    first: Optional[ExpressionValueError] = None
    missing = 0
    for point in _points(request):
        try:
            value = function.value(*point)
        except ExpressionValueError as error:
            first = first or error
            missing += 1
            continue
        rows.append([*point, value])
    if first is None:
        return ExpressionPoints(rows=rows)
    said = str(first).rstrip(".")
    total = missing + len(rows)
    if not rows:
        others = (
            f", nor at any of the other {total - 1} points"
            if total > 1
            else ""
        )
        return ExpressionPoints(
            message="The expression has no value",
            problems=[problem("motor", f"{said}{others}.", field="text")],
        )
    left = (
        "That point is left out."
        if missing == 1
        else f"That point and {missing - 1} other"
        f"{'s' if missing > 2 else ''} of the {total} are left out."
    )
    return ExpressionPoints(
        rows=rows,
        problems=[
            problem(
                "motor", f"{said}. {left}", field="text", severity="warning"
            )
        ],
    )


def _points(request: ExpressionPointsRequest) -> list[tuple[float, ...]]:
    """Where the expression is read, in the order of the rows."""
    if request.of != "state":
        times = np.linspace(request.start, request.end, request.points)
        return [(float(t),) for t in times]
    return [
        (float(temperature), float(pressure))
        for pressure in request.pressures
        for temperature in request.temperatures
    ]
