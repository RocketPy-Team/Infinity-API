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
    EllipticalFin,
    EllipticalFins,
    Environment,
    Fin,
    Fins,
    Flight,
    ForceEffector,
    FreeFormFin,
    FreeFormFins,
    GenericSurface,
    GnssReceiver,
    Gyroscope,
    LinearGenericSurface,
    NoseCone,
    Rocket,
    SolidMotor,
    Tail,
    ThrustEffector,
    TrapezoidalFin,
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


def _fins_of(rocket):
    """(fin, z position) of each of RocketPy's single fins."""
    return _surfaces(rocket, Fin)


def test_one_fin_is_a_single_fin_named_after_the_set(motor):
    scope = CodeScope()
    rocket = _build(
        motor, NOSE, {**FINS, "n": 1, "cant_angle": 1.0}, scope=scope
    )
    ((fin, z),) = _fins_of(rocket)
    assert _surfaces(rocket, Fins) == []
    assert (
        type(fin),
        fin.name,
        fin.angular_position,
        fin.cant_angle,
        fin.rocket_radius,
        z,
    ) == (TrapezoidalFin, "Fins", 0, 1.0, 0.0635, -1.04)
    assert scope.parts.fins == (fin,)


def test_two_fins_at_their_angles_with_their_cants(motor):
    two = {
        **FINS,
        "n": 2,
        "radius": 0.07,
        "angular_positions": [30, 200],
        "cant_angles": [1.0, -2.0],
    }
    scope = CodeScope()
    rocket = _build(motor, NOSE, two, scope=scope)
    fins = _fins_of(rocket)
    assert [
        (f.name, f.angular_position, f.cant_angle, f.rocket_radius, z)
        for f, z in fins
    ] == [
        ("Fins 1", 30, 1.0, 0.07, -1.04),
        ("Fins 2", 200, -2.0, 0.07, -1.04),
    ]
    assert scope.parts.fins == tuple(f for f, _ in fins)


def test_fins_one_by_one_each_have_their_body_radius(motor):
    three = {**FINS, "n": 3, "radius": 0.07, "radii": [0.05, None, 0.06]}
    fins = _fins_of(_build(motor, NOSE, three))
    assert [f.rocket_radius for f, _ in fins] == [0.05, 0.07, 0.06]


def test_two_fins_are_opposite_with_the_sets_cant_by_default(motor):
    two = {**FINS, "n": 2, "cant_angle": 0.5}
    fins = _fins_of(_build(motor, NOSE, two))
    assert [(f.angular_position, f.cant_angle) for f, _ in fins] == [
        (0, 0.5),
        (180, 0.5),
    ]


def test_two_fins_opposite_have_the_lift_of_four_in_one_plane(motor):
    """Fins at 90 and 270 degrees lift in the pitch plane as a set of 4
    does; at 0 and 180 they lift in the yaw plane only."""
    four = _build(motor, NOSE, FINS, TAIL)
    across = {**FINS, "n": 2, "angular_positions": [90, 270]}
    pitch = _build(motor, NOSE, across, TAIL)
    yaw = _build(motor, NOSE, {**FINS, "n": 2}, TAIL)
    nothing = _build(motor, NOSE, TAIL)
    assert (
        pitch.static_margin(0),
        yaw.static_margin_yaw(0),
        yaw.static_margin(0),
    ) == pytest.approx(
        (
            four.static_margin(0),
            four.static_margin(0),
            nothing.static_margin(0),
        )
    )


@pytest.mark.parametrize(
    "fins, rocketpy_class",
    [
        ({}, TrapezoidalFin),
        (
            {
                "fins_kind": "elliptical",
                "tip_chord": None,
                "airfoil": {
                    "lift_coefficient": {"points": [[0, 0], [10, 0.9]]},
                    "unit": "degrees",
                },
            },
            EllipticalFin,
        ),
        (
            {
                "fins_kind": "free_form",
                "root_chord": None,
                "tip_chord": None,
                "span": None,
                "shape_points": [[0, 0], [0.08, 0.1], [0.12, 0.1], [0.12, 0]],
            },
            FreeFormFin,
        ),
    ],
)
def test_two_fins_of_each_kind(motor, fins, rocketpy_class):
    fins = _without_none({**FINS, **fins, "n": 2})
    built = _fins_of(_build(motor, fins))
    assert [type(f) for f, _ in built] == [rocketpy_class] * 2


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


LINEAR_SURFACE = {
    "id": "body-lift",
    "name": "Body lift",
    "kind": "generic_surface",
    "reference_area": 0.01,
    "reference_length": 0.1,
    "coefficients": {
        "cN_alpha": {
            "variables": ["mach"],
            "points": [[0.0, 2.0], [1.0, 3.0]],
        },
        "cm_alpha": -1.0,
        "cA_0": 0.2,
    },
    "linear": True,
    "axisymmetric": True,
    "position": 0.5,
}


def test_a_linear_generic_surface(motor):
    rocket = _build(motor, LINEAR_SURFACE)
    ((built, z),) = _surfaces(rocket, GenericSurface)
    # alpha, beta, mach and the three rates
    at = (0.0, 0.0, 0.5, 0.0, 0.0, 0.0, 0.0)
    assert (type(built), built.name, z) == (
        LinearGenericSurface,
        "Body lift",
        0.5,
    )
    assert built.cN_alpha.get_value_opt(*at) == pytest.approx(2.5)
    # Axisymmetric: the yaw plane is the pitch plane turned.
    assert built.cY_beta.get_value_opt(*at) == pytest.approx(-2.5)
    assert built.cn_beta.get_value_opt(*at) == pytest.approx(1.0)
    assert built.cA(*at) == pytest.approx(0.2)


def test_a_generic_surface_is_not_linear_unless_asked(motor):
    surface = {**LINEAR_SURFACE, "linear": False, "axisymmetric": False}
    surface["coefficients"] = {"cA": 0.2, "cm_q": -1.0}
    ((built, _),) = _surfaces(_build(motor, surface), GenericSurface)
    assert type(built) is GenericSurface


def test_a_linear_surface_rocketpy_refuses_is_a_problem_on_its_coefficients(
    motor,
):
    surface = {**LINEAR_SURFACE, "coefficients": {"cY_beta": -2.0}}
    (found,) = _refused(motor, surface)
    assert (found.part, found.field) == ("body-lift", "coefficients")
    assert "axisymmetric=True" in found.message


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


def test_control_fins_turn_two_fins_at_their_angles(motor):
    two = {
        **FINS,
        "n": 2,
        "angular_positions": [90, 270],
        "cant_angles": [2.0, -1.0],
    }
    scope = CodeScope()
    rocket = _build(motor, NOSE, two, TAIL_FINS, TAIL, scope=scope)
    ((control_fins, z),) = _surfaces(rocket, ControlFins)
    assert (
        _fins_of(rocket),
        z,
        control_fins.n,
        control_fins.angular_positions,
        control_fins.control_defaults,
        scope.parts.fins is control_fins,
    ) == (
        [],
        -1.04,
        2,
        (90, 270),
        pytest.approx({"fin_1": math.radians(2), "fin_2": math.radians(-1)}),
        True,
    )


def test_control_fins_turn_one_fin(motor):
    rocket = _build(motor, NOSE, {**FINS, "n": 1}, TAIL_FINS, TAIL)
    ((control_fins, _),) = _surfaces(rocket, ControlFins)
    assert (control_fins.n, control_fins.angular_positions) == (1, (0,))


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


def test_an_eccentricity_given_with_the_center_of_mass_keeps_its_value(motor):
    rocket = _build(
        motor,
        NOSE,
        FINS,
        eccentricity={"cm": [0.001, 0.002], "thrust": [0, 0.003]},
    )
    assert (
        rocket.cm_eccentricity_x,
        rocket.cp_eccentricity_x,
        rocket.cp_eccentricity_y,
        rocket.thrust_eccentricity_x,
        rocket.thrust_eccentricity_y,
    ) == (0.001, -0.001, -0.002, 0, 0.003)


def test_a_table_says_how_it_is_read_between_and_past_its_points(motor):
    curve = {"variables": ["mach"], "points": [[0, 0.4], [1, 0.5], [2, 0.6]]}
    surface = {
        "id": "g",
        "name": "Vanes",
        "kind": "generic_surface",
        "reference_area": 0.01,
        "reference_length": 0.1,
        "reynolds_length": 2.5,
        "coefficients": {
            "cA": {**curve, "extrapolation": "zero"},
            "cl": {**curve, "interpolation": "akima"},
            "cm": curve,
        },
    }
    rocket = _build(motor, NOSE, FINS, surface)
    built = rocket.aerodynamic_surfaces.get_by_type(GenericSurface)[-1]
    assert built.reynolds_length == 2.5
    assert (built.cA.extrapolation, built.cA.interpolation) == ("zero", None)
    assert (built.cl.extrapolation, built.cl.interpolation) == (None, "akima")
    assert (built.cm.extrapolation, built.cm.interpolation) == (None, None)
    at = [0] * len(built.independent_vars)
    at[built.independent_vars.index("mach")] = 3
    # Past its points: 0 where it was asked, the last value otherwise.
    assert built.cA(*at) == 0
    assert built.cm(*at) == pytest.approx(0.6)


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


LINEAR_WHOLE_ROCKET = {
    "kind": "coefficients",
    "coefficients": {"cN_alpha": 10.0, "cm_q": -20.0, "cA_0": 0.45},
    "linear": True,
    "axisymmetric": True,
}


def test_a_linear_whole_rocket_model_added_to_the_parts(motor):
    rocket = _build(motor, NOSE, FINS, aerodynamics=LINEAR_WHOLE_ROCKET)
    assert [type(surface) for surface, _ in rocket.aerodynamic_surfaces] == [
        NoseCone,
        TrapezoidalFins,
        LinearGenericSurface,
    ]


def test_a_linear_whole_rocket_model_in_place_of_the_parts(motor):
    whole = {**LINEAR_WHOLE_ROCKET, "overwrite": True, "position": 0.1}
    with pytest.warns(UserWarning, match="were cleared"):
        rocket = _build(motor, NOSE, FINS, aerodynamics=whole)
    ((surface, position),) = rocket.aerodynamic_surfaces
    # alpha, beta, mach and the three rates
    at = (0.0, 0.0, 0.5, 0.0, 0.0, 0.0, 0.0)
    assert (type(surface), position.z, surface.name) == (
        LinearGenericSurface,
        0.1,
        "Full body aerodynamics",
    )
    assert surface.reference_area == pytest.approx(rocket.area)
    assert surface.cY_beta.get_value_opt(*at) == pytest.approx(-10.0)
    assert surface.cn_r.get_value_opt(*at) == pytest.approx(-20.0)
    assert rocket.power_off_drag(0.5) == 0


# Coefficients written as expressions

EXPRESSION_SURFACE = {
    "id": "vanes",
    "name": "Vanes",
    "kind": "generic_surface",
    "reference_area": 0.01,
    "reference_length": 0.1,
    "coefficients": {
        "cN": {"expression": "2 * alpha if mach < 1 else 1.5 * alpha"},
        "cA": {"expression": "0.4 + 0.1 * mach**2"},
        "cl": {"expression": "0.5 * deflection * (1 - mach / 4)"},
        "cm": {"expression": "-0.1 - 0.2"},
    },
    "controls": ["deflection"],
    "position": 0.5,
}


def _at(surface, **values) -> list[float]:
    """Every variable of ``surface`` in its order, 0 unless given."""
    return [values.get(name, 0.0) for name in surface.independent_vars]


def test_a_coefficient_written_as_an_expression(motor):
    rocket = _build(motor, EXPRESSION_SURFACE)
    ((built, _),) = _surfaces(rocket, GenericSurface)
    assert built.cN.depends_on == ("alpha", "mach")
    assert built.cA.depends_on == ("mach",)
    assert built.cN(*_at(built, alpha=0.1, mach=0.5)) == pytest.approx(0.2)
    assert built.cN(*_at(built, alpha=0.1, mach=2.0)) == pytest.approx(0.15)
    assert built.cA(*_at(built, mach=2.0)) == pytest.approx(0.8)


def test_an_expression_can_use_a_control(motor):
    ((built, _),) = _surfaces(
        _build(motor, EXPRESSION_SURFACE), GenericSurface
    )
    assert built.cl.depends_on == ("mach", "deflection")
    at = _at(built, mach=2.0, deflection=0.2)
    assert built.cl(*at) == pytest.approx(0.05)


def test_an_expression_of_no_variable_is_given_as_its_number(motor):
    ((built, _),) = _surfaces(
        _build(motor, EXPRESSION_SURFACE), GenericSurface
    )
    assert built.cm.depends_on == ()
    assert built.cm(*_at(built, alpha=0.3, mach=1.5)) == pytest.approx(-0.3)


def test_a_surface_with_expressions_survives_a_copy(motor):
    """The engine sends a built rocket with dill; RocketPy's own Functions
    keep plain pickle from it whatever its coefficients."""
    import dill

    ((built, _),) = _surfaces(
        _build(motor, EXPRESSION_SURFACE), GenericSurface
    )
    copied = dill.loads(dill.dumps(built))
    assert copied.cA.depends_on == ("mach",)
    assert copied.cA(*_at(copied, mach=2.0)) == pytest.approx(0.8)


def test_the_linear_model_with_a_derivative_of_mach(motor):
    surface = {
        **LINEAR_SURFACE,
        "coefficients": {
            "cN_alpha": {"expression": "2 + mach"},
            "cA_0": {"expression": "0.2"},
        },
    }
    ((built, _),) = _surfaces(_build(motor, surface), GenericSurface)
    assert type(built) is LinearGenericSurface
    assert built.cN_alpha.depends_on == ("mach",)
    at = _at(built, mach=0.5)
    assert built.cN_alpha.get_value_opt(*at) == pytest.approx(2.5)
    # Axisymmetric: the yaw plane is the pitch plane turned.
    assert built.cY_beta.get_value_opt(*at) == pytest.approx(-2.5)
    assert built.cA(*at) == pytest.approx(0.2)


def test_a_whole_rocket_model_with_expressions(motor):
    whole = {
        "kind": "coefficients",
        "coefficients": {
            "cN": {"expression": "2 * alpha"},
            "cY": {"expression": "-2 * beta"},
            "cA": {"expression": "0.3 + 0.1 * mach**2"},
        },
    }
    rocket = _build(motor, NOSE, FINS, aerodynamics=whole)
    surface, _ = rocket.aerodynamic_surfaces[-1]
    assert surface.name == "Full body aerodynamics"
    assert surface.cA.depends_on == ("mach",)
    assert surface.cA(*_at(surface, mach=2.0)) == pytest.approx(0.7)


@pytest.mark.parametrize(
    "text, said",
    [
        (
            "1 / alpha",
            "has no value at alpha = 0 rad: division by zero. RocketPy reads "
            "every coefficient with its variables at 0 when it builds the "
            "surface, so it needs a value there.",
        ),
        (
            "1 / (mach - mach)",
            "has no value at mach = 0: division by zero, and it has none "
            "with every variable at 0.1 either.",
        ),
    ],
)
def test_an_expression_with_no_value_is_a_problem_on_its_coefficient(
    motor, text, said
):
    surface = {
        **EXPRESSION_SURFACE,
        "coefficients": {"cA": 0.1, "cN": {"expression": text}},
    }
    (found,) = _refused(motor, surface)
    assert (found.stage, found.part, found.field) == (
        "rocket",
        "vanes",
        "coefficients.cN",
    )
    assert found.message == f"The expression of cN {said}"
    whole = {
        "kind": "coefficients",
        "coefficients": {"cA": {"expression": text}},
    }
    (found,) = _refused(motor, NOSE, aerodynamics=whole)
    assert (found.stage, found.part, found.field) == (
        "rocket",
        None,
        "aerodynamics.coefficients.cA",
    )
    assert found.message == f"The expression of cA {said}"


def test_an_expression_with_no_value_away_from_zero_alone_is_built(motor):
    surface = {
        **EXPRESSION_SURFACE,
        "coefficients": {"cA": {"expression": "sqrt(0.05 - mach)"}},
    }
    ((built, _),) = _surfaces(_build(motor, surface), GenericSurface)
    assert built.cA(*_at(built)) == pytest.approx(math.sqrt(0.05))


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


@pytest.mark.parametrize("turned", [False, True])
def test_two_fins_rocketpy_refuses_are_a_problem_of_the_fin_set(motor, turned):
    parts = [NOSE, {**BAD_FINS, "n": 2}] + ([TAIL_FINS] if turned else [])
    (found,) = _refused(motor, *parts)
    assert (found.part, found.field) == ("fins", "shape_points")
    assert found.message.startswith("Fins: ")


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
