"""The flight configuration: its events built, its start, and the solve."""

import pytest

from engine.builders.code import CodeScope
from engine.builders.flight import (
    build_events,
    initial_solution,
    solve_flight,
)
from engine.specs.common import BuildError
from engine.specs.flight import FlightSpec
from tests.unit.flight_spec import MINIMAL_FLIGHT_SPEC


@pytest.fixture(autouse=True)
def sidecar(monkeypatch):
    monkeypatch.setenv("SIDECAR_MODE", "1")


@pytest.fixture(scope="module")
def environment():
    from rocketpy import Environment

    site = MINIMAL_FLIGHT_SPEC["environment"]
    return Environment(
        latitude=site["latitude"],
        longitude=site["longitude"],
        elevation=site["elevation"],
    )


def _rocket():
    """The Calisto of the existing fixture, built directly with RocketPy."""
    from rocketpy import Rocket, SolidMotor

    spec = MINIMAL_FLIGHT_SPEC["rocket"]
    motor_spec = dict(spec["motor"])
    motor_spec.pop("motor_kind")
    motor = SolidMotor(
        thrust_source=[
            list(point) for point in motor_spec.pop("thrust_source")
        ],
        **{k: v for k, v in motor_spec.items() if v is not None},
    )
    rocket = Rocket(
        radius=spec["radius"],
        mass=spec["mass"],
        inertia=spec["inertia"],
        power_off_drag=spec["power_off_drag"],
        power_on_drag=spec["power_on_drag"],
        center_of_mass_without_motor=spec["center_of_mass_without_motor"],
        coordinate_system_orientation=spec["coordinate_system_orientation"],
    )
    rocket.add_motor(motor, position=spec["motor_position"])
    nose = spec["nose"]
    rocket.add_nose(
        length=nose["length"], kind=nose["kind"], position=nose["position"]
    )
    fins = spec["fins"][0]
    rocket.add_trapezoidal_fins(
        n=fins["n"],
        root_chord=fins["root_chord"],
        tip_chord=fins["tip_chord"],
        span=fins["span"],
        position=fins["position"],
    )
    return rocket


def _flight_spec(**changes):
    values = {
        "rail_length": 5.2,
        "inclination": 85,
        "heading": 0,
        "terminate_on_apogee": True,
    }
    values.update(changes)
    return FlightSpec(**values)


def _event(**changes):
    values = {
        "id": "ev-1",
        "name": "Marker",
        "code": "def callback(context):\n    context.record(height=context.height_agl)\n",
    }
    values.update(changes)
    return values


def _solve(spec, environment):
    scope = CodeScope()
    events = build_events(spec, scope)
    return solve_flight(spec, _rocket(), environment, events), scope


def test_a_flight_without_events_matches_rocketpy(environment):
    from rocketpy import Flight

    spec = _flight_spec()
    flight, _ = _solve(spec, environment)
    direct = Flight(
        rocket=_rocket(),
        environment=environment,
        rail_length=5.2,
        inclination=85,
        heading=0,
        terminate_on_apogee=True,
    )
    assert flight.apogee == pytest.approx(direct.apogee, abs=1e-6)
    assert flight.apogee_time == pytest.approx(direct.apogee_time, abs=1e-9)


def test_the_solver_settings_reach_rocketpy(environment):
    spec = _flight_spec(
        ode_solver="RK45",
        rtol=1e-7,
        atol=1e-5,
        max_time_step=0.5,
        max_time=120,
        name="Night flight",
    )
    flight, _ = _solve(spec, environment)
    assert flight.name == "Night flight"
    assert flight.rtol == 1e-7 and flight.max_time_step == 0.5
    assert flight.max_time == 120


def test_no_largest_step_is_rocketpys_infinity(environment):
    flight, _ = _solve(_flight_spec(), environment)
    assert flight.max_time_step == float("inf")


def test_an_event_at_a_time_fires_once_and_records(environment):
    spec = _flight_spec(
        events=[
            _event(
                trigger={"kind": "time", "time": 2.0},
                trigger_only_once=True,
            )
        ]
    )
    flight, scope = _solve(spec, environment)
    event = scope.events.marker
    assert len(event.triggered_times) == 1
    assert event.triggered_times[0] >= 2.0
    assert "marker" in dir(flight.records)


def test_an_event_on_a_condition_uses_its_trigger(environment):
    code = (
        "def trigger(context):\n"
        "    return context.height_agl > 300\n\n"
        "def callback(context):\n"
        "    context.record(height=context.height_agl)\n"
    )
    spec = _flight_spec(
        events=[
            _event(
                code=code,
                trigger={"kind": "condition"},
                trigger_only_once=True,
            )
        ]
    )
    _, scope = _solve(spec, environment)
    (time,) = scope.events.marker.triggered_times
    assert time > 0


def test_an_exact_time_is_found_at_the_crossing(environment):
    code = (
        "def trigger(context):\n"
        "    return context.height_agl > 500\n\n"
        "def crossing(context):\n"
        "    return context.height_agl - 500\n\n"
        "def callback(context):\n"
        "    context.record(height=context.height_agl)\n"
    )
    spec = _flight_spec(
        events=[
            _event(
                code=code,
                trigger={"kind": "condition"},
                trigger_only_once=True,
                exact_time={"solver": "brentq", "target": 0.0},
            )
        ]
    )
    flight, scope = _solve(spec, environment)
    (time,) = scope.events.marker.triggered_times
    assert flight.altitude(time) == pytest.approx(500, abs=0.5)


def test_an_event_can_end_the_flight(environment):
    code = "def callback(context):\n    context.commands.terminate_flight()\n"
    spec = _flight_spec(
        events=[
            _event(
                code=code,
                trigger={"kind": "burnout"},
                trigger_only_once=True,
            )
        ]
    )
    flight, _ = _solve(spec, environment)
    assert flight.t_final < 10


def test_events_reach_each_other_by_code_name(environment):
    first = _event(
        id="ev-1",
        name="Coast phase",
        code="def callback(context):\n    context.commands.disable_event(events.ground_watch)\n",
        trigger={"kind": "burnout"},
        trigger_only_once=True,
    )
    second = _event(
        id="ev-2",
        name="Ground watch",
        trigger={"kind": "every_check"},
        sampling_rate=5,
    )
    spec = _flight_spec(events=[first, second])
    _, scope = _solve(spec, environment)
    assert "coast_phase" in scope.events and "ground_watch" in scope.events
    assert scope.events.ground_watch.disabled_times


def test_a_missing_callback_is_a_problem_on_the_event(environment):
    spec = _flight_spec(events=[_event(code="x = 1\n")])
    with pytest.raises(BuildError) as error:
        build_events(spec, CodeScope())
    (found,) = error.value.problems
    assert (found.stage, found.part, found.field) == (
        "flight",
        "ev-1",
        "code",
    )


def test_every_event_is_tried_so_all_problems_come_back(environment):
    spec = _flight_spec(
        events=[
            _event(id="ev-1", name="One", code="x = 1\n"),
            _event(id="ev-2", name="Two", code="def callback(:\n"),
        ]
    )
    with pytest.raises(BuildError) as error:
        build_events(spec, CodeScope())
    assert [p.part for p in error.value.problems] == ["ev-1", "ev-2"]


def test_an_error_in_the_code_during_the_flight_names_event_and_line(
    environment,
):
    code = "def callback(context):\n    x = 1\n    return x / 0\n"
    spec = _flight_spec(
        events=[_event(code=code, trigger={"kind": "time", "time": 1.0})]
    )
    with pytest.raises(BuildError) as error:
        _solve(spec, environment)
    (found,) = error.value.problems
    assert (found.stage, found.part, found.field) == (
        "flight",
        "ev-1",
        "code",
    )
    assert "Marker, line 3: ZeroDivisionError" in found.message


def test_a_flight_that_cannot_be_solved_is_a_problem_of_the_flight(
    environment, monkeypatch
):
    """Whatever RocketPy raises while solving comes back as one problem of
    the flight, in RocketPy's own words."""
    import rocketpy

    def refuses(**_):
        raise ValueError("The rocket never leaves the rail.")

    monkeypatch.setattr(rocketpy, "Flight", refuses)
    with pytest.raises(BuildError) as error:
        solve_flight(_flight_spec(), _rocket(), environment, [])
    (found,) = error.value.problems
    assert found.stage == "flight" and found.part is None
    assert found.message == (
        "The flight could not be solved: ValueError: The rocket never "
        "leaves the rail."
    )


def test_a_start_on_the_rail_gives_rocketpy_no_initial_solution(environment):
    assert initial_solution(_flight_spec().start, environment) is None


def test_a_given_state_becomes_rocketpys_initial_solution(environment):
    spec = _flight_spec(
        start={
            "kind": "state",
            "time": 0.0,
            "position": [10.0, 20.0, 1000.0],
            "velocity": [1.0, 2.0, 150.0],
            "attitude": {"inclination": 85, "heading": 0, "roll": 0},
            "rates": [0.0, 0.0, 0.1],
        },
        terminate_on_apogee=True,
    )
    solution = initial_solution(spec.start, environment)
    assert solution[:7] == [
        0.0,
        10.0,
        20.0,
        environment.elevation + 1000.0,
        1.0,
        2.0,
        150.0,
    ]
    assert sum(e * e for e in solution[7:11]) == pytest.approx(1.0)
    assert solution[11:] == [0.0, 0.0, 0.1]
    flight, _ = _solve(spec, environment)
    assert flight.apogee > environment.elevation + 1000.0


def test_a_given_state_with_the_rails_angles_is_the_rails_attitude(
    environment,
):
    """The same angles give the Euler parameters RocketPy starts a rail
    flight with (no rail buttons, so no starting roll)."""
    from rocketpy import Flight

    direct = Flight(
        rocket=_rocket(),
        environment=environment,
        rail_length=5.2,
        inclination=85,
        heading=30,
        terminate_on_apogee=True,
    )
    spec = _flight_spec(
        start={
            "kind": "state",
            "time": 0.0,
            "position": [0.0, 0.0, 0.0],
            "velocity": [0.0, 0.0, 0.0],
            "attitude": {"inclination": 85, "heading": 30, "roll": 0},
            "rates": [0.0, 0.0, 0.0],
        }
    )
    solution = initial_solution(spec.start, environment)
    assert solution[7:11] == pytest.approx(direct.initial_solution[7:11])
