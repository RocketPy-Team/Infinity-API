"""What the Flight page shows of a flight configuration on the pad, against
the Calisto flown with RocketPy's own calls. Only the rail phase is flown
by the profile."""

import copy
import math

import numpy as np
import pytest

from engine.builders.flight import initial_solution
from engine.results import flight as profiles
from engine.results.flight import FlightProfileRequest, flight_profile
from engine.specs.common import BuildError
from engine.specs.flight import FlightSpec
from tests.unit.test_builders.test_motor import GENERIC
from tests.unit.test_specs.calisto import CALISTO_CASE

# A start from a given state 100 m up and moving: past the rail's end.
IN_FREE_FLIGHT = {
    "kind": "state",
    "time": 1.0,
    "position": [0.0, 10.0, 100.0],
    "velocity": [0.0, 5.0, 100.0],
    "attitude": {"inclination": 85, "heading": 0, "roll": 0},
    "rates": [0.0, 0.0, 0.0],
}
# A start from a given state 1 m along the rail, already moving.
ON_THE_RAIL = {
    **IN_FREE_FLIGHT,
    "time": 0.0,
    "position": [0.0, 0.0871557, 0.9961947],
    "velocity": [0.0, 0.4357787, 4.9809735],
}


def _case(**changes) -> dict:
    """The Calisto's case with some of its specs changed: each change is
    merged into that spec, ``None`` leaves the spec out."""
    case = copy.deepcopy(CALISTO_CASE)
    for name, change in changes.items():
        if change is None:
            case.pop(name)
        else:
            case[name] = {**case[name], **change}
    return case


def _profile(**changes):
    request = FlightProfileRequest(**_case(**changes))
    return flight_profile(
        request.flight, request.rocket, request.motor, request.environment
    )


def _without_buttons() -> dict:
    parts = CALISTO_CASE["rocket"]["parts"]
    return {"parts": [p for p in parts if p["kind"] != "rail_buttons"]}


def _messages(profile) -> list[str]:
    return [p.message for p in profile.problems]


@pytest.fixture(scope="module")
def calisto():
    return _profile()


def test_the_calisto_leaves_the_rail_where_rocketpy_says(calisto, flight):
    rail, exit_ = calisto.rail, calisto.rail_exit
    assert calisto.problems == []
    assert (calisto.start, calisto.rail_phase, calisto.exact) == (
        "rail",
        True,
        True,
    )
    assert calisto.environment_assumed is False
    assert (rail.length, rail.inclination, rail.heading) == (5.2, 85, 0)
    assert rail.has_rail_buttons is True
    assert rail.upper_button_travel == flight.effective_1rl
    assert rail.lower_button_travel == flight.effective_2rl
    assert rail.upper_button_travel == pytest.approx(5.2 - 1.3368)
    assert rail.nozzle_to_upper_button == pytest.approx(0.0818 + 1.255)
    assert rail.nozzle_to_lower_button == pytest.approx(-0.618 + 1.255)
    assert rail.initial_roll == pytest.approx(math.degrees(flight.phi_init))
    assert rail.initial_roll == pytest.approx(45)
    # RocketPy's own rail exit, as the whole flight has it.
    assert exit_.time == pytest.approx(flight.out_of_rail_time, rel=1e-9)
    assert exit_.velocity == pytest.approx(
        flight.out_of_rail_velocity, rel=1e-9
    )
    assert exit_.stability_margin == pytest.approx(
        flight.out_of_rail_stability_margin, rel=1e-9
    )
    assert exit_.travel == pytest.approx(flight.effective_1rl, abs=1e-3)
    # About 0.27 s and 28.6 m/s off a 5.2 m rail.
    assert exit_.time == pytest.approx(0.2708, abs=1e-4)
    assert exit_.velocity == pytest.approx(28.55, abs=0.01)
    assert exit_.thrust == 2200


def test_the_calisto_at_launch(calisto, flight):
    launch = calisto.launch
    rocket = flight.rocket
    gravity = flight.env.gravity(1400)
    assert launch.mass == pytest.approx(rocket.total_mass(0))
    assert launch.gravity == pytest.approx(gravity)
    assert launch.weight == pytest.approx(rocket.total_mass(0) * gravity)
    assert launch.weight_along_rail == pytest.approx(
        launch.weight * math.sin(math.radians(85))
    )
    assert (
        launch.thrust_at_ignition,
        launch.average_thrust,
        launch.max_thrust,
    ) == (2200, 2200, 2200)
    assert launch.thrust_to_weight == pytest.approx(2200 / launch.weight)
    assert launch.thrust_to_weight == pytest.approx(11.70, abs=0.01)
    assert launch.static_margin == pytest.approx(rocket.static_margin(0))


def test_the_curves_run_from_the_start_to_the_rail_exit(calisto):
    curves, exit_ = calisto.curves, calisto.rail_exit
    assert len(curves.time) == 200
    for values in (
        curves.travel,
        curves.velocity,
        curves.acceleration,
        curves.thrust,
    ):
        assert len(values) == 200
    assert (curves.time[0], curves.travel[0], curves.velocity[0]) == (0, 0, 0)
    assert curves.time[-1] == exit_.time
    assert curves.travel[-1] == exit_.travel
    assert curves.velocity[-1] == exit_.velocity
    assert curves.acceleration[-1] == exit_.acceleration
    assert np.all(np.diff(curves.travel) > 0)
    # Nearly constant: 2200 N on about 19 kg, less gravity along the rail.
    assert curves.acceleration[0] == pytest.approx(104.8, abs=0.1)


def test_without_rail_buttons_the_rocket_travels_the_whole_rail(
    build_calisto, fly_calisto
):
    environment, rocket = build_calisto(rail_buttons=False)
    flight = fly_calisto(environment, rocket)
    profile = _profile(rocket=_without_buttons())
    rail = profile.rail
    assert rail.has_rail_buttons is False
    assert rail.upper_button_travel == flight.effective_1rl == 5.2
    assert rail.lower_button_travel == flight.effective_2rl == 5.2
    assert (rail.nozzle_to_upper_button, rail.nozzle_to_lower_button) == (
        None,
        None,
    )
    assert rail.initial_roll == 0
    assert profile.rail_exit.time == pytest.approx(
        flight.out_of_rail_time, rel=1e-9
    )


def test_a_rocket_measured_from_the_nose_turns_the_other_way_on_the_rail():
    parts = copy.deepcopy(CALISTO_CASE["rocket"]["parts"])
    for part in parts:
        for name in (
            "position",
            "upper_button_position",
            "lower_button_position",
        ):
            if name in part:
                part[name] = 1.278 - part[name]
    flipped = {
        "coordinate_system_orientation": "nose_to_tail",
        "motor_position": 1.278 + 1.255,
        "center_of_mass_without_motor": 1.278,
        "parts": parts,
    }
    profile = _profile(rocket=flipped)
    # RocketPy turns it by 360 degrees less the angular position.
    assert profile.rail.initial_roll == pytest.approx(315)
    assert profile.rail.upper_button_travel == pytest.approx(5.2 - 1.3368)
    assert profile.rail_exit.time == pytest.approx(0.2708, abs=1e-4)


def test_a_rail_shorter_than_the_nozzle_to_the_upper_button():
    profile = _profile(flight={"rail_length": 1.2})
    assert profile.rail.upper_button_travel == pytest.approx(1.2 - 1.3368)
    assert (profile.rail_exit, profile.curves, profile.exact) == (
        None,
        None,
        False,
    )
    (found,) = profile.problems
    assert (found.stage, found.field, found.severity) == (
        "flight",
        "rail_length",
        "error",
    )
    assert found.message == (
        "The rail is 1.2 m long, no longer than the 1.34 m from the nozzle "
        "exit to the upper rail button, so the rocket would be off the rail "
        "before it moves: make the rail longer than 1.34 m."
    )


def test_a_start_in_free_flight_has_no_rail_phase(build_calisto, fly_calisto):
    profile = _profile(flight={"start": IN_FREE_FLIGHT})
    assert (profile.start, profile.rail_phase, profile.exact) == (
        "free_flight",
        False,
        False,
    )
    assert (profile.rail_exit, profile.curves) == (None, None)
    assert profile.rail.upper_button_travel == pytest.approx(3.8632)
    assert profile.rail.initial_roll is None
    assert profile.problems == []
    # RocketPy starts it off the rail: its rail exit is the start.
    environment, rocket = build_calisto()
    start = FlightSpec(rail_length=5.2, start=IN_FREE_FLIGHT).start
    flight = fly_calisto(
        environment,
        rocket,
        initial_solution=initial_solution(start, environment),
        max_time=1.01,
    )
    assert flight.out_of_rail_time == 1.0
    assert len(flight.out_of_rail_state) == 13


def test_a_start_from_a_state_on_the_rail():
    profile = _profile(flight={"start": ON_THE_RAIL})
    assert (profile.start, profile.rail_phase, profile.exact) == (
        "rail",
        True,
        True,
    )
    assert profile.rail.initial_roll is None
    assert profile.curves.travel[0] == pytest.approx(1.0, abs=1e-6)
    assert profile.curves.velocity[0] == pytest.approx(5.0, abs=1e-6)
    assert profile.rail_exit.time < _profile().rail_exit.time


def test_a_motor_too_weak_to_lift_off():
    profile = _profile(motor={"thrust_source": [[0, 100], [3.9, 100]]})
    assert (profile.rail_exit, profile.curves, profile.exact) == (
        None,
        None,
        False,
    )
    (found,) = profile.problems
    assert (found.stage, found.field, found.severity) == (
        "flight",
        None,
        "error",
    )
    assert found.message == (
        "The motor's thrust never lifts the rocket off the rail: its "
        "largest thrust, 100 N, is not more than the rocket's weight along "
        "the rail, 187 N at ignition. Use a stronger motor or a lighter "
        "rocket."
    )


def test_a_slow_rail_exit_is_a_warning():
    profile = _profile(motor={"thrust_source": [[0, 400], [3.9, 400]]})
    assert profile.exact is True
    assert profile.rail_exit.velocity == pytest.approx(9.44, abs=0.01)
    (found,) = profile.problems
    assert (found.field, found.severity) == ("rail_length", "warning")
    assert found.message == (
        "The rocket leaves the rail at 9.4 m/s. A rule of thumb asks for "
        "about 15 m/s or more, so that the air flows fast enough over the "
        "fins to keep the rocket straight: a longer rail, a stronger motor "
        "or a lighter rocket gives more."
    )


def test_a_rocket_still_on_the_rail_at_burnout():
    profile = _profile(
        motor={"thrust_source": [[0, 300], [0.5, 300]], "burn_time": 0.5}
    )
    # RocketPy keeps it sliding, and it leaves in the end.
    assert profile.rail_exit.time > 0.5
    assert profile.rail_exit.thrust == 0
    burnout, slow = profile.problems
    assert (burnout.field, burnout.severity) == ("rail_length", "error")
    assert burnout.message.startswith(
        "The rocket is still on the rail when its motor burns out at 0.50 s"
    )
    assert slow.severity == "warning"


def test_the_rail_phase_stops_at_the_flights_maximum_time():
    profile = _profile(flight={"max_time": 0.1})
    assert profile.rail_exit is None
    (found,) = profile.problems
    assert (found.field, found.severity) == ("max_time", "error")
    assert found.message.startswith(
        "The rocket does not leave the rail within the flight's maximum "
        "time, 0.1 s:"
    )


def test_the_rail_phase_stops_some_time_after_burnout():
    """A rocket barely moving at burnout slides on at that speed in
    RocketPy, and would leave the rail after about 34 s: with steps of at
    most 1 s it is flown to the first step past 30 s after burnout."""
    profile = _profile(
        motor={"thrust_source": [[0, 192], [0.1, 192]], "burn_time": 0.1},
        flight={"max_time_step": 1.0},
    )
    assert profile.rail_exit is None
    (found,) = profile.problems
    assert (found.field, found.severity) == (None, "error")
    assert found.message.startswith(
        "The rocket does not leave the rail within 30 s of burnout:"
    )


def test_the_rail_phase_is_cut_when_rocketpy_takes_too_long(monkeypatch):
    monkeypatch.setattr(profiles, "RAIL_WALL_TIME", 0.0)
    profile = _profile()
    assert (profile.rail_exit, profile.curves, profile.exact) == (
        None,
        None,
        False,
    )
    (found,) = profile.problems
    assert found.message == (
        "RocketPy took more than 0 s to fly the rail phase, so it was "
        "stopped before the rocket left the rail: the rail exit is not "
        "known."
    )


def test_the_solid_propulsion_equations_with_a_motor_that_is_not_solid():
    case = _case(flight={"equations_of_motion": "solid_propulsion"})
    case["motor"] = copy.deepcopy(GENERIC)
    request = FlightProfileRequest(**case)
    profile = flight_profile(
        request.flight, request.rocket, request.motor, request.environment
    )
    assert profile.exact is True
    (found,) = profile.problems
    assert (found.field, found.severity) == ("equations_of_motion", "error")
    assert found.message == (
        "The solid propulsion equations of motion hold only for a solid "
        "motor, and this is a generic motor: choose the standard equations."
    )
    # Its thrust curve starts at 0 N.
    launch = profile.launch
    assert launch.thrust_at_ignition == 0
    assert launch.max_thrust == 1200
    assert launch.thrust_to_weight == pytest.approx(
        launch.average_thrust / launch.weight
    )


def test_events_and_parachutes_do_not_act_on_the_rail(monkeypatch):
    monkeypatch.setenv("SIDECAR_MODE", "1")
    failing = "def trigger(context):\n    raise RuntimeError('no')\n"
    parts = copy.deepcopy(CALISTO_CASE["rocket"]["parts"])
    for part in parts:
        if part["kind"] == "parachute":
            part["trigger"] = {"kind": "code", "code": failing}
    event = {
        "id": "stop",
        "name": "Stop",
        "code": "def callback(context):\n    raise RuntimeError('no')\n",
    }
    profile = _profile(
        rocket={"parts": parts}, flight={"events": [event], "max_time": 600}
    )
    assert profile.problems == []
    assert profile.rail_exit == _profile().rail_exit


def test_without_an_environment_the_pad_is_at_sea_level():
    profile = _profile(environment=None)
    assert profile.environment_assumed is True
    assert profile.launch.gravity == 9.80665
    assert profile.launch.weight == pytest.approx(
        profile.launch.mass * 9.80665
    )
    assert profile.rail_exit.time == pytest.approx(0.2710, abs=1e-4)


def _windy(wind_u, wind_v=0.0, **flight) -> dict:
    """Changes for the Calisto in a custom atmosphere with this wind,
    towards the east and the north in m/s."""
    atmosphere = {"kind": "custom", "wind_u": wind_u, "wind_v": wind_v}
    return {"environment": {"atmosphere": atmosphere}, "flight": flight}


@pytest.mark.parametrize("wind_u, wind_v", [(5.0, 0.0), (3.0, -4.0)])
def test_the_wind_at_the_pad_is_rocketpys(wind_u, wind_v, build_calisto):
    environment, _ = build_calisto()
    environment.set_atmospheric_model(
        type="custom_atmosphere", wind_u=wind_u, wind_v=wind_v
    )
    wind = _profile(**_windy(wind_u, wind_v)).wind
    assert wind.speed == pytest.approx(environment.wind_speed(1400))
    assert wind.direction == pytest.approx(environment.wind_direction(1400))
    assert wind.heading == pytest.approx(environment.wind_heading(1400))
    assert (wind.east, wind.north) == (wind_u, wind_v)


def test_a_wind_from_the_west():
    wind = _profile(**_windy(5.0)).wind
    assert (wind.speed, wind.direction, wind.heading) == (5, 270, 90)
    assert (wind.east, wind.north) == (5, 0)


def test_a_calm_has_no_direction(calisto):
    assert calisto.wind.speed == 0
    assert (calisto.wind.direction, calisto.wind.heading) == (None, None)
    assert (calisto.rail_exit.wind_along, calisto.rail_exit.wind_across) == (
        0,
        0,
    )
    assert calisto.rail_exit.angle_of_attack == 0


def test_a_wind_from_the_west_on_a_rail_leaning_east():
    exit_ = _profile(**_windy(5.0, heading=90)).rail_exit
    # A tailwind, from straight behind.
    assert exit_.wind_along == pytest.approx(5)
    assert exit_.wind_across == pytest.approx(0, abs=1e-12)


def test_a_wind_from_the_west_on_a_rail_leaning_north():
    exit_ = _profile(**_windy(5.0, heading=0)).rail_exit
    # From the left, looking north.
    assert exit_.wind_along == pytest.approx(0, abs=1e-12)
    assert exit_.wind_across == pytest.approx(5)
    # A headwind from the north, and a wind from the right.
    exit_ = _profile(**_windy(1.0, -3.0, heading=0)).rail_exit
    assert (exit_.wind_along, exit_.wind_across) == pytest.approx((-3, 1))
    exit_ = _profile(**_windy(-2.0, heading=0)).rail_exit
    assert exit_.wind_across == pytest.approx(-2)


def test_the_angle_of_attack_at_the_rail_exit_is_rocketpys(
    build_calisto, fly_calisto
):
    environment, rocket = build_calisto()
    environment.set_atmospheric_model(
        type="custom_atmosphere", wind_u=5.0, wind_v=2.0
    )
    # Both with the same maximum time, so with the same solver steps.
    flight = fly_calisto(environment, rocket, max_time=1.0)
    exit_ = _profile(**_windy(5.0, 2.0, max_time=1.0)).rail_exit
    assert exit_.time == pytest.approx(flight.out_of_rail_time, rel=1e-9)
    assert exit_.angle_of_attack == pytest.approx(
        flight.angle_of_attack(flight.out_of_rail_time), rel=1e-9
    )
    # The air across the rail over the air along it. The rail leans north,
    # 85 degrees up: the wind towards the north is mostly across it.
    up = math.radians(85)
    across = math.hypot(exit_.wind_across, exit_.wind_along * math.sin(up))
    along = exit_.velocity - exit_.wind_along * math.cos(up)
    assert exit_.angle_of_attack == pytest.approx(
        math.degrees(math.atan2(across, along)), rel=1e-6
    )


def test_the_exit_speed_against_the_rail_length(calisto):
    rows = np.array(calisto.exit_against_rail_length)
    assert rows.shape == (25, 2)
    distance = calisto.rail.nozzle_to_upper_button
    assert rows[0, 0] == pytest.approx(distance + 0.01)
    assert rows[-1, 0] == pytest.approx(10.4)
    assert np.all(np.diff(rows[:, 0]) > 0)
    assert np.all(np.diff(rows[:, 1]) > 0)
    # Off the flight's own rail, as RocketPy has it.
    assert np.interp(5.2, rows[:, 0], rows[:, 1]) == pytest.approx(
        calisto.rail_exit.velocity, rel=0.005
    )


@pytest.mark.parametrize("index", [3, 23])
def test_the_exit_speed_against_the_rail_length_is_rocketpys(calisto, index):
    """Each speed is what RocketPy's own flight on a rail of that length
    leaves it at."""
    length, speed = calisto.exit_against_rail_length[index]
    flown = _profile(flight={"rail_length": length}).rail_exit
    assert speed == pytest.approx(flown.velocity, rel=0.005)


def test_a_rail_too_short_still_has_the_exit_speed_against_the_length():
    profile = _profile(flight={"rail_length": 1.2})
    assert profile.speed_against_travel is None
    rows = profile.exit_against_rail_length
    assert len(rows) == 25
    assert rows[-1][0] == 10


def test_the_speed_against_the_travel(calisto):
    rows = np.array(calisto.speed_against_travel)
    exit_, curves = calisto.rail_exit, calisto.curves
    assert rows.shape == (100, 2)
    assert list(rows[0]) == [0, 0]
    assert list(rows[-1]) == [exit_.travel, exit_.velocity]
    assert np.allclose(np.diff(rows[:, 0]), exit_.travel / 99)
    assert np.all(np.diff(rows[:, 1]) > 0)
    # The same rail phase as the curves against time.
    assert rows[50, 1] == pytest.approx(
        np.interp(rows[50, 0], curves.travel, curves.velocity), rel=1e-3
    )


def test_the_relative_wind_up_the_atmosphere():
    table = [[0, 0.0], [21400, 20.0]]
    profile = _profile(**_windy(table, heading=90))
    rows = np.array(profile.wind_profile)
    assert rows.shape == (60, 3)
    assert (rows[0, 0], rows[-1, 0]) == (1400, 13400)
    # Towards the east, up a rail leaning east: a tailwind growing with
    # height, nothing across.
    assert rows[:, 1] == pytest.approx(rows[:, 0] / 21400 * 20)
    assert np.allclose(rows[:, 2], 0, atol=1e-12)
    top = 1400 + 5.2 * math.sin(math.radians(85))
    assert profile.rail_exit.wind_along == pytest.approx(top / 21400 * 20)


def test_the_relative_wind_stops_at_the_top_of_the_environment():
    profile = _profile(environment={"max_expected_height": 5000})
    assert profile.wind_profile[-1][0] == 5000


def test_the_rocket_outline_on_the_rail(calisto, flight):
    outline = calisto.rocket_outline
    rocket = flight.rocket
    assert outline.length == pytest.approx(rocket.length) == 2.533
    assert outline.radius == 0.0635
    assert outline.nozzle_from_nose == pytest.approx(1.278 + 1.255)
    assert outline.upper_button_from_nose == pytest.approx(1.278 - 0.0818)
    assert outline.lower_button_from_nose == pytest.approx(1.278 + 0.618)
    assert outline.center_of_mass_from_nose == pytest.approx(
        1.278 - rocket.center_of_mass(0)
    )
    # The upper button is that far from the nozzle exit.
    assert outline.nozzle_from_nose - outline.upper_button_from_nose == (
        pytest.approx(calisto.rail.nozzle_to_upper_button)
    )


def test_the_rocket_outline_is_the_same_measured_from_the_nose(calisto):
    parts = copy.deepcopy(CALISTO_CASE["rocket"]["parts"])
    for part in parts:
        for name in (
            "position",
            "upper_button_position",
            "lower_button_position",
        ):
            if name in part:
                part[name] = 1.278 - part[name]
    flipped = {
        "coordinate_system_orientation": "nose_to_tail",
        "motor_position": 1.278 + 1.255,
        "center_of_mass_without_motor": 1.278,
        "parts": parts,
    }
    outline = _profile(rocket=flipped).rocket_outline
    assert outline.model_dump() == pytest.approx(
        calisto.rocket_outline.model_dump()
    )


def test_the_rocket_outline_without_rail_buttons():
    outline = _profile(rocket=_without_buttons()).rocket_outline
    assert (
        outline.upper_button_from_nose,
        outline.lower_button_from_nose,
    ) == (
        None,
        None,
    )


def test_without_an_environment_there_is_no_wind():
    profile = _profile(environment=None)
    assert (profile.wind, profile.wind_profile) == (None, None)
    assert (profile.rail_exit.wind_along, profile.rail_exit.wind_across) == (
        0,
        0,
    )
    assert len(profile.exit_against_rail_length) == 25
    assert len(profile.speed_against_travel) == 100


def test_without_a_rail_phase_there_are_no_rail_rows():
    profile = _profile(flight={"start": IN_FREE_FLIGHT})
    assert (
        profile.exit_against_rail_length,
        profile.speed_against_travel,
    ) == (None, None)
    assert profile.wind is not None
    assert profile.rocket_outline.length == 2.533


def test_a_start_on_the_rail_has_rows_from_where_it_starts():
    profile = _profile(flight={"start": ON_THE_RAIL})
    assert profile.speed_against_travel[0] == pytest.approx([1.0, 5.0])
    lengths = [row[0] for row in profile.exit_against_rail_length]
    # A rail that leaves it less than 1 m to travel is already behind it.
    assert min(lengths) - profile.rail.nozzle_to_upper_button >= 1.0 - 1e-6


def test_what_cannot_be_built_is_refused_on_its_own_stage():
    with pytest.raises(BuildError) as raised:
        _profile(
            environment={"gravity": [[0, 9.8]]},
            motor={"grain_initial_inner_radius": 0.033},
        )
    found = [(p.stage, p.field) for p in raised.value.problems]
    assert found == [
        ("environment", "gravity"),
        ("motor", "grain_initial_inner_radius"),
    ]
