"""A whole flight case, built and solved: it is the flight RocketPy gives
when the same rocket is written directly in RocketPy."""

import copy

import pytest

from engine.builders.case import build_case, check_case
from engine.specs.case import FlightCase
from engine.specs.common import BuildError
from tests.unit.test_specs.calisto import CALISTO_CASE


@pytest.fixture(autouse=True)
def sidecar(monkeypatch):
    monkeypatch.setenv("SIDECAR_MODE", "1")


def _case(**changes):
    data = copy.deepcopy(CALISTO_CASE)
    for path, value in changes.items():
        target = data
        *parents, last = path.split("__")
        for key in parents:
            target = target[int(key) if key.isdigit() else key]
        target[int(last) if last.isdigit() else last] = value
    return data


def _direct_calisto():
    """The Calisto of ``CALISTO_CASE``, written directly in RocketPy."""
    from rocketpy import Environment, Flight, Rocket, SolidMotor

    case = CALISTO_CASE
    site, motor, rocket = case["environment"], case["motor"], case["rocket"]
    environment = Environment(
        latitude=site["latitude"],
        longitude=site["longitude"],
        elevation=site["elevation"],
    )
    solid = SolidMotor(
        thrust_source=[list(point) for point in motor["thrust_source"]],
        burn_time=motor["burn_time"],
        nozzle_radius=motor["nozzle_radius"],
        dry_mass=motor["dry_mass"],
        dry_inertia=tuple(motor["dry_inertia"]),
        center_of_dry_mass_position=motor["center_of_dry_mass_position"],
        grain_number=motor["grain_number"],
        grain_density=motor["grain_density"],
        grain_outer_radius=motor["grain_outer_radius"],
        grain_initial_inner_radius=motor["grain_initial_inner_radius"],
        grain_initial_height=motor["grain_initial_height"],
        grain_separation=motor["grain_separation"],
        grains_center_of_mass_position=motor["grains_center_of_mass_position"],
    )
    calisto = Rocket(
        radius=rocket["radius"],
        mass=rocket["mass"],
        inertia=tuple(rocket["inertia"]),
        power_off_drag=rocket["power_off_drag"]["points"],
        power_on_drag=rocket["power_on_drag"]["points"],
        center_of_mass_without_motor=rocket["center_of_mass_without_motor"],
        coordinate_system_orientation=rocket["coordinate_system_orientation"],
    )
    calisto.add_motor(solid, position=rocket["motor_position"])
    nose, fins, tail, buttons, drogue, main = rocket["parts"]
    calisto.add_nose(
        length=nose["length"], kind="vonKarman", position=nose["position"]
    )
    calisto.add_trapezoidal_fins(
        n=fins["n"],
        root_chord=fins["root_chord"],
        tip_chord=fins["tip_chord"],
        span=fins["span"],
        position=fins["position"],
    )
    calisto.add_tail(
        top_radius=tail["top_radius"],
        bottom_radius=tail["bottom_radius"],
        length=tail["length"],
        position=tail["position"],
    )
    calisto.set_rail_buttons(
        upper_button_position=buttons["upper_button_position"],
        lower_button_position=buttons["lower_button_position"],
        angular_position=buttons["angular_position"],
    )
    calisto.add_parachute(
        "Drogue",
        cd_s=drogue["cd_s"],
        trigger="apogee",
        sampling_rate=drogue["sampling_rate"],
        lag=drogue["lag"],
    )
    calisto.add_parachute(
        "Main",
        cd_s=main["cd_s"],
        trigger=main["trigger"]["height"],
        sampling_rate=main["sampling_rate"],
        lag=main["lag"],
    )
    return Flight(
        rocket=calisto,
        environment=environment,
        rail_length=case["flight"]["rail_length"],
        inclination=case["flight"]["inclination"],
        heading=case["flight"]["heading"],
        name="Calisto",
    )


@pytest.fixture(scope="module")
def direct():
    return _direct_calisto()


@pytest.fixture(scope="module")
def built():
    import os

    os.environ["SIDECAR_MODE"] = "1"
    return build_case(FlightCase(**CALISTO_CASE))


def test_the_calisto_as_a_case_is_rocketpys_calisto(built, direct):
    flight = built.flight
    assert flight.apogee == pytest.approx(direct.apogee, abs=1.0)
    assert flight.apogee_time == pytest.approx(direct.apogee_time, abs=0.01)
    assert flight.out_of_rail_velocity == pytest.approx(
        direct.out_of_rail_velocity, abs=0.01
    )
    assert flight.max_speed == pytest.approx(direct.max_speed, abs=0.01)
    assert flight.t_final == pytest.approx(direct.t_final, abs=0.5)
    assert flight.x_impact == pytest.approx(direct.x_impact, abs=1.0)
    assert flight.y_impact == pytest.approx(direct.y_impact, abs=1.0)


def test_both_parachutes_opened_as_in_rocketpy(built, direct):
    ours = [(round(t, 2), p.name) for t, p in built.flight.parachute_events]
    theirs = [(round(t, 2), p.name) for t, p in direct.parachute_events]
    assert ours == theirs and len(ours) == 2


def test_the_built_case_keeps_its_rocketpy_objects(built):
    assert built.rocket is built.flight.rocket
    assert built.environment is built.flight.env
    assert built.motor is built.rocket.motor
    assert {"nose_cone", "fins", "tail", "drogue", "main"} <= set(
        built.scope.parts
    )


def test_checking_a_case_builds_it_without_solving(monkeypatch):
    import engine.builders.flight as flight_builder

    def never(*_, **__):
        raise AssertionError("a check must not solve the flight")

    monkeypatch.setattr(flight_builder, "solve_flight", never)
    assert check_case(FlightCase(**CALISTO_CASE)) == []


def _with_brakes(level):
    """The Calisto with air brakes held at ``level`` on the way up by a
    controller, and a flight event that records the height at burnout."""
    case = _case()
    case["rocket"]["parts"] += [
        {
            "id": "brakes",
            "name": "Air brakes",
            "kind": "air_brakes",
            "drag_coefficient_curve": {
                "points": [
                    [0.0, 0.0, 0.0],
                    [0.0, 2.0, 0.0],
                    [1.0, 0.0, 0.6],
                    [1.0, 2.0, 0.6],
                ]
            },
            "reference_area": 0.01,
        },
        {
            "id": "ctrl",
            "name": "Brake controller",
            "kind": "controller",
            "controller_kind": "sampled",
            "sampling_rate": 20,
            "code": (
                "def controller(context):\n"
                f"    level = {level} if context.state.vz > 0 else 0.0\n"
                "    context.controls.air_brakes.deployment_level = level\n"
            ),
        },
    ]
    case["flight"]["terminate_on_apogee"] = True
    case["flight"]["events"] = [
        {
            "id": "ev-burnout",
            "name": "At burnout",
            "trigger": {"kind": "burnout"},
            "trigger_only_once": True,
            "code": (
                "def callback(context):\n"
                "    context.record(height=context.height_agl)\n"
            ),
        }
    ]
    return case


def test_a_controller_and_an_event_that_change_nothing_leave_the_apogee(
    direct,
):
    """With the brakes held shut the flight is RocketPy's plain Calisto, to
    a metre: the controller and the event ran, and cost nothing."""
    built = build_case(FlightCase(**_with_brakes(0.0)))
    assert built.scope.parts.brake_controller.triggered_times
    assert built.scope.events.at_burnout.triggered_times
    assert built.flight.apogee == pytest.approx(direct.apogee, abs=1.0)


def test_a_controller_that_opens_the_brakes_lowers_the_apogee(direct):
    built = build_case(FlightCase(**_with_brakes(1.0)))
    assert built.flight.apogee < direct.apogee - 50


def test_a_controller_and_an_event_fly_and_reach_each_other():
    """Air brakes moved by a controller, and a flight event that switches the
    controller off at burnout by its code name."""
    case = _case()
    case["rocket"]["parts"] += [
        {
            "id": "brakes",
            "name": "Air brakes",
            "kind": "air_brakes",
            "drag_coefficient_curve": {
                "points": [
                    [0.0, 0.0, 0.0],
                    [0.0, 2.0, 0.0],
                    [1.0, 0.0, 0.6],
                    [1.0, 2.0, 0.6],
                ]
            },
            "reference_area": 0.01,
        },
        {
            "id": "ctrl",
            "name": "Brake controller",
            "kind": "controller",
            "controller_kind": "sampled",
            "sampling_rate": 20,
            "code": (
                "def controller(context):\n"
                "    level = 0.5 if context.state.vz > 0 else 0.0\n"
                "    context.controls.air_brakes.deployment_level = level\n"
            ),
        },
    ]
    case["flight"]["terminate_on_apogee"] = True
    case["flight"]["events"] = [
        {
            "id": "ev-stop",
            "name": "Stop braking",
            "trigger": {"kind": "time", "time": 8.0},
            "trigger_only_once": True,
            "code": (
                "def callback(context):\n"
                "    context.commands.disable_event(parts.brake_controller)\n"
            ),
        }
    ]
    built = build_case(FlightCase(**case))
    controller = built.scope.parts.brake_controller
    assert controller.triggered_times
    assert max(controller.triggered_times) <= 8.0 + 1 / 20
    assert built.scope.events.stop_braking.triggered_times


def test_problems_of_several_stages_come_back_together():
    case = _case(environment__atmosphere={"kind": "forecast", "model": "GFS"})
    case["flight"]["events"] = [
        {"id": "ev-1", "name": "Marker", "code": "x = 1\n"}
    ]
    with pytest.raises(BuildError) as error:
        build_case(FlightCase(**case), solve=False)
    placed = {(p.stage, p.part, p.field) for p in error.value.problems}
    assert ("environment", None, "atmosphere") in placed
    assert ("flight", "ev-1", "code") in placed


def test_a_case_with_code_is_refused_outside_the_sidecar(monkeypatch):
    monkeypatch.delenv("SIDECAR_MODE", raising=False)
    case = _case()
    case["flight"]["events"] = [
        {
            "id": "ev-1",
            "name": "Marker",
            "code": "def callback(context):\n    pass\n",
        }
    ]
    problems = check_case(FlightCase(**case))
    assert [(p.stage, p.part, p.field) for p in problems] == [
        ("flight", "ev-1", "code")
    ]
