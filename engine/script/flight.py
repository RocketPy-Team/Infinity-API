"""The flight spec as the code that builds the flight's events and solves the
``Flight`` (``engine.builders.flight``): each event kept in ``events`` by
its code name, as the user's code finds it, and the flight last.
"""

from __future__ import annotations

from engine.script.code import Piece, pasted
from engine.script.writer import (
    Call,
    Cell,
    Raw,
    comment,
    flat,
    given,
    keywords,
    statement,
    uses_math,
)
from engine.specs.common import code_name
from engine.specs.flight import FlightEventSpec, FlightSpec, StartFromState


def flight_pieces(spec: FlightSpec) -> list[Piece]:
    """The pieces of code of the flight's events, in the order they are
    pasted: for each event, its conditions before its own code."""
    pieces: list[Piece] = []
    for event in spec.events:
        pieces.extend(_event_pieces(event).values())
    return pieces


def _event_pieces(event: FlightEventSpec) -> dict[str, Piece]:
    found: dict[str, Piece] = {}
    for which in ("enable_on", "disable_on"):
        when = getattr(event, which)
        if when.kind == "code":
            found[which] = Piece(
                "flight",
                event.id,
                which,
                f"{event.name}, {which.replace('_', ' ')}",
                when.code,
                {"condition": True},
            )
    wanted = {"callback": True}
    if event.trigger.kind == "condition":
        wanted["trigger"] = True
    if event.exact_time is not None:
        wanted["crossing"] = True
        if event.exact_time.solver == "cubic_hermite":
            wanted["crossing_rate"] = True
    found["code"] = Piece(
        "flight", event.id, "code", event.name, event.code, wanted
    )
    return found


def write_flight(spec: FlightSpec, cell: Cell) -> None:
    """Add to ``cell`` the code of ``spec``'s events and the ``Flight`` of
    ``rocket`` in ``environment``, as ``flight``."""
    from rocketpy import Flight

    events = []
    if spec.events:
        cell.imports.add("types", "SimpleNamespace")
        cell.add("events = SimpleNamespace()")
    for event in spec.events:
        events.append(_event(event, cell))

    cell.imports.add("rocketpy", "Flight")
    values = {
        "rocket": Raw("rocket"),
        "environment": Raw("environment"),
        "rail_length": spec.rail_length,
        "inclination": spec.inclination,
        "heading": spec.heading,
        "initial_solution": _initial_solution(spec.start, cell),
        "terminate_on_apogee": spec.terminate_on_apogee,
        "max_time": spec.max_time,
        "max_time_step": (
            float("inf") if spec.max_time_step is None else spec.max_time_step
        ),
        "min_time_step": spec.min_time_step,
        "rtol": spec.rtol,
        "time_overshoot": spec.time_overshoot,
        "name": spec.name,
        "equations_of_motion": spec.equations_of_motion,
        "ode_solver": spec.ode_solver,
        "custom_events": [Raw(event) for event in events] or None,
    }
    if spec.atol is not None:
        values["atol"] = spec.atol
    kept = given(spec, start="initial_solution", events="custom_events")
    call = Call("Flight", [], keywords(Flight, values, kept))
    if uses_math(call):
        cell.imports.module("math")
    cell.add(statement(call, "flight"))


def _event(spec: FlightEventSpec, cell: Cell) -> str:
    """The event, kept in ``events``; how later code reaches it."""
    from rocketpy import Event

    cell.imports.add("rocketpy", "Event")
    pieces = _event_pieces(spec)
    key = code_name(spec.name)
    whens = {}
    for which in ("enable_on", "disable_on"):
        when = getattr(spec, which)
        if when.kind == "code":
            _paste(pieces[which], cell)
            alias = cell.names.fresh(f"{key}_{which}")
            cell.add(f"{alias} = condition")
            whens[which] = Raw(alias)
        elif when.kind == "never":
            whens[which] = None
        elif when.kind == "time":
            whens[which] = when.time
        else:
            whens[which] = when.kind
    _paste(pieces["code"], cell)

    kind = spec.trigger.kind
    if kind == "condition":
        trigger = Raw("trigger")
    elif kind == "time":
        trigger = spec.trigger.time
    elif kind == "every_check":
        trigger = None
    else:
        trigger = kind
    exact = spec.exact_time
    config = None
    if exact is not None:
        config = {"solver": exact.solver, "target": exact.target}
        if exact.solver == "cubic_hermite":
            config["derivative_function"] = Raw("crossing_rate")
    values = {
        "callback": Raw("callback"),
        "trigger": trigger,
        "sampling_rate": spec.sampling_rate,
        "memory": dict(spec.memory) or None,
        "outputs": list(spec.outputs) or None,
        "name": spec.name,
        "enabled": spec.enabled,
        "enable_on": whens["enable_on"],
        "disable_on": whens["disable_on"],
        "trigger_only_once": spec.trigger_only_once,
        "time_overshootable": spec.time_overshootable,
        "exact_time_function": Raw("crossing") if exact else None,
        "exact_time_config": config,
        "priority": spec.priority,
    }
    arguments = keywords(Event, values, given(spec))
    # The callback first, as RocketPy's own examples give it.
    call = Call(
        "Event",
        [Raw("callback")],
        [(name, value) for name, value in arguments if name != "callback"],
    )
    if uses_math(call):
        cell.imports.module("math")
    if key.isidentifier() and not _keyword(key):
        cell.add(statement(call, f"events.{key}"))
        return f"events.{key}"
    variable = cell.names.fresh(key)
    cell.add(
        statement(call, variable),
        f'setattr(events, "{key}", {variable})',
    )
    return variable


def _keyword(name: str) -> bool:
    import keyword

    return keyword.iskeyword(name)


def _paste(piece: Piece, cell: Cell) -> None:
    cell.define(comment(piece.label) + "\n" + pasted(piece))


def _initial_solution(start, cell: Cell):
    """RocketPy's ``initial_solution`` for a start from a given state: the
    altitude above sea level, and the attitude as Euler parameters, made
    from the rail's angles as RocketPy makes them (3-1-3 angles: roll,
    inclination - 90, -heading)."""
    if not isinstance(start, StartFromState):
        return None
    cell.imports.module("math")
    cell.imports.add("rocketpy.tools", "euler313_to_quaternions")
    attitude = cell.names.fresh("attitude")
    angles = start.attitude
    cell.add(
        comment(
            "Euler parameters of the attitude, from its 3-1-3 angles: the "
            "roll, the inclination less 90 degrees, and the heading "
            "negated"
        ),
        statement(
            Call(
                "euler313_to_quaternions",
                [
                    Raw(f"math.radians({flat(angles.roll)})"),
                    Raw(f"math.radians({flat(angles.inclination)} - 90)"),
                    Raw(f"math.radians({flat(-angles.heading)})"),
                ],
            ),
            attitude,
        ),
    )
    east, north, up = start.position
    return [
        start.time,
        east,
        north,
        Raw(f"environment.elevation + {flat(up)}"),
        *start.velocity,
        Raw(f"*{attitude}"),
        *start.rates,
    ]
