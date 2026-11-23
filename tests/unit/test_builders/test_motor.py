"""The motor spec into RocketPy's motor of its kind, with its tanks."""

import copy
import inspect

import pytest
import rocketpy
from rocketpy import (
    Fluid,
    GenericMotor,
    HybridMotor,
    LiquidMotor,
    MassBasedTank,
    MassFlowRateBasedTank,
    SolidMotor,
    TankGeometry,
)

from engine.builders.motor import (
    ARGUMENTS_BY_KIND,
    TANK_ARGUMENTS_BY_KIND,
    build_motor,
)
from engine.models.sub.tanks import TankKinds
from engine.specs.common import BuildError
from engine.specs.motor import MotorSpec
from tests.unit.test_specs.calisto import CALISTO_CASE

SOLID = CALISTO_CASE["motor"]

_THRUST = [[0.0, 0.0], [0.2, 1200.0], [2.5, 900.0], [3.0, 0.0]]
_DRY = {
    "dry_mass": 1.2,
    "dry_inertia": [0.1, 0.1, 0.01],
    "center_of_dry_mass_position": 0.5,
}
_TANK = {
    "name": "Oxidizer tank",
    "geometry": [[[0.0, 0.3], 0.05]],
    "flux_time": [0.0, 3.0],
    "position": 1.0,
    "gas": {"name": "nitrogen", "density": 1.2},
    "liquid": {"name": "nitrous oxide", "density": 1000.0},
}
MASS_TANK = {
    **_TANK,
    "tank_kind": "MASS",
    "liquid_mass": 1.5,
    "gas_mass": 0.001,
}
# 1.5 kg of liquid, of which 1.2 kg leave during the 3 s burn.
MASS_FLOW_TANK = {
    **_TANK,
    "tank_kind": "MASS_FLOW",
    "initial_liquid_mass": 1.5,
    "initial_gas_mass": 0.001,
    "liquid_mass_flow_rate_in": 0.0,
    "gas_mass_flow_rate_in": 0.0,
    "liquid_mass_flow_rate_out": 0.4,
    "gas_mass_flow_rate_out": 0.0,
}

HYBRID = {
    "motor_kind": "HYBRID",
    "thrust_source": _THRUST,
    "nozzle_radius": 0.03,
    "throat_radius": 0.012,
    "grain_number": 1,
    "grain_density": 920,
    "grain_outer_radius": 0.04,
    "grain_initial_inner_radius": 0.015,
    "grain_initial_height": 0.3,
    "grain_separation": 0.0,
    "grains_center_of_mass_position": 0.3,
    "tanks": [MASS_TANK],
    **_DRY,
}
LIQUID = {
    "motor_kind": "LIQUID",
    "thrust_source": _THRUST,
    "nozzle_radius": 0.03,
    "tanks": [MASS_FLOW_TANK],
    **_DRY,
}
GENERIC = {
    "motor_kind": "GENERIC",
    "thrust_source": _THRUST,
    "burn_time": 3.0,
    "nozzle_radius": 0.03,
    "chamber_radius": 0.05,
    "chamber_height": 0.5,
    "chamber_position": 0.3,
    "propellant_initial_mass": 2.5,
    **_DRY,
}


def _spec(data: dict, **changes) -> MotorSpec:
    return MotorSpec.model_validate({**copy.deepcopy(data), **changes})


def _rocketpy_tank(kind=MassBasedTank, **arguments):
    return kind(
        name="Oxidizer tank",
        geometry=TankGeometry(geometry_dict={(0.0, 0.3): 0.05}),
        flux_time=(0.0, 3.0),
        gas=Fluid(name="nitrogen", density=1.2),
        liquid=Fluid(name="nitrous oxide", density=1000.0),
        **arguments,
    )


def _rocketpy_solid():
    return SolidMotor(
        thrust_source=[(0.0, 2200.0), (3.9, 2200.0)],
        burn_time=3.9,
        nozzle_radius=0.033,
        dry_mass=1.815,
        dry_inertia=(0.125, 0.125, 0.002),
        center_of_dry_mass_position=0.317,
        grain_number=5,
        grain_density=1815,
        grain_outer_radius=0.033,
        grain_initial_inner_radius=0.015,
        grain_initial_height=0.12,
        grain_separation=0.005,
        grains_center_of_mass_position=0.397,
    )


def _rocketpy_hybrid():
    motor = HybridMotor(
        thrust_source=_THRUST,
        nozzle_radius=0.03,
        throat_radius=0.012,
        grain_number=1,
        grain_density=920,
        grain_outer_radius=0.04,
        grain_initial_inner_radius=0.015,
        grain_initial_height=0.3,
        grain_separation=0.0,
        grains_center_of_mass_position=0.3,
        **_DRY,
    )
    motor.add_tank(_rocketpy_tank(liquid_mass=1.5, gas_mass=0.001), 1.0)
    return motor


def _rocketpy_liquid():
    motor = LiquidMotor(thrust_source=_THRUST, nozzle_radius=0.03, **_DRY)
    tank = _rocketpy_tank(
        MassFlowRateBasedTank,
        initial_liquid_mass=1.5,
        initial_gas_mass=0.001,
        liquid_mass_flow_rate_in=0.0,
        gas_mass_flow_rate_in=0.0,
        liquid_mass_flow_rate_out=0.4,
        gas_mass_flow_rate_out=0.0,
    )
    motor.add_tank(tank, 1.0)
    return motor


def _rocketpy_generic():
    return GenericMotor(
        thrust_source=_THRUST,
        burn_time=3.0,
        nozzle_radius=0.03,
        chamber_radius=0.05,
        chamber_height=0.5,
        chamber_position=0.3,
        propellant_initial_mass=2.5,
        **_DRY,
    )


KINDS = {
    "SOLID": (SOLID, _rocketpy_solid),
    "HYBRID": (HYBRID, _rocketpy_hybrid),
    "LIQUID": (LIQUID, _rocketpy_liquid),
    "GENERIC": (GENERIC, _rocketpy_generic),
}


def _only_problem(spec: MotorSpec):
    with pytest.raises(BuildError) as error:
        build_motor(spec)
    (found,) = error.value.problems
    assert found.stage == "motor"
    assert found.part is None
    assert found.severity == "error"
    return found


@pytest.mark.parametrize("kind", KINDS)
def test_each_kind_is_the_motor_rocketpy_builds(kind):
    data, rocketpy_motor = KINDS[kind]
    built = build_motor(_spec(data))
    expected = rocketpy_motor()
    assert type(built) is type(expected)
    assert built.total_impulse == pytest.approx(expected.total_impulse)
    assert built.propellant_initial_mass == pytest.approx(
        expected.propellant_initial_mass
    )
    assert built.burn_out_time == pytest.approx(expected.burn_out_time)
    assert built.dry_mass == pytest.approx(expected.dry_mass)
    # Not RocketPy's defaults, which would match by chance.
    assert built.total_impulse > 0 and built.propellant_initial_mass > 0


@pytest.mark.parametrize("kind", ARGUMENTS_BY_KIND)
def test_each_kind_is_given_only_arguments_its_class_takes(kind):
    motor_class = {
        "SOLID": SolidMotor,
        "HYBRID": HybridMotor,
        "LIQUID": LiquidMotor,
        "GENERIC": GenericMotor,
    }[kind]
    taken = inspect.signature(motor_class).parameters
    assert set(ARGUMENTS_BY_KIND[kind]) <= set(taken)
    assert set(ARGUMENTS_BY_KIND[kind]) <= set(MotorSpec.model_fields)


@pytest.mark.parametrize("kind", list(TankKinds))
def test_each_tank_kind_is_given_only_arguments_its_class_takes(kind):
    tank_class = {
        TankKinds.LEVEL: rocketpy.LevelBasedTank,
        TankKinds.MASS: rocketpy.MassBasedTank,
        TankKinds.MASS_FLOW: rocketpy.MassFlowRateBasedTank,
        TankKinds.ULLAGE: rocketpy.UllageBasedTank,
    }[kind]
    taken = inspect.signature(tank_class).parameters
    assert set(TANK_ARGUMENTS_BY_KIND[kind]) <= set(taken)


def test_fields_of_other_kinds_are_left_out():
    """A liquid motor given grains, a chamber and a throat: RocketPy's
    LiquidMotor would refuse any of them."""
    data = {
        **LIQUID,
        **{key: value for key, value in HYBRID.items() if "grain" in key},
        "throat_radius": 0.012,
        "only_radial_burn": True,
        "chamber_radius": 0.05,
        "chamber_height": 0.5,
        "chamber_position": 0.3,
        "propellant_initial_mass": 2.5,
    }
    built = build_motor(_spec(data))
    assert type(built) is LiquidMotor
    assert built.propellant_initial_mass == pytest.approx(1.501)


def test_the_tanks_of_a_solid_motor_are_left_out():
    built = build_motor(_spec(SOLID, tanks=[MASS_TANK]))
    assert type(built) is SolidMotor
    assert built.propellant_initial_mass == pytest.approx(
        _rocketpy_solid().propellant_initial_mass
    )


def test_where_the_thrust_came_from_is_not_used():
    built = build_motor(
        _spec(
            SOLID,
            thrust_from={"kind": "file", "name": "Cesaroni_M1670.eng"},
        )
    )
    assert built.total_impulse == pytest.approx(8580.0)


def test_a_burn_time_given_as_start_and_out():
    built = build_motor(_spec(GENERIC, burn_time=[0.2, 2.5]))
    assert built.burn_time == (0.2, 2.5)
    assert built.burn_start_time == 0.2
    assert built.burn_out_time == 2.5
    # The trapezoid from 1200 N at 0.2 s to 900 N at 2.5 s.
    assert built.total_impulse == pytest.approx(2415.0)


def test_six_inertia_values():
    inertia = [0.1, 0.11, 0.01, 0.002, 0.003, 0.004]
    built = build_motor(_spec(LIQUID, dry_inertia=inertia))
    assert (
        built.dry_I_11,
        built.dry_I_22,
        built.dry_I_33,
        built.dry_I_12,
        built.dry_I_13,
        built.dry_I_23,
    ) == tuple(inertia)


def test_three_inertia_values_have_no_products():
    built = build_motor(_spec(SOLID))
    assert (built.dry_I_11, built.dry_I_22, built.dry_I_33) == (
        0.125,
        0.125,
        0.002,
    )
    assert (built.dry_I_12, built.dry_I_13, built.dry_I_23) == (0, 0, 0)


def test_a_generic_motor_without_dry_values_takes_rocketpys_defaults():
    data = {key: value for key, value in GENERIC.items() if key not in _DRY}
    built = build_motor(_spec(data))
    assert built.dry_mass == 0
    assert (built.dry_I_11, built.dry_I_22, built.dry_I_33) == (0, 0, 0)
    assert built.center_of_dry_mass_position == 0.3  # the chamber's


@pytest.mark.parametrize("only_radial_burn", [None, True, False])
def test_only_radial_burn_is_rocketpys_default_unless_given(only_radial_burn):
    built = build_motor(_spec(SOLID, only_radial_burn=only_radial_burn))
    assert built.only_radial_burn is bool(only_radial_burn)


def test_the_other_motor_arguments_reach_rocketpy():
    built = build_motor(
        _spec(
            SOLID,
            nozzle_position=-0.05,
            throat_radius=0.02,
            interpolation_method="spline",
            coordinate_system_orientation="combustion_chamber_to_nozzle",
            reference_pressure=101325,
        )
    )
    assert built.nozzle_position == -0.05
    assert built.throat_radius == 0.02
    assert built.interpolate == "spline"
    assert built.coordinate_system_orientation == (
        "combustion_chamber_to_nozzle"
    )
    assert built.reference_pressure == 101325


def test_a_reshaped_thrust_curve():
    built = build_motor(_spec(SOLID, reshape_thrust_curve=[3.5, 9000.0]))
    assert built.burn_out_time == pytest.approx(3.5)
    assert built.total_impulse == pytest.approx(9000.0)


@pytest.mark.parametrize(
    "tank",
    [
        {**_TANK, "tank_kind": "LEVEL", "liquid_height": 0.15},
        MASS_TANK,
        MASS_FLOW_TANK,
        {**_TANK, "tank_kind": "ULLAGE", "ullage": 0.001},
    ],
    ids=lambda tank: tank["tank_kind"],
)
def test_each_tank_kind_is_built_at_its_position(tank):
    built = build_motor(_spec(LIQUID, tanks=[tank]))
    (positioned,) = built.positioned_tanks
    expected_class = {
        "LEVEL": rocketpy.LevelBasedTank,
        "MASS": rocketpy.MassBasedTank,
        "MASS_FLOW": rocketpy.MassFlowRateBasedTank,
        "ULLAGE": rocketpy.UllageBasedTank,
    }[tank["tank_kind"]]
    assert type(positioned["tank"]) is expected_class
    assert positioned["tank"].name == "Oxidizer tank"
    assert positioned["position"] == 1.0
    assert isinstance(positioned["tank"].liquid, Fluid)
    assert positioned["tank"].liquid.density == 1000.0
    assert positioned["tank"].gas.name == "nitrogen"


def test_a_hybrid_motor_with_two_tanks():
    second = {**MASS_TANK, "name": "Second tank", "position": 1.4}
    built = build_motor(_spec(HYBRID, tanks=[MASS_TANK, second]))
    expected = _rocketpy_hybrid()
    expected.add_tank(_rocketpy_tank(liquid_mass=1.5, gas_mass=0.001), 1.4)
    assert [p["position"] for p in built.positioned_tanks] == [1.0, 1.4]
    assert [p["tank"].name for p in built.positioned_tanks] == [
        "Oxidizer tank",
        "Second tank",
    ]
    # Both tanks' fluids. (RocketPy's ``propellant_initial_mass`` of a hybrid
    # is cached when its first tank is added, so it is not compared.)
    assert built.propellant_mass(0) == pytest.approx(
        expected.propellant_mass(0)
    )
    assert built.propellant_mass(0) == pytest.approx(
        _rocketpy_hybrid().propellant_mass(0) + 1.501
    )


def test_a_tank_rocketpy_refuses_is_a_problem():
    overfilled = {**MASS_TANK, "liquid_mass": 50.0}
    found = _only_problem(_spec(LIQUID, tanks=[MASS_TANK, overfilled]))
    assert found.field == "tanks"
    assert found.message.startswith(
        "Tank 2: The tank 'Oxidizer tank' is overfilled."
    )
    assert "\n" not in found.message and "\t" not in found.message


def test_a_tank_without_the_values_of_its_kind_is_a_problem():
    tank = {**_TANK, "tank_kind": "MASS", "liquid_mass": 1.5}
    found = _only_problem(_spec(HYBRID, tanks=[tank]))
    assert found.field == "tanks"
    assert found.message == "Tank 1: a MASS tank needs gas_mass."


def test_a_tank_geometry_with_a_range_twice_is_a_problem():
    tank = {**MASS_TANK, "geometry": [[[0.0, 0.3], 0.05], [[0.0, 0.3], 0.06]]}
    found = _only_problem(_spec(LIQUID, tanks=[tank]))
    assert found.field == "tanks"
    assert found.message.startswith("Tank 1: each (start, end) range")


@pytest.mark.parametrize(
    "thrust_source",
    [[[1.0, 100.0]], [[1.0, 100.0], [1.0, 200.0]]],
    ids=["one point", "one time"],
)
def test_a_thrust_curve_that_lasts_no_time_is_a_problem(thrust_source):
    found = _only_problem(_spec(SOLID, thrust_source=thrust_source))
    assert found.field == "thrust_source"


def test_a_reshape_that_lasts_no_time_is_a_problem():
    found = _only_problem(_spec(SOLID, reshape_thrust_curve=[0.0, 9000.0]))
    assert found.field == "reshape_thrust_curve"


@pytest.mark.parametrize(
    "burn_time", [[4.0, 6.0], [0.0, 0.5]], ids=["after", "before"]
)
def test_a_burn_that_misses_the_thrust_curve_is_a_problem(burn_time):
    """Shown on a generic motor: a solid one never finishes building, and
    the check comes before the kind matters."""
    found = _only_problem(
        _spec(
            GENERIC,
            thrust_source=[[1.0, 1000.0], [3.0, 1000.0]],
            burn_time=burn_time,
        )
    )
    assert found.field == "burn_time"
    assert "runs from 1 s to 3 s" in found.message


def test_a_burn_past_the_end_of_the_curve_is_rocketpys_to_clip():
    with pytest.warns(UserWarning, match="out of thrust source time range"):
        built = build_motor(_spec(GENERIC, burn_time=[0.0, 5.0]))
    assert built.total_impulse == pytest.approx(
        _rocketpy_generic().total_impulse
    )


def test_a_motor_rocketpy_refuses_is_a_problem(monkeypatch):
    def refuse(self, *args, **kwargs):
        raise ValueError("Dry mass must be specified.")

    monkeypatch.setattr(SolidMotor, "__init__", refuse)
    found = _only_problem(_spec(SOLID))
    assert found.field is None
    assert found.message == "Dry mass must be specified."


def test_an_error_that_is_not_a_refusal_is_left_as_it_is(monkeypatch):
    def broken(self, *args, **kwargs):
        raise TypeError("a bug, not a value refused")

    monkeypatch.setattr(GenericMotor, "__init__", broken)
    with pytest.raises(TypeError, match="a bug"):
        build_motor(_spec(GENERIC))
