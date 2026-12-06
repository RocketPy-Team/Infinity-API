import copy

import pytest
from pydantic import ValidationError

from engine.specs.rocket import (
    PART_KINDS,
    CoefficientExpression,
    CoefficientTable,
    RocketSpec,
)
from tests.unit.test_specs.calisto import CALISTO_CASE

CALISTO = CALISTO_CASE["rocket"]

# One part of every kind and form, besides the Calisto's own.
MORE_PARTS = [
    {
        "id": "canards",
        "name": "Canard set",
        "kind": "fins",
        "fins_kind": "elliptical",
        "n": 3,
        "root_chord": 0.08,
        "span": 0.05,
        "position": 0.5,
        "airfoil": {
            "lift_coefficient": {
                "points": [[0.0, 0.0], [10.0, 0.8]],
                "source": {"name": "naca0012.csv"},
            },
            "unit": "degrees",
        },
    },
    {
        "id": "free-fins",
        "name": "Free form fins",
        "kind": "fins",
        "fins_kind": "free_form",
        "n": 4,
        "shape_points": [[0, 0], [0.08, 0.1], [0.12, 0.1], [0.12, 0]],
        "position": -0.9,
        "cant_angle": 0.5,
    },
    {
        "id": "body-lift",
        "name": "Body lift",
        "kind": "generic_surface",
        "reference_area": 0.0127,
        "reference_length": 0.127,
        "coefficients": {
            "cN": {
                "variables": ["alpha", "mach"],
                "points": [[0.0, 0.3, 0.0], [0.1, 0.3, 0.2]],
            },
            "cm_q": -2.0,
        },
        "center_of_pressure": [0, 0, -0.1],
        "position": 0.2,
        "controls": ["flap"],
        "control_defaults": {"flap": 0.0},
        "control_limits": {"flap": [-0.2, 0.2]},
    },
    {
        "id": "air-brakes",
        "name": "Air brakes",
        "kind": "air_brakes",
        "drag_coefficient_curve": {
            "points": [[0.0, 0.3, 0.0], [1.0, 0.3, 1.2], [1.0, 0.9, 1.4]]
        },
        "position": -0.5,
    },
    {
        "id": "control-fins",
        "name": "Control fins",
        "kind": "control_fins",
        "fins": "fins",
        "hinge_position": 0.4,
        "deflection_limits": [-0.2, 0.2],
    },
    {
        "id": "gimbal",
        "name": "TVC gimbal",
        "kind": "thrust_effector",
        "code": "def thrust_and_nozzle(thrust, nozzle, pitch, conditions):\n"
        "    return thrust, nozzle\n",
        "controls": ["pitch"],
    },
    {
        "id": "rcs",
        "name": "RCS",
        "kind": "force_effector",
        "code": "def force_and_moment(firing, conditions):\n"
        "    return (0, 0, 0), (0, 0, firing)\n",
        "controls": ["firing"],
        "position": 0.3,
        "angular_position": 90,
        "radius": 0.0635,
    },
    {
        "id": "baro",
        "name": "Barometer",
        "kind": "sensor",
        "sensor_kind": "barometer",
        "position": 0.1,
        "sampling_rate": 50,
        "settings": {"noise_density": 0.5, "measurement_range": 110000},
    },
    {
        "id": "imu-acc",
        "name": "Accelerometer",
        "kind": "sensor",
        "sensor_kind": "accelerometer",
        "position": [0.01, 0, 0.1],
        "sampling_rate": 100,
        "settings": {
            "noise_density": [0.1, 0.1, 0.2],
            "consider_gravity": True,
        },
    },
    {
        "id": "imu-gyro",
        "name": "Gyroscope",
        "kind": "sensor",
        "sensor_kind": "gyroscope",
        "position": 0.1,
        "sampling_rate": 100,
        "settings": {
            "orientation": [[1, 0, 0], [0, 1, 0], [0, 0, 1]],
            "acceleration_sensitivity": 0.01,
        },
    },
    {
        "id": "gps",
        "name": "GNSS",
        "kind": "sensor",
        "sensor_kind": "gnss",
        "position": 0.0,
        "sampling_rate": 1,
    },
    {
        "id": "apogee-controller",
        "name": "Apogee controller",
        "kind": "controller",
        "controller_kind": "sampled",
        "code": "def controller(context):\n    pass\n",
        "sampling_rate": 10,
        "memory": {"integral": 0.0, "armed": False, "history": [1.0, 2.0]},
        "outputs": ["setpoint"],
        "enable_on": {"kind": "burnout"},
        "disable_on": {"kind": "time", "time": 20},
    },
    {
        "id": "roll-damper",
        "name": "Roll damper",
        "kind": "controller",
        "controller_kind": "continuous",
        "code": "def law(states, controls, conditions):\n    pass\n",
        "states": ["integral"],
    },
    {
        "id": "late-chute",
        "name": "Coded chute",
        "kind": "parachute",
        "cd_s": 0.5,
        "trigger": {
            "kind": "code",
            "code": "def trigger(context):\n    ...\n",
        },
    },
]


def _rocket(parts=None, **changes) -> dict:
    data = copy.deepcopy(CALISTO)
    if parts is not None:
        data["parts"] = copy.deepcopy(parts)
    data.update(changes)
    return data


def _part(part_id: str) -> dict:
    parts = CALISTO["parts"] + MORE_PARTS
    return copy.deepcopy(next(p for p in parts if p["id"] == part_id))


def _with_part(part: dict) -> dict:
    return _rocket(CALISTO["parts"] + [part])


def _round_trips(spec: RocketSpec) -> None:
    dumped = spec.model_dump(mode="json")
    again = RocketSpec.model_validate(dumped)
    assert again == spec
    assert again.model_dump(mode="json") == dumped


def test_calisto_rocket_parses_and_round_trips():
    spec = RocketSpec.model_validate(CALISTO)
    assert [part.kind for part in spec.parts] == [
        "nose",
        "fins",
        "tail",
        "rail_buttons",
        "parachute",
        "parachute",
    ]
    _round_trips(spec)


def test_a_part_of_every_kind_parses_and_round_trips():
    spec = RocketSpec.model_validate(_rocket(CALISTO["parts"] + MORE_PARTS))
    assert {part.kind for part in spec.parts} == set(PART_KINDS)
    forms = {
        (part.kind, getattr(part, f"{part.kind}_kind", None))
        for part in spec.parts
    }
    for form in [
        ("fins", "trapezoidal"),
        ("fins", "elliptical"),
        ("fins", "free_form"),
        ("sensor", "barometer"),
        ("sensor", "accelerometer"),
        ("sensor", "gyroscope"),
        ("sensor", "gnss"),
        ("controller", "sampled"),
        ("controller", "continuous"),
    ]:
        assert form in forms
    _round_trips(spec)


def test_the_parts_keep_their_order():
    parts = CALISTO["parts"][::-1]
    spec = RocketSpec.model_validate(_rocket(parts))
    assert [part.id for part in spec.parts] == [part["id"] for part in parts]


def test_rocketpys_defaults():
    spec = RocketSpec.model_validate(CALISTO)
    nose, fins, tail, buttons, drogue, _ = spec.parts
    assert spec.length is None
    assert spec.aerodynamics.kind == "parts"
    assert (nose.bluffness, nose.power) == (0, None)
    assert (fins.cant_angle, fins.radius, fins.airfoil) == (0, None, None)
    assert tail.radius is None
    assert (buttons.radius, buttons.angular_position) == (None, 45)
    assert (drogue.noise, drogue.porosity, drogue.drag_coefficient) == (
        (0, 0, 0),
        0.0432,
        1.4,
    )
    parachute = RocketSpec.model_validate(
        _with_part(
            {
                "id": "x",
                "name": "x",
                "kind": "parachute",
                "cd_s": 1,
                "trigger": {"kind": "apogee"},
            }
        )
    ).parts[-1]
    assert (parachute.sampling_rate, parachute.lag) == (100, 0)


# The rocket's rules


def test_part_ids_are_unique():
    tail = _part("tail")
    tail["name"] = "Boattail"
    tail["id"] = "fins"
    with pytest.raises(ValidationError, match="Two parts have the id 'fins'"):
        RocketSpec.model_validate(_with_part(tail))


def test_code_names_are_unique():
    tail = _part("tail")
    tail["id"] = "tail-2"
    tail["name"] = "  TAIL! "
    with pytest.raises(ValidationError, match="code name 'tail'"):
        RocketSpec.model_validate(_with_part(tail))


def test_at_most_one_nose_cone():
    nose = _part("nose")
    nose.update(id="nose-2", name="Second nose")
    with pytest.raises(ValidationError, match="at most one nose cone"):
        RocketSpec.model_validate(_with_part(nose))


def test_at_most_one_set_of_rail_buttons():
    buttons = _part("rail-buttons")
    buttons.update(id="buttons-2", name="More buttons")
    with pytest.raises(ValidationError, match="at most one set of rail"):
        RocketSpec.model_validate(_with_part(buttons))


@pytest.mark.parametrize("fins", ["no-such-part", "tail"])
def test_control_fins_turn_a_fin_set_of_the_rocket(fins):
    control = _part("control-fins")
    control["fins"] = fins
    with pytest.raises(
        ValidationError, match=f"no fin set with the id '{fins}'"
    ):
        RocketSpec.model_validate(_with_part(control))


def test_a_fin_set_is_turned_by_one_control_fins():
    first = _part("control-fins")
    second = {**first, "id": "control-fins-2", "name": "More control fins"}
    with pytest.raises(ValidationError, match="Two control fins turn"):
        RocketSpec.model_validate(_rocket(CALISTO["parts"] + [first, second]))


# Each part's rules


@pytest.mark.parametrize(
    "part_id, field",
    [
        ("fins", "root_chord"),
        ("fins", "tip_chord"),
        ("fins", "span"),
        ("canards", "root_chord"),
        ("canards", "span"),
        ("free-fins", "shape_points"),
    ],
)
def test_each_fins_kind_needs_its_fields(part_id, field):
    part = _part(part_id)
    del part[field]
    with pytest.raises(ValidationError, match=field):
        RocketSpec.model_validate(_rocket([part]))


@pytest.mark.parametrize(
    "part_id, field, value",
    [
        ("canards", "tip_chord", 0.03),
        ("canards", "shape_points", [[0, 0], [1, 1], [1, 0]]),
        ("free-fins", "root_chord", 0.1),
    ],
)
def test_a_field_of_another_fins_kind_is_rejected(part_id, field, value):
    part = _part(part_id)
    part[field] = value
    with pytest.raises(ValidationError, match="Extra inputs"):
        RocketSpec.model_validate(_with_part(part))


def test_an_unknown_fins_kind_is_rejected():
    part = _part("canards")
    part["fins_kind"] = "rectangular"
    with pytest.raises(ValidationError, match="fins_kind"):
        RocketSpec.model_validate(_with_part(part))


def test_trapezoidal_fins_take_a_sweep_length_or_angle_not_both():
    part = _part("fins")
    part.update(id="fins-2", name="Fins 2", sweep_length=0.06, sweep_angle=30)
    with pytest.raises(ValidationError, match="not both"):
        RocketSpec.model_validate(_with_part(part))


def test_a_fin_set_has_at_least_one_fin():
    part = _part("canards")
    part["n"] = 0
    with pytest.raises(ValidationError, match="greater than or equal to 1"):
        RocketSpec.model_validate(_with_part(part))


@pytest.mark.parametrize(
    "changes, around",
    [
        ({"n": 1}, [(0.0, 0.0)]),
        ({"n": 2, "cant_angle": 1.5}, [(0.0, 1.5), (180.0, 1.5)]),
        (
            {"n": 2, "angular_positions": [90, 270], "cant_angles": [1, -1]},
            [(90.0, 1.0), (270.0, -1.0)],
        ),
        ({"n": 1, "angular_positions": [45]}, [(45.0, 0.0)]),
    ],
)
def test_a_fin_set_of_one_or_two_fins_places_and_cants_each(changes, around):
    part = {**_part("canards"), **changes}
    spec = RocketSpec.model_validate(_with_part(part))
    (fins,) = [p for p in spec.parts if p.id == "canards"]
    assert fins.fins_around() == around
    _round_trips(spec)


@pytest.mark.parametrize("field", ["angular_positions", "cant_angles"])
def test_any_number_of_fins_can_be_given_one_by_one(field):
    part = {**_part("canards"), "n": 3, field: [0, 100, 250]}
    spec = RocketSpec.model_validate(_with_part(part))
    assert spec.parts[-1].one_by_one
    plain = RocketSpec.model_validate(_with_part({**_part("canards"), "n": 3}))
    assert not plain.parts[-1].one_by_one


@pytest.mark.parametrize(
    "n, field, given, said",
    [
        (2, "angular_positions", [0], "needs 2 angular positions"),
        (1, "cant_angles", [0, 1], "needs 1 cant angle,"),
    ],
)
def test_each_fins_angles_are_one_per_fin(n, field, given, said):
    part = {**_part("canards"), "n": n, field: given}
    with pytest.raises(ValidationError, match=said) as e:
        RocketSpec.model_validate(_with_part(part))
    assert e.value.errors()[0]["loc"][-1] == field


def test_the_nose_shape_is_read_as_rocketpy_reads_it():
    nose = _part("nose")
    nose["shape"] = "Von Karman"
    spec = RocketSpec.model_validate(_rocket([nose]))
    assert spec.parts[0].shape == "vonkarman"


@pytest.mark.parametrize(
    "changes, message",
    [
        ({"shape": "powerseries"}, "needs its power"),
        (
            {"shape": "powerseries", "power": 0.5, "bluffness": 0.2},
            "cannot have a bluffness",
        ),
        ({"shape": "cone"}, "shape"),
    ],
)
def test_the_nose_shape_rules(changes, message):
    nose = {**_part("nose"), **changes}
    with pytest.raises(ValidationError, match=message):
        RocketSpec.model_validate(_rocket([nose]))


@pytest.mark.parametrize(
    "trigger",
    [
        {"kind": "apogee"},
        {"kind": "height", "height": 800},
        {"kind": "code", "code": "def trigger(context):\n    return False\n"},
    ],
    ids=lambda trigger: trigger["kind"],
)
def test_a_parachute_trigger_is_apogee_a_height_or_code(trigger):
    chute = {**_part("main"), "trigger": trigger}
    spec = RocketSpec.model_validate(_rocket([chute]))
    assert spec.parts[0].trigger.kind == trigger["kind"]
    _round_trips(spec)


@pytest.mark.parametrize(
    "trigger",
    [{"kind": "height", "height": -10}, {"kind": "time", "time": 3}, 800],
    ids=["negative height", "unknown kind", "bare number"],
)
def test_another_parachute_trigger_is_rejected(trigger):
    chute = {**_part("main"), "trigger": trigger}
    with pytest.raises(ValidationError):
        RocketSpec.model_validate(_rocket([chute]))


def test_a_sampled_controller_needs_its_sampling_rate():
    controller = _part("apogee-controller")
    del controller["sampling_rate"]
    with pytest.raises(ValidationError, match="sampling_rate"):
        RocketSpec.model_validate(_with_part(controller))


@pytest.mark.parametrize(
    "field, value",
    [("sampling_rate", 10), ("memory", {}), ("enable_on", {"kind": "never"})],
)
def test_a_continuous_controller_takes_none_of_a_sampled_ones_settings(
    field, value
):
    controller = {**_part("roll-damper"), field: value}
    with pytest.raises(ValidationError, match="Extra inputs"):
        RocketSpec.model_validate(_with_part(controller))


@pytest.mark.parametrize(
    "part_id, field, names",
    [
        ("apogee-controller", "outputs", ["set point"]),
        ("apogee-controller", "outputs", ["a", "a"]),
        ("roll-damper", "states", ["_hidden"]),
        ("gimbal", "controls", ["class"]),
    ],
)
def test_names_read_in_code_are_checked(part_id, field, names):
    part = {**_part(part_id), field: names}
    with pytest.raises(ValidationError, match="cannot be used|only once"):
        RocketSpec.model_validate(_with_part(part))


@pytest.mark.parametrize(
    "changes, message",
    [
        ({"control_defaults": {"yaw": 0.1}}, "not one of the controls"),
        ({"control_limits": {"yaw": [0, 1]}}, "not one of the controls"),
        ({"control_limits": {"pitch": [0.2, -0.2]}}, "low <= high"),
    ],
)
def test_control_defaults_and_limits_are_checked(changes, message):
    gimbal = {**_part("gimbal"), **changes}
    with pytest.raises(ValidationError, match=message):
        RocketSpec.model_validate(_with_part(gimbal))


def test_a_thrust_effector_has_no_position():
    gimbal = {**_part("gimbal"), "position": -1.2}
    with pytest.raises(ValidationError, match="Extra inputs"):
        RocketSpec.model_validate(_with_part(gimbal))


@pytest.mark.parametrize("position", [None, [0.0, 0.0, 0.3]])
def test_a_force_effector_is_placed_around_a_position_along_the_rocket(
    position,
):
    rcs = {**_part("rcs"), "position": position}
    with pytest.raises(ValidationError, match="give the position as a"):
        RocketSpec.model_validate(_with_part(rcs))


def test_control_fins_deflection_limits_are_ordered():
    control = {**_part("control-fins"), "deflection_limits": [0.2, -0.2]}
    with pytest.raises(ValidationError, match="low <= high"):
        RocketSpec.model_validate(_with_part(control))


def test_a_sensor_takes_the_settings_of_its_kind():
    barometer = _part("baro")
    barometer["settings"] = {"consider_gravity": True}
    with pytest.raises(ValidationError, match="Extra inputs"):
        RocketSpec.model_validate(_with_part(barometer))


def test_a_sensor_without_settings_has_rocketpys_defaults():
    gyro = {k: v for k, v in _part("imu-gyro").items() if k != "settings"}
    spec = RocketSpec.model_validate(_with_part(gyro))
    settings = spec.parts[-1].settings
    assert settings.orientation == (0, 0, 0)
    assert settings.measurement_range is None
    assert (settings.noise_density, settings.noise_variance) == (0, 1)
    assert settings.acceleration_sensitivity == 0


@pytest.mark.parametrize(
    "coefficients, message",
    [
        ({"cX": 0.1}, "pattern"),
        ({"cm_z": 0.1}, "pattern"),
        (
            {"cN": {"variables": ["alpha"], "points": [[0.0, 0.1, 0.2]]}},
            "2 values",
        ),
    ],
)
def test_generic_surface_coefficients_are_checked(coefficients, message):
    surface = {**_part("body-lift"), "coefficients": coefficients}
    with pytest.raises(ValidationError, match=message):
        RocketSpec.model_validate(_with_part(surface))


LINEAR_COEFFICIENTS = {
    "cN_alpha": {"variables": ["mach"], "points": [[0.0, 2.0], [1.0, 3.0]]},
    "cA_0": 0.4,
    "cm_q": -2.0,
    "cN_beta": 0.1,
}


def test_a_linear_generic_surface_takes_derivatives():
    surface = {
        **_part("body-lift"),
        "coefficients": LINEAR_COEFFICIENTS,
        "linear": True,
        "axisymmetric": True,
    }
    spec = RocketSpec.model_validate(_with_part(surface))
    built = spec.parts[-1]
    assert (built.linear, built.axisymmetric) == (True, True)
    assert sorted(built.coefficients) == sorted(LINEAR_COEFFICIENTS)
    _round_trips(spec)


def test_a_generic_surface_is_not_linear_and_not_axisymmetric():
    built = RocketSpec.model_validate(_with_part(_part("body-lift"))).parts[-1]
    assert (built.linear, built.axisymmetric) == (False, False)


def test_derivatives_are_refused_without_the_linear_model():
    surface = {**_part("body-lift"), "coefficients": LINEAR_COEFFICIENTS}
    with pytest.raises(ValidationError) as error:
        RocketSpec.model_validate(_with_part(surface))
    # cm_q is not named: a rate derivative is a name of both models.
    assert "cA_0, cN_alpha, cN_beta: the generic model" in str(error.value)


def test_coefficients_are_refused_with_the_linear_model():
    surface = {**_part("body-lift"), "linear": True}
    with pytest.raises(ValidationError, match="cN: the linear model"):
        RocketSpec.model_validate(_with_part(surface))


def test_only_the_linear_model_is_axisymmetric():
    surface = {**_part("body-lift"), "axisymmetric": True}
    with pytest.raises(ValidationError, match="Only the linear model"):
        RocketSpec.model_validate(_with_part(surface))


@pytest.mark.parametrize(
    "name", ["cN_gamma", "cN_alpha_q", "cl_", "cX_0", "cL_alpha2"]
)
def test_a_name_of_neither_model_is_refused(name):
    surface = {**_part("body-lift"), "coefficients": {name: 0.1}}
    with pytest.raises(ValidationError, match="pattern"):
        RocketSpec.model_validate(_with_part({**surface, "linear": True}))


def test_air_brakes_drag_is_a_table_of_level_mach_and_coefficient():
    brakes = _part("air-brakes")
    brakes["drag_coefficient_curve"] = {"points": [[0.0, 0.5]]}
    with pytest.raises(ValidationError):
        RocketSpec.model_validate(_with_part(brakes))


def test_the_three_eccentricities_are_given_together_or_apart():
    spec = RocketSpec.model_validate(
        _rocket(eccentricity={"cp": [0.001, 0], "thrust": [0, 0.002]})
    )
    assert spec.eccentricity.cp == (0.001, 0)
    assert spec.eccentricity.cm is None
    spec = RocketSpec.model_validate(
        _rocket(eccentricity={"cm": [0.001, 0], "thrust": [0, 0.002]})
    )
    assert spec.eccentricity.cm == (0.001, 0)
    assert spec.eccentricity.thrust == (0, 0.002)


def test_a_coefficient_table_takes_only_rocketpys_ways_of_reading_it():
    def model(**table):
        curve = {"variables": ["mach"], "points": [[0, 0.4], [1, 0.5]]}
        return {
            "kind": "coefficients",
            "coefficients": {"cA": {**curve, **table}},
            "reynolds_length": 2.5,
        }

    spec = RocketSpec.model_validate(
        _rocket(
            aerodynamics=model(interpolation="akima", extrapolation="zero")
        )
    )
    table = spec.aerodynamics.coefficients["cA"]
    assert (table.interpolation, table.extrapolation) == ("akima", "zero")
    assert spec.aerodynamics.reynolds_length == 2.5
    for wrong in ({"interpolation": "smooth"}, {"extrapolation": "linear"}):
        with pytest.raises(ValidationError):
            RocketSpec.model_validate(_rocket(aerodynamics=model(**wrong)))


def test_the_aerodynamics_of_a_whole_rocket_model():
    aerodynamics = {
        "kind": "coefficients",
        "file": {"name": "calisto_cfd.csv"},
        "coefficients": {"cA": 0.5, "cN_q": -1.0},
        "overwrite": True,
    }
    spec = RocketSpec.model_validate(_rocket(aerodynamics=aerodynamics))
    assert spec.aerodynamics.overwrite is True
    assert spec.aerodynamics.linear is False
    _round_trips(spec)


def test_a_linear_whole_rocket_model():
    aerodynamics = {
        "kind": "coefficients",
        "coefficients": LINEAR_COEFFICIENTS,
        "linear": True,
        "axisymmetric": True,
        "overwrite": True,
    }
    spec = RocketSpec.model_validate(_rocket(aerodynamics=aerodynamics))
    assert (spec.aerodynamics.linear, spec.aerodynamics.axisymmetric) == (
        True,
        True,
    )
    _round_trips(spec)


@pytest.mark.parametrize(
    "changes, message",
    [
        ({"coefficients": LINEAR_COEFFICIENTS}, "the generic model"),
        ({"coefficients": {"cA": 0.5}, "linear": True}, "the linear model"),
        ({"coefficients": {"cA": 0.5}, "axisymmetric": True}, "Only the"),
    ],
)
def test_a_whole_rocket_model_takes_the_names_of_its_model(changes, message):
    aerodynamics = {"kind": "coefficients", **changes}
    with pytest.raises(ValidationError, match=message):
        RocketSpec.model_validate(_rocket(aerodynamics=aerodynamics))


# Coefficients written as expressions


def _surface_with(coefficients: dict, controls=("flap",)) -> dict:
    return {
        **_part("body-lift"),
        "coefficients": coefficients,
        "controls": list(controls),
        "control_defaults": None,
        "control_limits": None,
    }


def _whole_rocket_with(coefficients: dict) -> dict:
    return _rocket(
        aerodynamics={"kind": "coefficients", "coefficients": coefficients}
    )


def _refusal(data: dict) -> dict:
    """The one error of ``data`` as a rocket, as pydantic gives it."""
    with pytest.raises(ValidationError) as error:
        RocketSpec.model_validate(data)
    (found,) = error.value.errors()
    return found


def test_the_three_forms_of_a_coefficient_are_told_apart_by_their_shape():
    coefficients = {
        "cA": 0.4,
        "cN": {"variables": ["alpha"], "points": [[-0.1, -1.0], [0.1, 1.0]]},
        "cm": {"expression": "-0.5 * alpha + 0.1 * flap"},
    }
    spec = RocketSpec.model_validate(_with_part(_surface_with(coefficients)))
    built = spec.parts[-1].coefficients
    assert built["cA"] == 0.4
    assert isinstance(built["cN"], CoefficientTable)
    assert isinstance(built["cm"], CoefficientExpression)
    assert built["cm"].expression == "-0.5 * alpha + 0.1 * flap"
    _round_trips(spec)


@pytest.mark.parametrize(
    "value",
    [{"curve": [[0, 1]]}, {}, [1, 2], None],
    ids=["an unknown object", "an empty object", "a list", "nothing"],
)
def test_a_coefficient_of_no_form_is_refused_in_one_message(value):
    found = _refusal(_with_part(_surface_with({"cN": value})))
    assert found["type"] == "coefficient_form"
    assert found["msg"] == (
        "Input should be a number, a table (with variables and points) or "
        "an expression (with expression)."
    )


def test_a_table_and_an_expression_are_refused_for_what_they_are():
    table = {"cN": {"variables": ["alpha"], "points": [[0.0, 0.1, 0.2]]}}
    found = _refusal(_with_part(_surface_with(table)))
    assert "2 values" in found["msg"]
    found = _refusal(_with_part(_surface_with({"cN": {"expression": 3}})))
    assert found["type"] == "string_type"


@pytest.mark.parametrize(
    "text",
    [
        "0.4 + 0.1 * mach**2",
        "2 * alpha if mach < 1 else 1.5 * alpha",
        "flap * (1 - mach / 4) + reynolds / 1e7",
        "sin(alpha_deg * pi / 180) + phi",
        "0.3",
    ],
)
def test_an_expression_a_surface_accepts(text):
    surface = _surface_with({"cN": {"expression": text}})
    spec = RocketSpec.model_validate(_with_part(surface))
    assert spec.parts[-1].coefficients["cN"].expression == text


@pytest.mark.parametrize(
    "text, controls, said",
    [
        ("2 * x", ("flap",), "uses 'x', which is not known."),
        ("2 * alpha +", ("flap",), "cannot be read at its end"),
        ("alpha[0]", ("flap",), "indexing with [ ] is not allowed"),
        ("2 * flap", (), "uses 'flap', which is not known."),
        (
            "2 * alpha",
            ("e",),
            "the control 'e' is named like the constant e",
        ),
    ],
    ids=[
        "an unknown name",
        "a syntax error",
        "indexing",
        "a control the surface does not have",
        "a control named like a word of the expression",
    ],
)
def test_an_expression_a_surface_refuses_is_refused_on_its_coefficient(
    text, controls, said
):
    surface = _surface_with({"cA": 0.1, "cN": {"expression": text}}, controls)
    found = _refusal(_with_part(surface))
    assert found["loc"][-2:] == ("coefficients", "cN")
    assert found["msg"].startswith("The expression of cN ")
    assert said in found["msg"]


def test_the_whole_rocket_model_accepts_an_expression():
    spec = RocketSpec.model_validate(
        _whole_rocket_with({"cA": {"expression": "0.3 + 0.1 * mach**2"}})
    )
    assert spec.aerodynamics.coefficients["cA"].expression == (
        "0.3 + 0.1 * mach**2"
    )
    _round_trips(spec)


@pytest.mark.parametrize(
    "text, said",
    [
        ("0.3 + flap", "uses 'flap', which is not known."),
        ("0.3 + * mach", "cannot be read at character"),
    ],
    ids=["a control, which it has none of", "a syntax error"],
)
def test_the_whole_rocket_model_refuses_an_expression_on_its_coefficient(
    text, said
):
    found = _refusal(_whole_rocket_with({"cA": {"expression": text}}))
    assert found["loc"][-2:] == ("coefficients", "cA")
    assert found["msg"].startswith("The expression of cA ")
    assert said in found["msg"]


def test_a_coefficient_refused_is_placed_on_its_key():
    from engine.specs.case import FlightCase, problems_from_validation
    from tests.unit.test_specs.calisto import CALISTO_CASE

    case = copy.deepcopy(CALISTO_CASE)
    expression = _surface_with({"cN": {"expression": "2 * x"}})
    table = {
        **_surface_with({"cA": {"variables": ["mach"], "points": [[0.0]]}}),
        "id": "vanes",
        "name": "Vanes",
    }
    case["rocket"]["parts"] += [expression, table]
    case["rocket"]["aerodynamics"] = {
        "kind": "coefficients",
        "coefficients": {"cA": {"expression": "flap"}},
    }
    with pytest.raises(ValidationError) as error:
        FlightCase.model_validate(case)
    found = problems_from_validation(error.value, case)
    assert {(p.part, p.field) for p in found} == {
        ("body-lift", "coefficients.cN"),
        ("vanes", "coefficients.cA"),
        (None, "aerodynamics.coefficients.cA"),
    }
    by_field = {p.field: p.message for p in found}
    assert by_field["coefficients.cN"].startswith(
        "The expression of cN uses 'x'"
    )
    assert by_field["aerodynamics.coefficients.cA"].startswith(
        "The expression of cA uses 'flap'"
    )


@pytest.mark.parametrize(
    "inertia", [[6.321, 6.321, 0.034], [6.321, 6.321, 0.034, 0.1, 0.0, 0.0]]
)
def test_the_inertia_has_three_or_six_values(inertia):
    spec = RocketSpec.model_validate(_rocket(inertia=inertia))
    assert len(spec.inertia) == len(inertia)


@pytest.mark.parametrize("inertia", [[6.321, 6.321], [6.321, 6.321, 0.034, 0]])
def test_an_inertia_of_another_length_is_rejected(inertia):
    with pytest.raises(ValidationError):
        RocketSpec.model_validate(_rocket(inertia=inertia))


def test_an_unknown_part_kind_is_rejected():
    part = {"id": "x", "name": "x", "kind": "wing"}
    with pytest.raises(ValidationError, match="The kind of a part must be"):
        RocketSpec.model_validate(_with_part(part))


def test_every_part_needs_an_id_and_a_name():
    for field in ("id", "name"):
        tail = {k: v for k, v in _part("tail").items() if k != field}
        with pytest.raises(ValidationError, match=field):
            RocketSpec.model_validate(_rocket([tail]))


@pytest.mark.parametrize(
    "data",
    [
        _rocket(nose={"length": 0.5}),
        _with_part({**_part("main"), "color": "orange"}),
        _with_part({**_part("baro"), "settings": {"bias": 1}}),
    ],
    ids=["rocket", "part", "sensor settings"],
)
def test_an_unknown_field_is_rejected(data):
    with pytest.raises(ValidationError, match="Extra inputs"):
        RocketSpec.model_validate(data)
