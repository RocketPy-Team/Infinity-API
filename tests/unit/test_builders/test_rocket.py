"""The rocket spec into RocketPy's ``Rocket``: the Calisto against the same
rocket built with RocketPy, each part where RocketPy keeps it, the parts in
``scope.parts``, flights with controllers, and the problems."""

import math

import pytest
from rocketpy import (
    Accelerometer,
    AirBrakes,
    Barometer,
    ContinuousController,
    ControlFins,
    Controller,
    EllipticalFins,
    Environment,
    Fins,
    Flight,
    ForceEffector,
    FreeFormFins,
    GenericSurface,
    GnssReceiver,
    Gyroscope,
    NoseCone,
    Rocket,
    SolidMotor,
    Tail,
    ThrustEffector,
    TrapezoidalFins,
)

from engine.builders.code import CodeScope
from engine.builders.rocket import build_rocket
from engine.specs.common import BuildError
from engine.specs.rocket import RocketSpec
from tests.unit.test_specs.calisto import CALISTO_CASE

ROCKET = CALISTO_CASE["rocket"]
# The Calisto's parts, which the rockets below are made of.
NOSE, FINS, TAIL, RAIL_BUTTONS, DROGUE = ROCKET["parts"][:5]


@pytest.fixture
def sidecar(monkeypatch):
    monkeypatch.setenv("SIDECAR_MODE", "1")


@pytest.fixture(scope="module")
def motor():
    """The Calisto's motor, built directly with RocketPy from the case."""
    arguments = dict(CALISTO_CASE["motor"])
    arguments.pop("motor_kind")
    return SolidMotor(**arguments)


@pytest.fixture(scope="module")
def environment():
    site = CALISTO_CASE["environment"]
    return Environment(
        latitude=site["latitude"],
        longitude=site["longitude"],
        elevation=site["elevation"],
    )


def _spec(*parts, **changes):
    """The Calisto with these parts in place of its own."""
    return RocketSpec(**{**ROCKET, "parts": list(parts), **changes})


def _without_none(values):
    """A part's fields without those given as None, to drop a field of
    another kind of the part."""
    return {key: value for key, value in values.items() if value is not None}


def _build(motor, *parts, scope=None, **changes):
    scope = CodeScope() if scope is None else scope
    return build_rocket(_spec(*parts, **changes), motor, scope)


def _fly(rocket, environment):
    return Flight(
        rocket=rocket,
        environment=environment,
        rail_length=5.2,
        inclination=85,
        heading=0,
        terminate_on_apogee=True,
    )


def _refused(motor, *parts, **changes):
    with pytest.raises(BuildError) as error:
        _build(motor, *parts, **changes)
    return error.value.problems


# The Calisto


def _rocketpy_calisto(motor):
    """The Calisto of ``calisto.py``, built with RocketPy's own calls."""
    rocket = Rocket(
        radius=0.0635,
        mass=14.426,
        inertia=(6.321, 6.321, 0.034),
        power_off_drag=[[0.0, 0.5], [1.0, 0.5], [2.0, 0.5]],
        power_on_drag=[[0.0, 0.5], [1.0, 0.5], [2.0, 0.5]],
        center_of_mass_without_motor=0,
        coordinate_system_orientation="tail_to_nose",
    )
    rocket.add_motor(motor, position=-1.255)
    rocket.add_nose(
        length=0.55829, kind="vonKarman", position=1.278, base_radius=0.0635
    )
    rocket.add_trapezoidal_fins(
        n=4, root_chord=0.12, tip_chord=0.06, span=0.11, position=-1.04
    )
    rocket.add_tail(
        top_radius=0.0635,
        bottom_radius=0.0435,
        length=0.06,
        position=-1.194656,
    )
    rocket.set_rail_buttons(
        upper_button_position=0.0818,
        lower_button_position=-0.618,
        angular_position=45,
    )
    rocket.add_parachute(
        "Drogue", cd_s=1.0, trigger="apogee", sampling_rate=105, lag=1.5
    )
    rocket.add_parachute(
        "Main", cd_s=10.0, trigger=800, sampling_rate=105, lag=1.5
    )
    return rocket


def _numbers(rocket):
    (buttons,) = rocket.rail_buttons
    return {
        "total mass": rocket.total_mass(0),
        "static margin": rocket.static_margin(0),
        "center of pressure": rocket.cp_position(0),
        "surfaces": len(rocket.aerodynamic_surfaces),
        "parachutes": len(rocket.parachutes),
        "lower rail button x": buttons.position.x,
        "lower rail button y": buttons.position.y,
        "lower rail button z": buttons.position.z,
        "rail buttons apart": buttons.component.buttons_distance,
    }


def _parts(rocket):
    return (
        [type(surface) for surface, _ in rocket.aerodynamic_surfaces],
        [(p.name, p.trigger, p.cd_s, p.lag) for p in rocket.parachutes],
    )


def test_the_calisto_is_the_one_rocketpy_builds(motor):
    built = build_rocket(RocketSpec(**ROCKET), motor, CodeScope())
    rocketpy_calisto = _rocketpy_calisto(motor)
    assert _numbers(built) == pytest.approx(_numbers(rocketpy_calisto))
    assert _parts(built) == _parts(rocketpy_calisto)


def test_the_calisto_flies_as_the_one_rocketpy_builds(motor, environment):
    built = build_rocket(RocketSpec(**ROCKET), motor, CodeScope())
    apogee = _fly(built, environment).apogee
    assert apogee == pytest.approx(
        _fly(_rocketpy_calisto(motor), environment).apogee, abs=1
    )


def test_the_rocket_takes_every_field_of_its_own(motor):
    rocket = _build(
        motor,
        inertia=(6.3, 6.2, 0.03, 0.01, 0.02, 0.03),
        length=3.1,
        center_of_mass_without_motor=0.2,
        coordinate_system_orientation="nose_to_tail",
        motor_position=1.255,
        power_off_drag={"points": [[0.0, 0.4], [2.0, 0.6]]},
    )
    assert (
        rocket.I_12_without_motor,
        rocket.I_13_without_motor,
        rocket.I_23_without_motor,
        rocket.length,
        rocket.center_of_mass_without_motor,
        rocket.coordinate_system_orientation,
        rocket.motor_position,
        rocket.power_off_drag(1.0),
    ) == pytest.approx(
        (0.01, 0.02, 0.03, 3.1, 0.2, "nose_to_tail", 1.255, 0.5)
    )


# Each part where RocketPy keeps it


def _surfaces(rocket, kind):
    """(surface, z position) of each aerodynamic surface of ``kind``."""
    return [
        (surface, position.z)
        for surface, position in rocket.aerodynamic_surfaces
        if isinstance(surface, kind)
    ]


def test_a_nose_cone(motor):
    nose = {**NOSE, "shape": "power series", "power": 0.5}
    ((surface, z),) = _surfaces(_build(motor, nose), NoseCone)
    assert (surface.kind, surface.power, z) == ("powerseries", 0.5, 1.278)


@pytest.mark.parametrize(
    "fins, rocketpy_class",
    [
        (
            {"sweep_angle": 10.0, "cant_angle": 1.0},
            TrapezoidalFins,
        ),
        (
            {
                "fins_kind": "elliptical",
                "tip_chord": None,
                "airfoil": {
                    "lift_coefficient": {"points": [[0, 0], [10, 0.9]]},
                    "unit": "degrees",
                },
            },
            EllipticalFins,
        ),
        (
            {
                "fins_kind": "free_form",
                "root_chord": None,
                "tip_chord": None,
                "span": None,
                "shape_points": [[0, 0], [0.08, 0.1], [0.12, 0.1], [0.12, 0]],
            },
            FreeFormFins,
        ),
    ],
)
def test_a_fin_set(motor, fins, rocketpy_class):
    fins = _without_none({**FINS, **fins})
    ((surface, z),) = _surfaces(_build(motor, fins), Fins)
    assert (type(surface), surface.n, z) == (rocketpy_class, 4, -1.04)


def test_a_tail(motor):
    ((surface, z),) = _surfaces(_build(motor, TAIL), Tail)
    assert (surface.bottom_radius, z) == (0.0435, -1.194656)


def test_rail_buttons(motor):
    buttons = {**RAIL_BUTTONS, "angular_position": 30, "radius": 0.07}
    ((component, position),) = _build(motor, buttons).rail_buttons
    assert (
        component.angular_position,
        component.rocket_radius,
        component.buttons_distance,
        position.z,
    ) == pytest.approx((30, 0.07, 0.6998, -0.618))


def test_a_generic_surface(motor):
    surface = {
        "id": "canard",
        "name": "Canard",
        "kind": "generic_surface",
        "reference_area": 0.01,
        "reference_length": 0.1,
        "coefficients": {
            "cl": {
                "variables": ["mach", "deflection"],
                "points": [
                    [0, -0.2, 0.0],
                    [0, 0.2, 0.0],
                    [1, -0.2, -0.1],
                    [1, 0.2, 0.1],
                ],
            },
            "cA": 0.1,
        },
        "position": 0.5,
        "controls": ["deflection"],
    }
    rocket = _build(motor, surface)
    ((built, z),) = _surfaces(rocket, GenericSurface)
    assert (built.name, z, rocket.control_names) == (
        "Canard",
        0.5,
        ("canard.deflection",),
    )


def test_a_parachute(motor):
    drogue = {**DROGUE, "radius": 0.5, "porosity": 0.1}
    (parachute,) = _build(motor, drogue).parachutes
    assert (parachute.name, parachute.trigger, parachute.radius) == (
        "Drogue",
        "apogee",
        0.5,
    )


AIR_BRAKES = {
    "id": "air-brakes",
    "name": "Air brakes",
    "kind": "air_brakes",
    "drag_coefficient_curve": {
        "points": [
            [0.0, 0.0, 0.0],
            [0.0, 1.0, 0.0],
            [1.0, 0.0, 0.8],
            [1.0, 1.0, 0.9],
        ]
    },
}


def test_air_brakes(motor):
    rocket = _build(motor, NOSE, FINS, {**AIR_BRAKES, "position": -0.5})
    ((air_brakes, z),) = _surfaces(rocket, AirBrakes)
    assert (air_brakes.reference_area, z, rocket.control_names) == (
        rocket.area,
        -0.5,
        ("air_brakes.deployment_level",),
    )


# The Calisto's fins turned one by one, starting each flight at their cant
# angle.
TAIL_FINS = {
    "id": "tail-fins",
    "name": "Tail fins",
    "kind": "control_fins",
    "fins": "fins",
    "hinge_position": 0.25,
    "deflection_limits": [-0.2, 0.2],
}


def test_control_fins_take_the_place_of_the_fin_set_they_turn(motor):
    canted = {**FINS, "cant_angle": 2.0}
    rocket = _build(motor, NOSE, canted, TAIL_FINS, TAIL)
    ((control_fins, z),) = _surfaces(rocket, ControlFins)
    assert (
        _surfaces(rocket, Fins),
        z,
        control_fins.n,
        control_fins.hinge_position,
        control_fins.control_defaults["fin_1"],
        control_fins.control_limits["fin_4"],
    ) == ([], -1.04, 4, 0.25, pytest.approx(math.radians(2)), (-0.2, 0.2))


def test_control_fins_have_the_aerodynamics_of_the_fins_they_turn(motor):
    fixed = _build(motor, NOSE, FINS, TAIL)
    turned = _build(motor, NOSE, FINS, TAIL_FINS, TAIL)
    assert turned.cp_position(0) == pytest.approx(fixed.cp_position(0))


THRUST_EFFECTOR = {
    "id": "gimbal",
    "name": "Gimbal",
    "kind": "thrust_effector",
    "controls": ["pitch"],
    "control_limits": {"pitch": [-0.1, 0.1]},
    "code": (
        "def thrust_and_nozzle(thrust, nozzle, pitch, conditions):\n"
        "    return thrust, nozzle\n"
    ),
}


def test_a_thrust_effector(motor, sidecar):
    ((effector, position),) = _build(motor, THRUST_EFFECTOR).effectors
    assert (
        type(effector),
        effector.controls,
        effector.control_limits,
        position,
    ) == (ThrustEffector, ("pitch",), {"pitch": (-0.1, 0.1)}, None)


def test_a_force_effector(motor, sidecar):
    thruster = {
        "id": "thruster",
        "name": "Roll thruster",
        "kind": "force_effector",
        "controls": ["firing"],
        "position": [0.0, 0.0635, 0.5],
        "code": (
            "def force_and_moment(firing, conditions):\n"
            "    return (firing, 0, 0), (0, 0, 0)\n"
        ),
    }
    ((effector, position),) = _build(motor, thruster).effectors
    assert (type(effector), effector.controls, tuple(position)) == (
        ForceEffector,
        ("firing",),
        (0.0, 0.0635, 0.5),
    )


@pytest.mark.parametrize(
    "sensor_kind, rocketpy_class",
    [
        ("barometer", Barometer),
        ("accelerometer", Accelerometer),
        ("gyroscope", Gyroscope),
        ("gnss", GnssReceiver),
    ],
)
def test_a_sensor(motor, sensor_kind, rocketpy_class):
    sensor = {
        "id": "sensor",
        "name": "Flight computer",
        "kind": "sensor",
        "sensor_kind": sensor_kind,
        "position": 0.3,
        "sampling_rate": 50,
    }
    ((built, position),) = _build(motor, sensor).sensors
    assert (type(built), built.sampling_rate, tuple(position)) == (
        rocketpy_class,
        50,
        (0, 0, 0.3),
    )


def test_a_measurement_range_is_given_as_rocketpy_applies_it(motor):
    """(lowest, highest): RocketPy keeps a reading between the two."""
    barometer = {
        "id": "barometer",
        "name": "Barometer",
        "kind": "sensor",
        "sensor_kind": "barometer",
        "position": 0.3,
        "sampling_rate": 50,
        "settings": {"measurement_range": [20000, 110000]},
    }
    ((sensor, _),) = _build(motor, barometer).sensors
    assert sensor.measurement_range == (20000, 110000)


def test_euler_angles_are_given_as_rocketpy_reads_them(motor):
    """In degrees, as RocketPy's code reads them: an accelerometer turned by
    a quarter turn measures along RocketPy's quarter turn."""
    accelerometer = {
        "id": "imu",
        "name": "IMU",
        "kind": "sensor",
        "sensor_kind": "accelerometer",
        "position": 0.3,
        "sampling_rate": 50,
        "settings": {"orientation": [0.0, 90.0, 0.0]},
    }
    ((sensor, _),) = _build(motor, accelerometer).sensors
    rocketpy_quarter_turn = Accelerometer(50, orientation=(0, 90, 0))
    assert tuple(sensor.normal_vector) == pytest.approx(
        tuple(rocketpy_quarter_turn.normal_vector)
    )


def test_a_sampled_controller(motor, sidecar):
    controller = {
        "id": "ctrl",
        "name": "Apogee controller",
        "kind": "controller",
        "controller_kind": "sampled",
        "sampling_rate": 10,
        "memory": {"integral": 0.0},
        "outputs": ["setpoint"],
        "enabled": False,
        "enable_on": {"kind": "burnout"},
        "disable_on": {
            "kind": "code",
            "code": "def condition(context):\n    return False\n",
        },
        "time_overshootable": False,
        "code": "def controller(context):\n    pass\n",
    }
    (built,) = _build(motor, controller).controllers
    saved = built.to_dict(allow_pickle=False)
    assert (
        type(built),
        saved["name"],
        saved["sampling_rate"],
        saved["memory"],
        saved["outputs"],
        saved["enabled"],
        saved["enable_on"],
        saved["disable_on"],
        saved["time_overshootable"],
    ) == (
        Controller,
        "Apogee controller",
        10,
        {"integral": 0.0},
        {"setpoint": None},
        False,
        "burnout",
        "condition",
        False,
    )


def test_a_flight_does_not_write_in_the_memory_of_the_spec(motor, sidecar):
    controller = {
        "id": "ctrl",
        "name": "Controller",
        "kind": "controller",
        "controller_kind": "sampled",
        "sampling_rate": 10,
        "memory": {"readings": [1.0]},
        "code": "def controller(context):\n    pass\n",
    }
    spec = _spec(controller)
    (built,) = build_rocket(spec, motor, CodeScope()).controllers
    built.memory["readings"].append(2.0)
    assert spec.parts[0].memory == {"readings": [1.0]}


@pytest.mark.parametrize(
    "when, rocketpy_when",
    [
        ({"kind": "never"}, None),
        ({"kind": "apogee"}, "apogee"),
        ({"kind": "time", "time": 2.5}, 2.5),
    ],
)
def test_when_a_controller_is_switched_on(motor, sidecar, when, rocketpy_when):
    controller = {
        "id": "ctrl",
        "name": "Controller",
        "kind": "controller",
        "controller_kind": "sampled",
        "sampling_rate": 10,
        "enable_on": when,
        "code": "def controller(context):\n    pass\n",
    }
    (built,) = _build(motor, controller).controllers
    assert built.to_dict(allow_pickle=False)["enable_on"] == rocketpy_when


ROLL_CONTROLLER = {
    "id": "roll",
    "name": "Roll controller",
    "kind": "controller",
    "controller_kind": "continuous",
    "states": ["integral"],
    "code": (
        "def law(states, controls, conditions):\n"
        "    roll = 0.03 + 0.05 * conditions.state.w3 + 0.02 * states[0]\n"
        "    controls.tail_fins.update(parts.tail_fins.deflections(-roll))\n"
        "\n"
        "def state_derivative(states, controls, conditions):\n"
        "    return [conditions.state.w3]\n"
    ),
}


def test_a_continuous_controller(motor, sidecar):
    rocket = _build(motor, NOSE, FINS, TAIL_FINS, TAIL, ROLL_CONTROLLER)
    (built,) = rocket.continuous_controllers
    assert (type(built), built.name, built.states) == (
        ContinuousController,
        "Roll controller",
        ("integral",),
    )


def test_eccentricities(motor):
    rocket = _build(
        motor,
        NOSE,
        FINS,
        eccentricity={"cp": [0.001, 0], "thrust": [0, 0.002]},
    )
    assert (
        rocket.cp_eccentricity_x,
        rocket.cp_eccentricity_y,
        rocket.thrust_eccentricity_x,
        rocket.thrust_eccentricity_y,
    ) == (0.001, 0, 0, 0.002)


def test_a_center_of_mass_eccentricity_moves_the_other_two(motor):
    rocket = _build(motor, NOSE, FINS, eccentricity={"cm": [0.001, 0.002]})
    assert (
        rocket.cm_eccentricity_x,
        rocket.cp_eccentricity_y,
        rocket.thrust_eccentricity_x,
    ) == (0.001, -0.002, -0.001)


WHOLE_ROCKET = {
    "kind": "coefficients",
    "file": {"name": "calisto_cfd.csv"},
    "coefficients": {
        "cN": {"variables": ["alpha"], "points": [[-0.1, -1.0], [0.1, 1.0]]},
        "cY": {"variables": ["beta"], "points": [[-0.1, 1.0], [0.1, -1.0]]},
        "cA": 0.5,
    },
}


def test_whole_rocket_aerodynamics_added_to_the_parts(motor):
    rocket = _build(motor, NOSE, FINS, AIR_BRAKES, aerodynamics=WHOLE_ROCKET)
    assert [type(surface) for surface, _ in rocket.aerodynamic_surfaces] == [
        NoseCone,
        TrapezoidalFins,
        AirBrakes,
        GenericSurface,
    ]


def test_whole_rocket_aerodynamics_in_place_of_the_parts(motor):
    whole = {**WHOLE_ROCKET, "overwrite": True, "position": 0.1}
    with pytest.warns(UserWarning, match="were cleared"):
        rocket = _build(motor, NOSE, FINS, AIR_BRAKES, aerodynamics=whole)
    assert (
        [(type(s), p.z) for s, p in rocket.aerodynamic_surfaces],
        rocket.power_off_drag(0.5),
    ) == (
        [
            (AirBrakes, rocket.center_of_dry_mass_position),
            (GenericSurface, 0.1),
        ],
        0,
    )


# The parts in scope.parts


def test_every_part_is_reached_by_its_code_name(motor, sidecar):
    scope = CodeScope()
    rocket = _build(
        motor,
        NOSE,
        FINS,
        TAIL_FINS,
        TAIL,
        RAIL_BUTTONS,
        DROGUE,
        AIR_BRAKES,
        THRUST_EFFECTOR,
        ROLL_CONTROLLER,
        scope=scope,
    )
    ((control_fins, _),) = _surfaces(rocket, ControlFins)
    assert (
        sorted(scope.parts),
        scope.parts.nose_cone,
        scope.parts.tail_fins,
        scope.parts.fins,
        scope.parts.rail_buttons,
        scope.parts.drogue,
        scope.parts.air_brakes,
        scope.parts.gimbal,
        scope.parts.roll_controller,
    ) == (
        [
            "air_brakes",
            "drogue",
            "fins",
            "gimbal",
            "nose_cone",
            "rail_buttons",
            "roll_controller",
            "tail",
            "tail_fins",
        ],
        rocket.nosecones[0],
        control_fins,
        control_fins,
        rocket.rail_buttons[0].component,
        rocket.parachutes[0],
        rocket.air_brakes[0],
        rocket.effectors[0].component,
        rocket.continuous_controllers[0],
    )


# Flights


def test_a_controller_flies_the_air_brakes_by_the_barometer(
    motor, environment, sidecar
):
    barometer = {
        "id": "barometer",
        "name": "Barometer",
        "kind": "sensor",
        "sensor_kind": "barometer",
        "position": 0.0,
        "sampling_rate": 50,
    }
    controller = {
        "id": "ctrl",
        "name": "Apogee controller",
        "kind": "controller",
        "controller_kind": "sampled",
        "sampling_rate": 10,
        "code": (
            "def controller(context):\n"
            "    pressure = context.sensors.barometer.pressure\n"
            "    context.record(pressure=pressure)\n"
            "    if pressure < 70000:\n"
            "        context.controls[parts.air_brakes].deployment_level = 1\n"
        ),
    }
    rocket = _build(motor, NOSE, FINS, TAIL, barometer, AIR_BRAKES, controller)
    flight = _fly(rocket, environment)
    pressures = [p for _, p in flight.records.apogee_controller.pressure]
    deployment = flight.controls.air_brakes.deployment_level
    assert (
        len(pressures) > 10,
        deployment(0),
        deployment(flight.apogee_time),
    ) == (True, 0, 1)
    assert min(pressures) < 70000


def test_a_continuous_controller_flies_the_control_fins(
    motor, environment, sidecar
):
    """The law turns the fins by 0.03 rad at first; the rocket rolls, and the
    integral of its roll rate grows until it cancels them (-0.03 / 0.02)."""
    rocket = _build(motor, NOSE, FINS, TAIL_FINS, TAIL, ROLL_CONTROLLER)
    flight = _fly(rocket, environment)
    deflection = flight.controls.tail_fins.fin_1
    integral = flight.state_history.roll_controller.integral
    assert (deflection(0), integral(flight.apogee_time)) == pytest.approx(
        (0.03, -1.5), abs=1e-3
    )
    assert abs(deflection(5)) < 0.1 * deflection(0)


def test_a_coded_parachute_trigger_opens_the_parachute(
    motor, environment, sidecar
):
    drogue = {
        **DROGUE,
        "lag": 0,
        "trigger": {
            "kind": "code",
            "code": "def trigger(context):\n    return context.time > 6\n",
        },
    }
    rocket = _build(motor, NOSE, FINS, TAIL, drogue)
    flight = _fly(rocket, environment)
    ((time, parachute),) = flight.parachute_events
    assert (parachute, time) == (
        rocket.parachutes[0],
        pytest.approx(6, abs=0.02),
    )


# Problems


# A fin with no area: its points are on a line.
BAD_FINS = _without_none(
    {
        **FINS,
        "fins_kind": "free_form",
        "root_chord": None,
        "tip_chord": None,
        "span": None,
        "shape_points": [[0, 0], [0.1, 0], [0.2, 0]],
    }
)


def test_a_part_rocketpy_refuses_is_a_problem_on_that_part(motor):
    (found,) = _refused(motor, NOSE, BAD_FINS)
    assert (found.stage, found.part, found.field) == (
        "rocket",
        "fins",
        "shape_points",
    )
    assert found.message.startswith("Fins: ") and "shape_points" in (
        found.message
    )


def test_every_part_rocketpy_refuses_comes_back(motor):
    one_row = {
        **AIR_BRAKES,
        "drag_coefficient_curve": {"points": [[0.0, 0.0, 0.5]]},
    }
    problems = _refused(motor, NOSE, BAD_FINS, TAIL, one_row)
    assert [(p.part, p.field) for p in problems] == [
        ("fins", "shape_points"),
        ("air-brakes", None),
    ]
    assert problems[1].message.startswith("RocketPy could not build Air")


def test_a_turned_fin_set_rocketpy_refuses_is_a_problem_of_the_fin_set(
    motor,
):
    (found,) = _refused(motor, NOSE, BAD_FINS, TAIL_FINS)
    assert (found.part, found.field) == ("fins", "shape_points")


def test_a_rocket_rocketpy_refuses_is_a_problem_without_a_part(motor):
    (found,) = _refused(
        motor, NOSE, power_off_drag={"points": [[0, 0.5], [0, 0.6]]}
    )
    assert (found.stage, found.part, found.field) == (
        "rocket",
        None,
        "power_off_drag",
    )
    assert found.message.startswith("Calisto: ")


def test_a_controller_without_its_function_is_a_problem_on_its_code(
    motor, sidecar
):
    controller = {
        "id": "ctrl",
        "name": "Apogee controller",
        "kind": "controller",
        "controller_kind": "sampled",
        "sampling_rate": 10,
        "code": "def control(context):\n    pass\n",
    }
    (found,) = _refused(motor, NOSE, controller)
    assert (found.part, found.field) == ("ctrl", "code")
    assert "`controller`" in found.message


def test_code_rocketpy_refuses_is_a_problem_on_the_code(motor, sidecar):
    drogue = {
        **DROGUE,
        "trigger": {
            "kind": "code",
            "code": "def trigger(pressure, height):\n    return False\n",
        },
    }
    (found,) = _refused(motor, NOSE, drogue)
    assert (found.part, found.field) == ("drogue", "code")
    assert "trigger" in found.message


def test_code_is_refused_outside_the_sidecar(motor, monkeypatch):
    monkeypatch.delenv("SIDECAR_MODE", raising=False)
    (found,) = _refused(motor, NOSE, THRUST_EFFECTOR)
    assert (found.part, found.field) == ("gimbal", "code")
    assert "does not run" in found.message
