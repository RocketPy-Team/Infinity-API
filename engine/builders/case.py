"""A flight case into RocketPy objects, and solved.

The four specs of a case are built in order (environment, motor, rocket,
events) and then the flight is solved. Every stage that can be built is
built, so the problems of all of them come back together: a person fixing a
rocket should not learn of a problem in the flight's events only after fixing
the fins.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from engine.builders.code import CodeScope
from engine.specs.case import FlightCase
from engine.specs.common import BuildError, Problem


@dataclass
class BuiltCase:
    """The RocketPy objects of a case. ``flight`` is ``None`` when the case
    was only checked."""

    environment: object
    motor: object
    rocket: object
    events: list = field(default_factory=list)
    scope: Optional[CodeScope] = None
    flight: Optional[object] = None


def build_case(case: FlightCase, *, solve: bool = True) -> BuiltCase:
    """Build ``case`` and, unless ``solve`` is false, solve its flight.

    Raises :class:`engine.specs.common.BuildError` with every problem found.
    """
    from engine.builders.environment import build_environment
    from engine.builders.flight import build_events, solve_flight
    from engine.builders.motor import build_motor
    from engine.builders.rocket import build_rocket

    scope = CodeScope()
    problems: list[Problem] = []

    def attempt(build, *args):
        try:
            return build(*args)
        except BuildError as error:
            problems.extend(error.problems)
            return None

    environment = attempt(build_environment, case.environment)
    motor = attempt(build_motor, case.motor)
    # A rocket needs its motor: without one there is nothing to add the parts
    # to that would mean anything, so its problems wait for the motor's.
    rocket = (
        attempt(build_rocket, case.rocket, motor, scope)
        if motor is not None
        else None
    )
    events = attempt(build_events, case.flight, scope)
    if problems:
        raise BuildError(problems)

    built = BuiltCase(
        environment=environment,
        motor=motor,
        rocket=rocket,
        events=events,
        scope=scope,
    )
    if solve:
        built.flight = solve_flight(case.flight, rocket, environment, events)
    return built


def check_case(case: FlightCase) -> list[Problem]:
    """The problems that stop ``case`` from being built, without solving it.
    An empty list means it can be flown."""
    try:
        build_case(case, solve=False)
    except BuildError as error:
        return error.problems
    return []
