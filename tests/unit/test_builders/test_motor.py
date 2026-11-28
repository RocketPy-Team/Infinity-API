"""The motor spec into RocketPy's motor of its kind, with its tanks."""

import copy
import inspect
import math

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
    ROCKETPY_THRUST_SAMPLES,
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


# ---- tank shapes, tables and densities ----

# A tank of each shape, without ``geometry``.
_SHAPELESS = {
    key: value for key, value in MASS_TANK.items() if key != "geometry"
}
SPHERE = {**_SHAPELESS, "tank_shape": "SPHERE", "radius": 0.1}
CAPPED = {
    **_SHAPELESS,
    "tank_shape": "CYLINDER",
    "radius": 0.05,
    "height": 0.5,
    "spherical_caps": True,
}
CYLINDER = {
    **_SHAPELESS,
    "tank_shape": "CYLINDER",
    "radius": 0.05,
    "height": 0.6,
}
# Two cones on a cylinder; its heights start at 0.2 m of its own frame.
PROFILE = {
    **_SHAPELESS,
    "tank_shape": "PROFILE",
    "profile": [[0.2, 0.02], [0.3, 0.05], [0.6, 0.05], [0.7, 0.02]],
}
# Nitrous oxide's density at every temperature at every pressure (a grid),
# made up and linear: 1100 kg/m^3 at 250 K, 3 kg/m^3 less a kelvin, 1e-6
# kg/m^3 more a pascal.
GRID = [
    [t, p, 1100 - 3 * (t - 250) + 1e-6 * p]
    for t in (250.0, 290.0, 330.0)
    for p in (1e5, 3e6, 6e6)
]


def _grid_density(temperature, pressure):
    return 1100 - 3 * (temperature - 250) + 1e-6 * pressure


def _built_tank(tank: dict, **changes):
    built = build_motor(_spec(LIQUID, tanks=[{**tank, **changes}]))
    (positioned,) = built.positioned_tanks
    return positioned["tank"]


def _frustums(rows):
    return sum(
        math.pi * (h1 - h0) / 3 * (r0 * r0 + r0 * r1 + r1 * r1)
        for (h0, r0), (h1, r1) in zip(rows, rows[1:])
    )


def test_a_cylinder_is_rocketpys_cylindrical_tank():
    tank = _built_tank(CYLINDER)
    assert type(tank.geometry) is rocketpy.CylindricalTank
    # Its zero is its middle.
    assert (tank.geometry.bottom, tank.geometry.top) == (-0.3, 0.3)
    assert tank.geometry.total_volume == pytest.approx(math.pi * 0.05**2 * 0.6)


def test_a_cylinder_with_caps(capsys):
    tank = _built_tank(CAPPED)
    assert type(tank.geometry) is rocketpy.CylindricalTank
    assert tank.geometry.has_caps
    assert (tank.geometry.bottom, tank.geometry.top) == (-0.25, 0.25)
    # A cylinder 0.4 m high and a sphere of its radius.
    volume = math.pi * 0.05**2 * 0.4 + 4 / 3 * math.pi * 0.05**3
    assert tank.geometry.total_volume == pytest.approx(volume, rel=1e-5)
    # RocketPy's note about the caps is not printed.
    assert capsys.readouterr().out == ""


def test_a_sphere_is_rocketpys_spherical_tank():
    tank = _built_tank(SPHERE)
    assert type(tank.geometry) is rocketpy.SphericalTank
    assert (tank.geometry.bottom, tank.geometry.top) == (-0.1, 0.1)
    assert tank.geometry.total_volume == pytest.approx(
        4 / 3 * math.pi * 0.1**3, rel=1e-5
    )


def test_a_profile_is_read_linearly_in_its_own_frame():
    tank = _built_tank(PROFILE)
    geometry = tank.geometry
    assert type(geometry) is TankGeometry
    # Not shifted: its heights are the tank's own.
    assert (geometry.bottom, geometry.top) == (0.2, 0.7)
    assert geometry.radius(0.25) == pytest.approx(0.035, rel=1e-3)
    assert geometry.radius(0.45) == pytest.approx(0.05)
    assert geometry.total_volume == pytest.approx(
        _frustums(PROFILE["profile"]), rel=1e-3
    )
    # Between the rows of 1.5 kg of liquid: 1.5 L is above the lower cone.
    lower_cone = _frustums(PROFILE["profile"][:2])
    level = 0.3 + (1.5e-3 - lower_cone) / (math.pi * 0.05**2)
    assert tank.liquid_height(0) == pytest.approx(level, rel=1e-3)


def test_a_geometry_of_stretches_still_builds():
    tank = _built_tank(
        MASS_TANK, geometry=[[[0.3, 0.6], 0.04], [[0.0, 0.3], 0.05]]
    )
    assert (tank.geometry.bottom, tank.geometry.top) == (0.0, 0.6)
    assert tank.geometry.total_volume == pytest.approx(
        math.pi * 0.3 * (0.05**2 + 0.04**2), rel=5e-3
    )


def test_stretches_that_meet_within_a_nanometre_are_joined():
    tank = _built_tank(
        MASS_TANK,
        geometry=[[[0.0, 0.1 + 0.2], 0.05], [[0.3, 0.6], 0.05]],
    )
    assert tank.geometry.total_volume == pytest.approx(math.pi * 0.05**2 * 0.6)


def test_a_shape_wins_over_a_geometry():
    tank = _built_tank(SPHERE, geometry=[[[0.0, 0.3], 0.05]])
    assert type(tank.geometry) is rocketpy.SphericalTank


def test_a_liquid_mass_that_follows_its_table():
    tank = _built_tank(CYLINDER, liquid_mass=[[0.0, 2.0], [3.0, 0.5]])
    area = math.pi * 0.05**2
    for time, mass in ((0.0, 2.0), (1.5, 1.25), (3.0, 0.5)):
        assert tank.liquid_mass(time) == pytest.approx(mass)
        assert tank.liquid_height(time) == pytest.approx(
            -0.3 + mass / 1000 / area
        )


def test_a_level_that_follows_its_table():
    tank = _built_tank(
        {**CYLINDER, "tank_kind": "LEVEL"},
        liquid_height=[[0.0, 0.2], [3.0, -0.25]],
    )
    area = math.pi * 0.05**2
    for time, level in ((0.0, 0.2), (1.5, -0.025), (3.0, -0.25)):
        assert tank.liquid_height(time) == pytest.approx(level)
        assert tank.liquid_mass(time) == pytest.approx(
            1000 * area * (level + 0.3)
        )


def test_an_ullage_that_follows_its_table():
    tank = _built_tank(
        {**CYLINDER, "tank_kind": "ULLAGE"},
        ullage=[[0.0, 0.001], [3.0, 0.004]],
    )
    volume = math.pi * 0.05**2 * 0.6
    assert tank.gas_volume(1.5) == pytest.approx(0.0025)
    assert tank.liquid_volume(0) == pytest.approx(volume - 0.001)


def test_a_mass_flow_rate_table_is_integrated():
    tank = _built_tank(
        {**MASS_FLOW_TANK, "geometry": [[[0.0, 0.6], 0.05]]},
        liquid_mass_flow_rate_out=[[0.0, 0.6], [3.0, 0.2]],
    )
    # 1.5 kg less the trapezoid of the flow out.
    assert tank.liquid_mass(3.0) == pytest.approx(1.5 - 1.2, rel=1e-6)


def test_the_temperature_and_pressure_reach_rocketpy():
    tank = _built_tank(
        CYLINDER,
        liquid={"name": "nitrous oxide", "density": GRID},
        temperature=[[0.0, 280.0], [3.0, 300.0]],
        pressure=5e6,
    )
    assert tank.temperature(1.5) == pytest.approx(290.0)
    assert tank.pressure(1.5) == pytest.approx(5e6)
    density = tank.liquid.get_time_variable_density(
        tank.temperature, tank.pressure
    )
    # Read linearly on the grid.
    assert density(0.0) == pytest.approx(_grid_density(280, 5e6))
    assert density(3.0) == pytest.approx(_grid_density(300, 5e6))
    assert tank.liquid_volume(3.0) == pytest.approx(
        1.5 / _grid_density(300, 5e6)
    )


def test_a_density_table_without_a_state_is_read_at_rocketpys_defaults():
    tank = _built_tank(
        CYLINDER, liquid={"name": "nitrous oxide", "density": GRID}
    )
    assert tank.liquid_volume(0) == pytest.approx(
        1.5 / _grid_density(273.15, 101325)
    )


def test_a_density_number_stays_a_number():
    tank = _built_tank(CYLINDER)
    assert tank.liquid.density == 1000.0


def _tank_problem(tank: dict, **changes):
    found = _only_problem(
        _spec(LIQUID, tanks=[MASS_TANK, {**tank, **changes}])
    )
    assert found.message.startswith("Tank 2: ")
    return found


_SCATTERED = [[270.0, 1e5, 1000.0], [300.0, 1e5, 900.0], [285.0, 5e6, 980.0]]


@pytest.mark.parametrize(
    "tank, changes, field, words",
    [
        (_SHAPELESS, {}, "tank_shape", "give it a shape"),
        (CYLINDER, {"radius": None}, "radius", "needs its radius"),
        (CYLINDER, {"height": None}, "height", "needs its height"),
        (SPHERE, {"radius": None}, "radius", "needs its radius"),
        (CAPPED, {"height": 0.1}, "height", "taller than twice its radius"),
        (CAPPED, {"height": 0.08}, "height", "taller than twice its radius"),
        (PROFILE, {"profile": None}, "profile", "at least two rows"),
        (PROFILE, {"profile": [[0, 0.05]]}, "profile", "at least two rows"),
        (
            PROFILE,
            {"profile": [[0, 0.05], [0.3, 0.05], [0.3, 0.04]]},
            "profile",
            "row 3 (0.3 m) comes after 0.3 m",
        ),
        (
            PROFILE,
            {"profile": [[0, 0.05], [0.3, -0.01]]},
            "profile",
            "row 2 of its profile has a negative radius",
        ),
        (
            PROFILE,
            {"profile": [[0, 0.0], [0.3, 0.0]]},
            "profile",
            "no width anywhere",
        ),
        (
            PROFILE,
            {"profile": [[0, 0.05], [0.2, 0.0], [0.3, 0.0], [0.5, 0.05]]},
            "profile",
            "rows 2 and 3 of its profile both have a radius of zero",
        ),
        (MASS_TANK, {"geometry": []}, "geometry", "at least one stretch"),
        (
            MASS_TANK,
            {"geometry": [[[0.0, 0.0], 0.05]]},
            "geometry",
            "must end after it starts",
        ),
        (
            MASS_TANK,
            {"geometry": [[[0.0, 0.3], 0.0]]},
            "geometry",
            "has a radius of zero",
        ),
        (
            MASS_TANK,
            {"geometry": [[[0.0, 0.3], -0.05]]},
            "geometry",
            "negative radius",
        ),
        (
            MASS_TANK,
            {"geometry": [[[0.0, 0.3], 0.05], [[0.2, 0.6], 0.05]]},
            "geometry",
            "overlap from 0.2 m to 0.3 m",
        ),
        (
            MASS_TANK,
            {"geometry": [[[0.0, 0.3], 0.05], [[0.5, 0.8], 0.05]]},
            "geometry",
            "a gap from 0.3 m to 0.5 m",
        ),
        (MASS_TANK, {"flux_time": [3.0, 0.0]}, "flux_time", "must end after"),
        (MASS_TANK, {"flux_time": [1.0, 1.0]}, "flux_time", "must end after"),
        (MASS_TANK, {"discretize": 1}, "discretize", "from 2 to 10000"),
        (MASS_TANK, {"discretize": 0}, "discretize", "from 2 to 10000"),
        (
            MASS_TANK,
            {"liquid_mass": [[1.0, 1.5]]},
            "liquid_mass",
            "at least two rows",
        ),
        (
            MASS_TANK,
            {"liquid_mass": [[0.0, 1.5], [2.0, 1.0], [1.0, 0.5]]},
            "liquid_mass",
            "row 3 (1 s) comes after 2 s",
        ),
        (
            MASS_TANK,
            {"liquid_mass": [[0.0, 1.5], [0.0, 1.0]]},
            "liquid_mass",
            "must grow",
        ),
        (
            MASS_FLOW_TANK,
            {"liquid_mass_flow_rate_out": [[0.0, 0.4]]},
            "liquid_mass_flow_rate_out",
            "at least two rows",
        ),
        (
            {**MASS_TANK, "tank_kind": "LEVEL", "liquid_height": 0.1},
            {"liquid_height": [[0.0, 0.1], [0.0, 0.2]]},
            "liquid_height",
            "must grow",
        ),
        (
            {**MASS_TANK, "tank_kind": "ULLAGE", "ullage": 0.001},
            {"ullage": [[1.0, 0.001]]},
            "ullage",
            "at least two rows",
        ),
        (
            MASS_TANK,
            {"temperature": [[0.0, 300.0]]},
            "temperature",
            "two rows",
        ),
        (
            MASS_TANK,
            {"pressure": [[1.0, 1e5], [0.5, 2e5]]},
            "pressure",
            "must grow",
        ),
        (
            MASS_TANK,
            {"liquid": {"name": "n2o", "density": 0.0}},
            "liquid.density",
            "greater than zero",
        ),
        (
            MASS_TANK,
            {"gas": {"name": "n2", "density": -1.0}},
            "gas.density",
            "greater than zero",
        ),
        (
            MASS_TANK,
            {"liquid": {"name": "n2o", "density": _SCATTERED[:2]}},
            "liquid.density",
            "at least three rows",
        ),
        (
            MASS_TANK,
            {
                "liquid": {
                    "name": "n2o",
                    "density": [
                        [270, 1e5, 1000],
                        [285, 1e5, 950],
                        [300, 1e5, 900],
                    ],
                }
            },
            "liquid.density",
            "all lie on one line",
        ),
        (
            MASS_TANK,
            {
                "liquid": {
                    "name": "n2o",
                    "density": [
                        [270, 1e5, 1000],
                        [285, 3.05e6, 950],
                        [300, 6e6, 900],
                    ],
                }
            },
            "liquid.density",
            "all lie on one line",
        ),
        (
            MASS_TANK,
            {
                "liquid": {
                    "name": "n2o",
                    "density": _SCATTERED + [[300.0, 1e5, 901.0]],
                }
            },
            "liquid.density",
            "rows 2 and 4",
        ),
        (
            MASS_TANK,
            {
                "liquid": {
                    "name": "n2o",
                    "density": _SCATTERED + [[290.0, 2e6, 0.0]],
                }
            },
            "liquid.density",
            "row 4 of the liquid's density table has a density of 0",
        ),
        (
            MASS_TANK,
            {
                "liquid": {"name": "n2o", "density": _SCATTERED},
                "temperature": 271.0,
                "pressure": 4.9e6,
            },
            "liquid.density",
            "gives no density at 271 K and 4.9e+06 Pa",
        ),
        (
            MASS_TANK,
            {
                "liquid": {"name": "n2o", "density": GRID},
                "temperature": [[0.0, 290.0], [3.0, 700.0]],
                "pressure": 1e5,
            },
            "liquid.density",
            "extrapolates to",
        ),
    ],
)
def test_a_tank_that_cannot_be_built_is_refused_on_its_field(
    tank, changes, field, words
):
    found = _tank_problem(tank, **changes)
    assert found.field == f"tanks.1.{field}"
    assert words in found.message


def test_a_density_table_on_one_line_says_how_to_give_temperature_alone():
    found = _tank_problem(
        MASS_TANK,
        liquid={
            "name": "n2o",
            "density": [[270, 1e5, 1000], [285, 1e5, 950], [300, 1e5, 900]],
        },
    )
    assert "at a second pressure" in found.message


def test_every_tank_and_every_problem_is_said_at_once():
    with pytest.raises(BuildError) as error:
        build_motor(
            _spec(
                LIQUID,
                tanks=[
                    {**_SHAPELESS, "discretize": 1},
                    {**SPHERE, "radius": None},
                ],
            )
        )
    assert [p.field for p in error.value.problems] == [
        "tanks.0.tank_shape",
        "tanks.0.discretize",
        "tanks.1.radius",
    ]


def test_a_liquid_and_a_gas_that_overfill_together_are_refused_plainly():
    """Each fits the tank's 2.356 L, the two together do not: RocketPy
    fails on its own functions' domain."""
    tank = {**MASS_TANK, "liquid_mass": 1.8, "gas_mass": 0.00072}
    found = _only_problem(_spec(LIQUID, tanks=[tank]))
    assert found.field == "tanks"
    assert found.message == (
        "Tank 1: the liquid and the gas together take more room than the "
        "tank holds (0.002356 m^3) at some time: make the tank larger, or "
        "put less in it."
    )


def test_a_geometry_whose_volume_does_not_grow_is_refused_plainly():
    """A stretch 1 mm long between two jumps of radius: RocketPy's spline
    swings so far its volume against height does not grow."""
    geometry = [
        [[0.0, 0.3], 0.05],
        [[0.3, 0.301], 0.04],
        [[0.301, 0.6], 0.05],
    ]
    found = _only_problem(
        _spec(LIQUID, tanks=[{**MASS_TANK, "geometry": geometry}])
    )
    assert found.field == "tanks.0.geometry"
    assert found.message.startswith(
        "Tank 1: RocketPy's curve through the radius of its stretches swings"
    )


# ---- a thrust given as an expression ----

DECAY = "2000 * exp(-t / 3)"
# Its integral over a 3 s burn.
DECAY_IMPULSE = 6000 * (1 - math.exp(-1))
PIECES = "1500 if t < 2 else 1500 - 500 * (t - 2)"


def _expression(data: dict, text: str, burn_time=3.0, **changes):
    return _spec(
        data,
        thrust_source=[],
        thrust_from={"kind": "expression", "text": text},
        burn_time=burn_time,
        **changes,
    )


@pytest.mark.parametrize("data", [SOLID, GENERIC], ids=["SOLID", "GENERIC"])
def test_a_thrust_expression_is_the_thrust_rocketpy_flies(data):
    built = build_motor(_expression(data, DECAY))
    assert callable(built.thrust_source)
    assert built.burn_time == (0.0, 3.0)
    # RocketPy reads the expression at 50 times over the burn and flies
    # those points, read linearly between them.
    times = built.thrust.x_array
    assert len(times) == ROCKETPY_THRUST_SAMPLES
    assert times[0] == 0.0 and times[-1] == 3.0
    for t in (0.0, times[7], times[30], 3.0):
        assert built.thrust(t) == pytest.approx(2000 * math.exp(-t / 3))
    for t in (0.5, 1.0, 2.2):
        assert built.thrust(t) == pytest.approx(
            2000 * math.exp(-t / 3), rel=1e-4
        )
    assert built.total_impulse == pytest.approx(DECAY_IMPULSE, rel=1e-4)
    assert built.thrust(3.5) == 0.0


def test_a_thrust_expression_in_pieces():
    built = build_motor(_expression(SOLID, PIECES, burn_time=3.0))
    assert built.thrust(1.0) == pytest.approx(1500.0)
    assert built.thrust(3.0) == pytest.approx(1000.0)
    # 1500 N for 2 s, then down to 1000 N over 1 s.
    assert built.total_impulse == pytest.approx(3000 + 1250, rel=1e-3)


def test_a_thrust_expression_ignores_the_points_beside_it():
    built = build_motor(
        _spec(
            SOLID,
            thrust_from={"kind": "expression", "text": "1000"},
            burn_time=2.0,
        )
    )
    assert built.total_impulse == pytest.approx(2000.0)


def test_a_thrust_expression_over_a_burn_with_a_start():
    built = build_motor(_expression(SOLID, "1000 + t", burn_time=(1.0, 3.0)))
    assert built.burn_time == (1.0, 3.0)
    assert built.thrust.x_array[0] == 1.0
    assert built.thrust(2.0) == pytest.approx(1002.0)
    assert built.total_impulse == pytest.approx(2000 + (9 - 1) / 2)


@pytest.mark.parametrize(
    "method", ["linear", "spline", "akima", "polynomial", "previous"]
)
def test_a_thrust_expression_is_read_between_points_as_asked(method):
    built = build_motor(_expression(SOLID, DECAY, interpolation_method=method))
    assert built.interpolate == method
    assert built.thrust.get_interpolation_method() == method
    assert built.total_impulse == pytest.approx(DECAY_IMPULSE, rel=2e-2)


def test_a_thrust_expression_reshaped():
    built = build_motor(
        _expression(SOLID, DECAY, reshape_thrust_curve=[2.0, 5000.0])
    )
    assert built.burn_time == (0.0, 2.0)
    assert built.total_impulse == pytest.approx(5000.0)


def test_a_thrust_expression_and_a_reference_pressure():
    built = build_motor(_expression(SOLID, DECAY, reference_pressure=90000))
    assert built.reference_pressure == 90000
    assert built.total_impulse == pytest.approx(DECAY_IMPULSE, rel=1e-4)


@pytest.mark.parametrize(
    "text, message",
    [
        (
            "1 / t",
            "The thrust expression has no value at t = 0 s: division by "
            "zero.",
        ),
        (
            "log(t - 1)",
            "The thrust expression has no value at t = 0 s: log(-1) is not "
            "defined.",
        ),
        (
            "1000 if t < 1.5 else sqrt(-t)",
            "The thrust expression has no value at t = 1.50754 s: "
            "sqrt(-1.50754) is not defined.",
        ),
        (
            "exp(400 * t)",
            "The thrust expression has no value at t = 1.77551 s: "
            "exp(710.204) is too large.",
        ),
        (
            "1e308 * 10 * t",
            "The thrust expression has no value at t = 0 s: it is not a "
            "number.",
        ),
    ],
)
def test_a_thrust_expression_with_no_value_in_the_burn_is_refused(
    text, message
):
    found = _only_problem(_expression(SOLID, text))
    assert found.field == "thrust_from.text"
    assert found.message == message


def test_a_value_missing_only_where_rocketpy_reads_is_refused():
    """t = 1 is one of RocketPy's 50 times over a 49 s burn, and not one of
    the engine's own 200."""
    found = _only_problem(_expression(GENERIC, "1 / (t - 1)", burn_time=49))
    assert found.message == (
        "The thrust expression has no value at t = 1 s: division by zero."
    )


@pytest.mark.parametrize(
    "text",
    ["0", "0 * t", "1000 if t > 5 else 0"],
)
def test_a_thrust_expression_with_no_thrust_is_refused(text):
    found = _only_problem(_expression(SOLID, text))
    assert found.field == "thrust_from.text"
    assert found.message == (
        "The thrust expression is zero at each of the 50 times RocketPy "
        "reads it at, from 0 s to 3 s, so the motor gives no impulse. "
        "RocketPy then works out an exhaust velocity of zero and a mass "
        "flow of zero, and the flight would see no propellant leave the "
        "motor. Give a thrust above zero during the burn."
    )


def test_a_negative_thrust_expression_is_built():
    built = build_motor(_expression(SOLID, "1000 - 600 * t"))
    assert built.thrust(3.0) == pytest.approx(-800.0)
    assert built.total_impulse == pytest.approx(300.0)


def test_a_reshape_of_no_time_is_refused_with_an_expression_too():
    found = _only_problem(
        _expression(SOLID, DECAY, reshape_thrust_curve=[0.0, 1000.0])
    )
    assert found.field == "reshape_thrust_curve"


def test_a_motor_with_a_thrust_function_decomposes_into_its_points():
    """An older flight read back from RocketPy (``.rpy``) keeps the points
    RocketPy read a thrust function at, which are what it flies."""
    from engine.services.flight import FlightService

    built = build_motor(_expression(SOLID, DECAY))
    model = FlightService._extract_motor(built)
    assert model.thrust_source == built.thrust.source.tolist()
    assert len(model.thrust_source) == ROCKETPY_THRUST_SAMPLES
