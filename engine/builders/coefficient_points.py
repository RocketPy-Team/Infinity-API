"""A coefficient's expression a person is typing, read at points for a plot
of it: at each point the request gives, the value of each of its variables.

The text is read by ``engine.builders.expressions``, as a coefficient of a
rocket is, never run as code; no RocketPy is needed. What cannot be read is
a problem on the request's ``text``, in the evaluator's own words. So is a
point with no finite value: such points are left out of the rows, and the
first of them is named, as ``engine.builders.expression_points`` does.
"""

from __future__ import annotations

from typing import Optional

from engine.builders.expressions import (
    ExpressionValueError,
    coefficient_function,
    coefficient_problems,
)
from engine.results.rocket import CoefficientPoints, CoefficientPointsRequest
from engine.specs.common import problem

# What the messages call the text.
NAME = "The expression"


def coefficient_points(request: CoefficientPointsRequest) -> CoefficientPoints:
    """The rows of ``request``'s expression at its points, each the point
    followed by the value, and the variables the expression uses. A
    variable it uses that the points do not give is taken as 0."""
    problems = coefficient_problems(request.text, request.controls, NAME)
    if problems:
        return CoefficientPoints(
            message="The expression could not be read",
            problems=[problem("rocket", problems[0], field="text")],
        )
    function = coefficient_function(request.text, request.controls, NAME)
    used = list(function.variables)
    given = {name: k for k, name in enumerate(request.variables)}
    rows: list[list[float]] = []
    first: Optional[ExpressionValueError] = None
    missing = 0
    for point in request.points:
        values = [
            float(point[given[name]]) if name in given else 0.0
            for name in used
        ]
        try:
            value = function.value(*values)
        except ExpressionValueError as error:
            first = first or error
            missing += 1
            continue
        rows.append([*(float(v) for v in point), value])
    if first is None:
        return CoefficientPoints(rows=rows, used=used)
    said = str(first).rstrip(".")
    total = missing + len(rows)
    if not rows:
        others = (
            f", nor at any of the other {total - 1} points"
            if total > 1
            else ""
        )
        return CoefficientPoints(
            message="The expression has no value",
            used=used,
            problems=[problem("rocket", f"{said}{others}.", field="text")],
        )
    left = (
        "That point is left out."
        if missing == 1
        else f"That point and {missing - 1} other"
        f"{'s' if missing > 2 else ''} of the {total} are left out."
    )
    return CoefficientPoints(
        rows=rows,
        used=used,
        problems=[
            problem(
                "rocket", f"{said}. {left}", field="text", severity="warning"
            )
        ],
    )
