"""The flight configuration into RocketPy's ``Flight`` and its events.

Building the events and solving the flight are two steps, so a case can be
checked (everything built, nothing solved) without paying for the solve.
"""

from __future__ import annotations

import math
from typing import Optional

from engine.builders.code import CodeScope, UserCodeError, when_argument
from engine.specs.common import BuildError, code_name, problem
from engine.specs.flight import FlightEventSpec, FlightSpec, StartFromState


def _event(spec: FlightEventSpec, scope: CodeScope):
    """One flight event as RocketPy's ``Event``."""
    from rocketpy import Event

    trigger_kind = spec.trigger.kind
    exact = spec.exact_time
    wanted = {"callback": True}
    if trigger_kind == "condition":
        wanted["trigger"] = True
    if exact is not None:
        wanted["crossing"] = True
        if exact.solver == "cubic_hermite":
            wanted["crossing_rate"] = True
    functions = scope.functions(
        spec.code, wanted, stage="flight", part=spec.id, label=spec.name
    )

    if trigger_kind == "condition":
        trigger = functions["trigger"]
    elif trigger_kind == "time":
        trigger = spec.trigger.time
    elif trigger_kind == "every_check":
        trigger = None
    else:  # "apogee" and "burnout" are RocketPy's own names
        trigger = trigger_kind

    exact_time_config = None
    if exact is not None:
        exact_time_config = {"solver": exact.solver, "target": exact.target}
        if exact.solver == "cubic_hermite":
            exact_time_config["derivative_function"] = functions[
                "crossing_rate"
            ]

    def when(which):
        return when_argument(
            getattr(spec, which),
            scope,
            stage="flight",
            part=spec.id,
            label=f"{spec.name}, {which.replace('_', ' ')}",
            field=which,
        )

    try:
        return Event(
            functions["callback"],
            trigger=trigger,
            sampling_rate=spec.sampling_rate,
            memory=dict(spec.memory) or None,
            outputs=list(spec.outputs) or None,
            name=spec.name,
            enabled=spec.enabled,
            enable_on=when("enable_on"),
            disable_on=when("disable_on"),
            trigger_only_once=spec.trigger_only_once,
            time_overshootable=spec.time_overshootable,
            exact_time_function=functions.get("crossing"),
            exact_time_config=exact_time_config,
            priority=spec.priority,
        )
    except (ValueError, TypeError) as error:
        raise BuildError(
            [problem("flight", f"{spec.name}: {error}", part=spec.id)]
        ) from error


def build_events(spec: FlightSpec, scope: CodeScope) -> list:
    """The flight's events, each registered in ``scope.events`` under its
    code name. Every event is tried, so all their problems come back at
    once."""
    events, problems = [], []
    for event_spec in spec.events:
        try:
            event = _event(event_spec, scope)
        except BuildError as error:
            problems.extend(error.problems)
            continue
        scope.events._add(  # pylint: disable=protected-access
            code_name(event_spec.name), event
        )
        events.append(event)
    if problems:
        raise BuildError(problems)
    return events


def initial_solution(start, environment) -> Optional[list[float]]:
    """RocketPy's ``initial_solution`` for a start from a given state, or
    ``None`` for a start on the rail.

    The spec keeps the position from the launch point and the attitude as the
    rail's angles. RocketPy wants the altitude above sea level and Euler
    parameters, which it makes from the rail's inclination and heading the
    same way (3-1-3 angles: roll, inclination - 90, -heading).
    """
    if not isinstance(start, StartFromState):
        return None
    from rocketpy.tools import euler313_to_quaternions

    east, north, up = start.position
    attitude = start.attitude
    e0, e1, e2, e3 = euler313_to_quaternions(
        math.radians(attitude.roll),
        math.radians(attitude.inclination - 90),
        math.radians(-attitude.heading),
    )
    return [
        start.time,
        east,
        north,
        environment.elevation + up,
        *start.velocity,
        e0,
        e1,
        e2,
        e3,
        *start.rates,
    ]


def solve_flight(spec: FlightSpec, rocket, environment, events: list):
    """Solve the flight: RocketPy's ``Flight`` integrates when it is built.

    An error raised by the user's code during the flight comes back as a
    problem on the part it belongs to. Any other failure of the solve is a
    problem of the flight, with RocketPy's own words: a rocket that cannot fly
    is the user's to fix, not a fault of the engine.
    """
    from rocketpy import Flight

    arguments = {
        "rocket": rocket,
        "environment": environment,
        "rail_length": spec.rail_length,
        "inclination": spec.inclination,
        "heading": spec.heading,
        "initial_solution": initial_solution(spec.start, environment),
        "terminate_on_apogee": spec.terminate_on_apogee,
        "max_time": spec.max_time,
        "max_time_step": (
            math.inf if spec.max_time_step is None else spec.max_time_step
        ),
        "min_time_step": spec.min_time_step,
        "rtol": spec.rtol,
        "time_overshoot": spec.time_overshoot,
        "name": spec.name,
        "equations_of_motion": spec.equations_of_motion,
        "ode_solver": spec.ode_solver,
        "custom_events": list(events) or None,
    }
    if spec.atol is not None:
        arguments["atol"] = spec.atol
    try:
        return Flight(**arguments)
    except UserCodeError as error:
        raise BuildError([error.to_problem()]) from error
    except Exception as error:  # noqa: BLE001 - see the docstring
        cause = error.__cause__ or error.__context__
        while cause is not None:  # RocketPy may wrap the user's error
            if isinstance(cause, UserCodeError):
                raise BuildError([cause.to_problem()]) from error
            cause = cause.__cause__ or cause.__context__
        raise BuildError(
            [
                problem(
                    "flight",
                    "The flight could not be solved: "
                    f"{type(error).__name__}: {error}",
                )
            ]
        ) from error
