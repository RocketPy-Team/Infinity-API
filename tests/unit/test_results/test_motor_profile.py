"""What the Motor page shows of a motor, against RocketPy's own motor and
values worked out by hand."""

import math
from types import SimpleNamespace

import numpy as np
import pytest
from rocketpy import Function

from engine.builders.motor import build_motor
from engine.results.motor import curve_times, impulse_class, motor_profile
from engine.specs.common import BuildError
from tests.unit.test_builders.test_motor import (
    CAPPED,
    CYLINDER,
    GENERIC,
    GRID,
    HYBRID,
    LIQUID,
    MASS_FLOW_TANK,
    MASS_TANK,
    PROFILE,
    SOLID,
    SPHERE,
    _frustums,
    _grid_density,
    _spec,
)

POINTS = 7
CURVES = (
    "thrust",
    "propellant_mass",
    "total_mass",
    "total_mass_flow_rate",
    "mass_flow_rate",
    "center_of_mass",
    "center_of_propellant_mass",
    "exhaust_velocity",
    "I_11",
    "I_33",
)

# The trapezoids of the thrust points of HYBRID, LIQUID and GENERIC.
IMPULSE = 0.2 * 1200 / 2 + 2.3 * (1200 + 900) / 2 + 0.5 * 900 / 2
# The times HYBRID, LIQUID and GENERIC are read at: POINTS of them, every
# 0.5 s over the 3 s burn, and 0.2 s, where their thrust curve peaks. The
# curve's other point between burn start and burn out, 2.5 s, is one of the
# evenly spaced.
TIMES = [0.0, 0.2, 0.5, 1.0, 1.5, 2.0, 2.5, 3.0]
# SOLID's thrust curve has no point between burn start and burn out.
TIMES_BY_KIND = {
    "SOLID": np.linspace(0.0, 3.9, POINTS).tolist(),
    "HYBRID": TIMES,
    "LIQUID": TIMES,
    "GENERIC": TIMES,
}


def _profile(data: dict, points: int = POINTS, **changes):
    return motor_profile(_spec(data, **changes), points)


@pytest.mark.parametrize(
    "impulse, letter",
    [
        (0.0, None),
        (0.3, "1/8A"),
        (0.5, "1/4A"),
        (1.0, "1/2A"),
        (2.5, "A"),
        (2.51, "B"),
        (5120.0, "L"),
        (5120.01, "M"),
        (6515.0, "M"),
        (10240.0, "M"),
        (10240.1, "N"),
        (2.5 * 2**25, "Z"),
        (2.5 * 2**25 + 1, None),
    ],
)
def test_the_impulse_class(impulse, letter):
    assert impulse_class(impulse) == letter


@pytest.mark.parametrize(
    "data", [SOLID, HYBRID, LIQUID, GENERIC], ids=lambda d: d["motor_kind"]
)
def test_every_curve_is_on_one_time_grid(data):
    profile = _profile(data)
    curves = profile.curves
    times = TIMES_BY_KIND[data["motor_kind"]]
    assert curves.time == times
    assert curves.time[0] == profile.figures.burn_start_time
    assert curves.time[-1] == profile.figures.burn_out_time
    for name in CURVES:
        values = getattr(curves, name)
        assert len(values) == len(times), name
        assert all(v is not None for v in values), name
    if profile.grains is not None:
        for name in ("grain_inner_radius", "grain_height", "burn_area"):
            assert len(getattr(profile.grains, name)) == len(times)
    for tank in profile.tanks:
        assert len(tank.liquid_height) == len(tank.fluid_mass) == len(times)


@pytest.mark.parametrize(
    "data", [SOLID, HYBRID, LIQUID, GENERIC], ids=lambda d: d["motor_kind"]
)
def test_the_curves_are_rocketpys(data):
    profile = _profile(data)
    motor = build_motor(_spec(data))
    times = profile.curves.time
    for name in CURVES:
        expected = getattr(motor, name)
        assert getattr(profile.curves, name) == pytest.approx(
            [expected(t) for t in times]
        ), name
    figures = profile.figures
    assert figures.total_impulse == pytest.approx(motor.total_impulse)
    assert figures.propellant_initial_mass == pytest.approx(
        motor.propellant_initial_mass
    )
    assert figures.structural_mass_ratio == pytest.approx(
        motor.structural_mass_ratio
    )
    assert figures.average_exhaust_velocity == pytest.approx(
        motor.exhaust_velocity.average(*motor.burn_time)
    )


def test_a_solid_motor():
    profile = _profile(SOLID)
    figures = profile.figures
    assert profile.problems == []
    assert profile.motor_kind == "SOLID"
    # 2200 N for 3.9 s.
    assert figures.total_impulse == pytest.approx(8580.0)
    assert figures.impulse_class == "M"
    assert figures.average_thrust == pytest.approx(2200.0)
    assert figures.max_thrust == 2200.0
    assert (figures.burn_start_time, figures.burn_out_time) == (0.0, 3.9)
    assert figures.burn_duration == pytest.approx(3.9)
    # Five grains of 1815 kg/m^3, 0.12 m high, from 0.015 m to 0.033 m.
    grain = 1815 * 0.12 * math.pi * (0.033**2 - 0.015**2)
    assert figures.propellant_initial_mass == pytest.approx(5 * grain)
    assert figures.dry_mass == 1.815
    assert figures.initial_total_mass == pytest.approx(1.815 + 5 * grain)
    assert figures.structural_mass_ratio == pytest.approx(
        1.815 / (1.815 + 5 * grain)
    )
    assert figures.average_exhaust_velocity == pytest.approx(
        8580.0 / (5 * grain)
    )
    curves = profile.curves
    assert curves.thrust == [2200.0] * POINTS
    assert curves.propellant_mass[0] == pytest.approx(5 * grain)
    assert curves.propellant_mass[-1] == pytest.approx(0, abs=1e-9)
    assert curves.total_mass[-1] == pytest.approx(1.815)
    assert curves.center_of_propellant_mass == pytest.approx([0.397] * 7)
    assert profile.tanks == []

    grains = profile.grains
    assert grains.grain_inner_radius[0] == pytest.approx(0.015)
    assert grains.grain_inner_radius[-1] == pytest.approx(0.033)
    assert grains.grain_height[0] == pytest.approx(0.12)
    # Both ends and the bore of five grains, over the throat's area.
    area = 5 * 2 * math.pi * (0.033**2 - 0.015**2 + 0.015 * 0.12)
    assert grains.burn_area[0] == pytest.approx(area)
    assert grains.Kn[0] == pytest.approx(area / (math.pi * 0.01**2))
    assert grains.burn_rate[0] > 0
    assert grains.grain_burn_out == pytest.approx(3.9)


def test_the_drawing_of_a_solid_motor():
    drawing = _profile(SOLID).drawing
    assert drawing.coordinate_system_orientation == (
        "nozzle_to_combustion_chamber"
    )
    assert drawing.nozzle.model_dump() == {
        "position": 0.0,
        "exit_radius": 0.033,
        "throat_radius": 0.01,
    }
    # Five grains 0.12 m high, 0.005 m apart, centered on 0.397 m.
    assert [g.position for g in drawing.grains] == pytest.approx(
        [0.147, 0.272, 0.397, 0.522, 0.647]
    )
    for grain in drawing.grains:
        assert (grain.outer_radius, grain.inner_radius, grain.height) == (
            0.033,
            0.015,
            0.12,
        )
    assert drawing.chamber is None and drawing.tanks == []
    centers = drawing.center_of_mass
    assert centers.dry == 0.317
    grain = 1815 * 0.12 * math.pi * (0.033**2 - 0.015**2)
    assert centers.at_ignition == pytest.approx(
        (1.815 * 0.317 + 5 * grain * 0.397) / (1.815 + 5 * grain)
    )
    assert centers.at_burn_out == pytest.approx(0.317)
    extent = drawing.extent
    # From the nozzle exit to the far end of the last grain.
    assert (extent.x_min, extent.x_max) == pytest.approx((0.0, 0.707))
    assert extent.max_radius == 0.033
    figures = _profile(SOLID).figures
    assert figures.length == pytest.approx(0.707)
    assert figures.max_radius == 0.033


def test_a_motor_drawn_from_the_chamber_to_the_nozzle_keeps_its_positions():
    drawing = _profile(
        SOLID,
        coordinate_system_orientation="combustion_chamber_to_nozzle",
        nozzle_position=0.8,
        grains_center_of_mass_position=0.4,
        center_of_dry_mass_position=0.45,
    ).drawing
    assert drawing.coordinate_system_orientation == (
        "combustion_chamber_to_nozzle"
    )
    assert drawing.nozzle.position == 0.8
    assert drawing.grains[2].position == pytest.approx(0.4)
    assert drawing.center_of_mass.dry == 0.45
    assert (drawing.extent.x_min, drawing.extent.x_max) == pytest.approx(
        (0.4 - 0.31, 0.8)
    )


def test_a_hybrid_motor():
    profile = _profile(HYBRID)
    figures = profile.figures
    assert figures.total_impulse == pytest.approx(IMPULSE)
    assert figures.impulse_class == "L"
    # One grain of 920 kg/m^3 and the tank's 1.5 kg of liquid and 1 g of
    # gas.
    grain = 920 * 0.3 * math.pi * (0.04**2 - 0.015**2)
    assert figures.propellant_initial_mass == pytest.approx(grain + 1.501)
    assert figures.max_thrust == 1200.0 and figures.max_thrust_time == 0.2

    assert profile.grains.grain_inner_radius[0] == pytest.approx(0.015)
    # Burns only radially: the grain keeps its height.
    assert profile.curves.time == TIMES
    assert profile.grains.grain_height == pytest.approx([0.3] * len(TIMES))

    (tank,) = profile.tanks
    assert tank.name == "Oxidizer tank"
    assert tank.liquid_mass[0] == pytest.approx(1.5)
    assert tank.gas_mass[0] == pytest.approx(0.001)
    assert tank.liquid_volume[0] == pytest.approx(1.5 / 1000)
    assert tank.liquid_height[0] == pytest.approx(
        1.5 / 1000 / (math.pi * 0.05**2)
    )

    drawing = profile.drawing
    assert drawing.nozzle.throat_radius == 0.012
    (only,) = drawing.grains
    assert (only.position, only.height) == (0.3, 0.3)
    (drawn,) = drawing.tanks
    assert drawn.position == 1.0
    assert drawn.outline[0] == (1.0, 0.05)
    assert drawn.outline[-1] == pytest.approx((1.3, 0.05))
    # From the nozzle to the tank's top, 0.3 m above its position.
    assert (drawing.extent.x_min, drawing.extent.x_max) == pytest.approx(
        (0.0, 1.3)
    )
    assert drawing.extent.max_radius == 0.05


def test_a_liquid_motor():
    profile = _profile(LIQUID)
    figures = profile.figures
    assert figures.total_impulse == pytest.approx(IMPULSE)
    assert figures.propellant_initial_mass == pytest.approx(1.501)
    assert figures.initial_total_mass == pytest.approx(2.701)
    assert profile.grains is None
    curves = profile.curves
    assert curves.time == TIMES
    # 0.4 kg/s of liquid out of the tank over the 3 s burn.
    assert curves.mass_flow_rate == pytest.approx([-0.4] * len(TIMES))
    assert curves.propellant_mass[-1] == pytest.approx(1.501 - 1.2)

    (tank,) = profile.tanks
    assert tank.liquid_mass[0] == pytest.approx(1.5)
    assert tank.liquid_mass[-1] == pytest.approx(0.3)
    area = math.pi * 0.05**2
    drawing = profile.drawing
    assert drawing.nozzle.throat_radius is None
    assert drawing.grains == [] and drawing.chamber is None
    (drawn,) = drawing.tanks
    assert drawn.liquid_level_at_ignition == pytest.approx(1.0 + 1.5e-3 / area)
    assert drawn.liquid_level_at_burn_out == pytest.approx(1.0 + 0.3e-3 / area)


def test_a_generic_motor():
    profile = _profile(GENERIC)
    figures = profile.figures
    assert figures.total_impulse == pytest.approx(IMPULSE)
    assert figures.average_exhaust_velocity == pytest.approx(IMPULSE / 2.5)
    assert figures.initial_total_mass == pytest.approx(3.7)
    assert profile.grains is None and profile.tanks == []
    assert profile.curves.time == TIMES
    assert profile.curves.center_of_propellant_mass == pytest.approx(
        [0.3] * len(TIMES)
    )
    drawing = profile.drawing
    assert drawing.chamber.model_dump() == {
        "position": 0.3,
        "radius": 0.05,
        "height": 0.5,
    }
    assert drawing.center_of_mass.at_ignition == pytest.approx(
        (2.5 * 0.3 + 1.2 * 0.5) / 3.7
    )
    assert (drawing.extent.x_min, drawing.extent.x_max) == pytest.approx(
        (0.0, 0.55)
    )
    assert figures.length == pytest.approx(0.55)


def test_a_burn_time_with_a_start():
    """The thrust curve's points at 0.2 s and 2.5 s are burn start and burn
    out: they add no time."""
    profile = _profile(GENERIC, burn_time=[0.2, 2.5], points=3)
    assert profile.curves.time == np.linspace(0.2, 2.5, 3).tolist()
    assert profile.curves.time == pytest.approx([0.2, 1.35, 2.5])
    assert profile.figures.total_impulse == pytest.approx(2415.0)


def test_a_tank_without_a_name_is_numbered():
    unnamed = {key: value for key, value in MASS_TANK.items() if key != "name"}
    profile = _profile(LIQUID, tanks=[MASS_TANK, {**unnamed, "position": 1.4}])
    assert [t.name for t in profile.tanks] == ["Oxidizer tank", "Tank 2"]
    assert [t.name for t in profile.drawing.tanks] == [
        "Oxidizer tank",
        "Tank 2",
    ]


# ---- what does not stop the build ----


def _warnings(profile):
    assert all(p.severity == "warning" for p in profile.problems)
    assert all(p.stage == "motor" for p in profile.problems)
    return {p.field: p.message for p in profile.problems}


@pytest.mark.parametrize("data", [SOLID, HYBRID], ids=["SOLID", "HYBRID"])
@pytest.mark.parametrize("wider", [0.0, 0.005], ids=["as wide", "wider"])
def test_a_grain_with_no_propellant_left_is_refused(data, wider):
    """RocketPy would build it, with no or a negative propellant mass."""
    outer = data["grain_outer_radius"]
    with pytest.raises(BuildError) as error:
        _profile(data, grain_initial_inner_radius=outer + wider)
    (found,) = error.value.problems
    assert (found.stage, found.field, found.severity) == (
        "motor",
        "grain_initial_inner_radius",
        "error",
    )
    assert "not smaller than their outer radius" in found.message


def test_a_throat_wider_than_the_exit_is_a_warning():
    profile = _profile(SOLID, throat_radius=0.04)
    found = _warnings(profile)
    assert list(found) == ["throat_radius"]
    assert "wider than its exit" in found["throat_radius"]


def test_a_generic_motors_dry_mass_center_of_zero_is_a_warning():
    # RocketPy's GenericMotor takes 0 as not given and uses the chamber's
    # position instead.
    profile = _profile(GENERIC, center_of_dry_mass_position=0.0)
    found = _warnings(profile)
    assert list(found) == ["center_of_dry_mass_position"]
    assert "takes as not given" in found["center_of_dry_mass_position"]
    assert profile.drawing.center_of_mass.dry == pytest.approx(
        GENERIC["chamber_position"]
    )
    # A position other than 0 is taken as given.
    assert not _warnings(_profile(GENERIC, center_of_dry_mass_position=0.1))


def test_a_burn_past_the_thrust_curve_is_a_warning():
    profile = _profile(SOLID, burn_time=[0.5, 10.0])
    found = _warnings(profile)
    assert list(found) == ["burn_time"]
    assert "runs past the thrust curve" in found["burn_time"]
    # RocketPy keeps the burn out time it was given.
    assert profile.figures.burn_out_time == 10.0
    assert profile.curves.thrust[-1] == 0.0


def test_a_reshaped_curve_sets_its_own_burn():
    profile = _profile(SOLID, burn_time=10.0, reshape_thrust_curve=[3.5, 9e3])
    assert profile.problems == []
    assert profile.figures.burn_out_time == pytest.approx(3.5)


# ---- what does ----


def test_a_grain_burning_only_radially_from_no_bore_is_refused():
    """RocketPy's burn would never end."""
    with pytest.raises(BuildError) as error:
        _profile(HYBRID, grain_initial_inner_radius=0.0)
    (found,) = error.value.problems
    assert found.field == "grain_initial_inner_radius"
    # Burning on its ends too, it is built.
    profile = _profile(SOLID, grain_initial_inner_radius=0.0)
    assert profile.figures.propellant_initial_mass > 0


def test_an_overfilled_tank_is_refused():
    overfilled = {**MASS_TANK, "liquid_mass": 50.0}
    with pytest.raises(BuildError) as error:
        _profile(LIQUID, tanks=[overfilled])
    (found,) = error.value.problems
    assert found.field == "tanks"
    assert "overfilled" in found.message


def test_rocketpys_own_failure_is_a_problem(monkeypatch):
    import engine.builders.motor as builder

    def fail(spec):
        raise ZeroDivisionError("float division by zero")

    monkeypatch.setattr(builder, "build_motor", fail)
    with pytest.raises(BuildError) as error:
        _profile(SOLID)
    (found,) = error.value.problems
    assert found.message == (
        "RocketPy could not build this motor: float division by zero."
    )


# ---- the times the curves are read at ----


@pytest.mark.parametrize("points", [2, 3, 7, 9, 16, 31, 200, 2000])
def test_the_times_are_evenly_spaced_with_the_thrust_curves_own(points):
    """GENERIC's thrust curve has points at 0.2 s and 2.5 s between burn
    start and burn out."""
    profile = _profile(GENERIC, points=points)
    time = profile.curves.time
    evenly = np.linspace(0.0, 3.0, points).tolist()
    assert time[0] == profile.figures.burn_start_time == 0.0
    assert time[-1] == profile.figures.burn_out_time == 3.0
    assert all(t in time for t in evenly)
    assert time.count(0.2) == time.count(2.5) == 1
    assert all(later > t for t, later in zip(time, time[1:]))
    assert time == sorted(set(evenly) | {0.2, 2.5})
    for name in CURVES:
        assert len(getattr(profile.curves, name)) == len(time), name


def test_the_times_of_a_solid_motor_are_evenly_spaced():
    """SOLID's thrust curve has points at burn start and burn out only."""
    profile = _profile(SOLID, points=2000)
    assert profile.curves.time == np.linspace(0.0, 3.9, 2000).tolist()
    assert np.diff(profile.curves.time) == pytest.approx([3.9 / 1999] * 1999)


@pytest.mark.parametrize(
    "data", [HYBRID, LIQUID, GENERIC], ids=lambda d: d["motor_kind"]
)
def test_the_thrust_passes_through_its_curves_own_points(data):
    """Nine times 0.375 s apart miss the peak at 0.2 s: there the thrust
    is the curve's own 1200 N, which no evenly spaced time reaches."""
    profile = _profile(data, points=9)
    curves = profile.curves
    for t, thrust in data["thrust_source"]:
        assert curves.thrust[curves.time.index(t)] == pytest.approx(thrust)
    assert max(curves.thrust) == pytest.approx(1200.0)
    motor = build_motor(_spec(data))
    evenly = np.linspace(0.0, 3.0, 9)
    assert max(motor.thrust(t) for t in evenly) < 1180.0


def test_a_thrust_point_a_rounding_from_an_evenly_spaced_time_is_there_once():
    """The fourth of 31 times over 3 s is 0.30000000000000004 by rounding:
    the thrust curve's own 0.3 s is kept in its place, exact."""
    thrust = [[0.0, 0.0], [0.3, 1000.0], [2.5, 900.0], [3.0, 0.0]]
    profile = _profile(GENERIC, points=31, thrust_source=thrust)
    evenly = np.linspace(0.0, 3.0, 31).tolist()
    assert evenly[3] == 0.30000000000000004
    assert profile.curves.time == evenly[:3] + [0.3] + evenly[4:]
    assert profile.curves.thrust[3] == pytest.approx(1000.0)


def test_a_burn_shorter_than_the_thrust_curve_drops_its_points_outside():
    """RocketPy keeps the thrust curve's points between 0.5 s and 2 s only,
    and there are none: 0.2 s and 2.5 s are outside the burn."""
    profile = _profile(GENERIC, burn_time=[0.5, 2.0], points=4)
    assert profile.curves.time == [0.5, 1.0, 1.5, 2.0]


def test_a_burn_past_the_thrust_curve_has_the_curves_end_among_its_times():
    """The thrust curve ends at 3.9 s, inside the burn from 0.5 s to 10 s:
    its last point is among the times, where the thrust then falls to
    zero."""
    profile = _profile(SOLID, burn_time=[0.5, 10.0], points=3)
    assert profile.curves.time == [0.5, 3.9, 5.25, 10.0]
    assert profile.curves.thrust == pytest.approx([2200.0, 2200.0, 0.0, 0.0])


def _held_as_points(times, start=0.0, out=3.0):
    """A motor whose thrust is held as points at ``times``."""
    thrust = Function([[t, 1000.0] for t in times])
    return SimpleNamespace(
        burn_start_time=start, burn_out_time=out, thrust=thrust
    )


def test_the_times_of_a_thrust_held_as_points():
    times = curve_times(_held_as_points([0.0, 0.7, 2.25, 3.0]), 3)
    assert times.tolist() == [0.0, 0.7, 1.5, 2.25, 3.0]


@pytest.mark.parametrize(
    "own",
    [
        [0.0, 3.0],
        [-1.0, 0.0, 3.0, 4.0],
        [-1.0, -0.5, 3.5, 4.0],
    ],
    ids=["at burn start and out", "and outside", "outside only"],
)
def test_a_thrust_point_at_or_outside_the_burn_adds_nothing(own):
    times = curve_times(_held_as_points(own), 4)
    assert times.tolist() == [0.0, 1.0, 2.0, 3.0]
    times = curve_times(_held_as_points(sorted(own + [0.7])), 4)
    assert times.tolist() == [0.0, 0.7, 1.0, 2.0, 3.0]


def test_a_thrust_point_on_an_evenly_spaced_time_is_there_once():
    times = curve_times(_held_as_points([0.0, 1.0, 2.0, 2.5, 3.0]), 4)
    assert times.tolist() == [0.0, 1.0, 2.0, 2.5, 3.0]


def test_a_thrust_not_held_as_points_is_read_at_evenly_spaced_times():
    """No motor the spec builds is one: RocketPy holds a thrust given as a
    function as its values at 50 times over the burn."""
    motor = SimpleNamespace(
        burn_start_time=0.0,
        burn_out_time=3.0,
        thrust=Function(lambda t: 1000.0),
    )
    assert curve_times(motor, 4).tolist() == [0.0, 1.0, 2.0, 3.0]


# ---- tanks of every shape and table ----


def _tank_profile(tank: dict, points: int = POINTS, **changes):
    return _profile(LIQUID, points, tanks=[{**tank, **changes}])


def _level(tank: dict, level, **changes):
    return {
        **tank,
        "tank_kind": "LEVEL",
        "liquid_height": level,
        **changes,
    }


def test_a_sphere():
    """Half full by its level: the volume and the centers of half spheres."""
    r = 0.1
    profile = _tank_profile(_level(SPHERE, 0.0))
    (tank,) = profile.tanks
    volume = 4 / 3 * math.pi * r**3
    assert tank.volume == pytest.approx(volume, rel=1e-5)
    assert (tank.bottom, tank.top) == (-r, r)
    assert profile.curves.time == TIMES
    assert tank.liquid_height == pytest.approx([0.0] * len(TIMES), abs=1e-12)
    assert tank.liquid_volume[0] == pytest.approx(volume / 2, rel=1e-4)
    assert tank.gas_volume[0] == pytest.approx(volume / 2, rel=1e-4)
    assert tank.liquid_mass[0] == pytest.approx(1000 * volume / 2, rel=1e-4)
    # The center of a half sphere is 3/8 of its radius from the middle.
    liquid, gas = 1000 * volume / 2, 1.2 * volume / 2
    center = (-3 * r / 8 * liquid + 3 * r / 8 * gas) / (liquid + gas)
    assert profile.curves.center_of_propellant_mass[0] == pytest.approx(
        1.0 + center, rel=1e-3
    )
    (drawn,) = profile.drawing.tanks
    assert drawn.liquid_level_at_ignition == pytest.approx(1.0)
    # Its outline runs from pole to pole, close to the circle.
    assert drawn.outline[0] == pytest.approx((1.0 - r, 0.0))
    assert drawn.outline[-1] == pytest.approx((1.0 + r, 0.0), abs=1e-12)
    for x, radius in drawn.outline:
        assert math.hypot(x - 1.0, radius) == pytest.approx(r, rel=1e-9)
    # Chords between its points stray from the circle by little.
    for (x0, r0), (x1, r1) in zip(drawn.outline, drawn.outline[1:]):
        middle = math.hypot((x0 + x1) / 2 - 1.0, (r0 + r1) / 2)
        assert r - middle < 0.006 * r
    assert profile.drawing.extent.max_radius == pytest.approx(r, rel=1e-3)


def test_a_sphere_filled_by_mass_has_the_level_of_its_cap():
    r = 0.1
    (tank,) = _tank_profile(SPHERE, liquid_mass=1.0).tanks
    level = tank.liquid_height[0]
    # A spherical cap of height h = level + r holds pi h^2 (3r - h) / 3.
    h = level + r
    assert math.pi * h * h * (3 * r - h) / 3 == pytest.approx(
        1.0 / 1000, rel=1e-3
    )


def test_a_cylinder_with_caps():
    r, height = 0.05, 0.5
    profile = _tank_profile(CAPPED)
    (tank,) = profile.tanks
    volume = math.pi * r**2 * (height - 2 * r) + 4 / 3 * math.pi * r**3
    assert tank.volume == pytest.approx(volume, rel=1e-5)
    assert (tank.bottom, tank.top) == (-0.25, 0.25)
    # 1.5 L sits on the bottom cap (half a sphere, 0.26 L) and above it.
    cap = 2 / 3 * math.pi * r**3
    level = -0.2 + (1.5e-3 - cap) / (math.pi * r**2)
    assert tank.liquid_height[0] == pytest.approx(level, rel=1e-3)
    (drawn,) = profile.drawing.tanks
    assert drawn.outline[0] == pytest.approx((0.75, 0.0), abs=1e-6)
    assert drawn.outline[-1] == pytest.approx((1.25, 0.0), abs=1e-6)
    # The straight part is two points.
    straight = [p for p in drawn.outline if p[1] == pytest.approx(r)]
    assert [x for x, _ in straight] == pytest.approx([0.8, 1.2])
    assert profile.figures.max_radius == pytest.approx(r)
    assert (profile.drawing.extent.x_min, profile.drawing.extent.x_max) == (
        pytest.approx(0.0),
        pytest.approx(1.25),
    )


def test_a_profile_drawn_by_its_rows():
    """Rows on RocketPy's heights (every 0.01 m from 0.2 m to 1.19 m): the
    outline is the rows, in the motor's coordinates."""
    rows = [[0.2, 0.02], [0.53, 0.05], [0.86, 0.05], [1.19, 0.02]]
    profile = _tank_profile(PROFILE, profile=rows)
    (tank,) = profile.tanks
    assert (tank.bottom, tank.top) == (0.2, 1.19)
    assert tank.volume == pytest.approx(_frustums(rows), rel=1e-3)
    assert profile.problems == []
    (drawn,) = profile.drawing.tanks
    assert len(drawn.outline) == len(rows)
    for (x, radius), (h, expected) in zip(drawn.outline, rows):
        assert (x, radius) == pytest.approx((1.0 + h, expected))


def test_a_profile_with_a_detail_rocketpy_does_not_see_is_a_warning():
    rows = [[0.0, 0.05], [0.002, 0.2], [0.004, 0.05], [0.6, 0.05]]
    profile = _tank_profile(PROFILE, profile=rows)
    found = _warnings(profile)
    assert list(found) == ["tanks.0.profile"]
    assert found["tanks.0.profile"].startswith(
        "Tank 1: RocketPy reads the profile at 100 evenly spaced heights"
    )
    assert profile.tanks[0].volume < _frustums(rows)


def test_a_density_table_against_time():
    profile = _tank_profile(
        CYLINDER,
        liquid={"name": "nitrous oxide", "density": GRID},
        temperature=[[0.0, 280.0], [3.0, 300.0]],
        pressure=5e6,
        points=3,
    )
    assert profile.problems == []
    # Three times 1.5 s apart, and the thrust curve's own 0.2 s and 2.5 s.
    times = [0.0, 0.2, 1.5, 2.5, 3.0]
    assert profile.curves.time == times
    (tank,) = profile.tanks
    expected = [_grid_density(280.0 + 20.0 * t / 3, 5e6) for t in times]
    assert tank.liquid_density == pytest.approx(expected)
    assert tank.gas_density == pytest.approx([1.2] * len(times))
    assert tank.liquid_volume == pytest.approx([1.5 / d for d in expected])
    assert tank.gas_volume == pytest.approx([0.001 / 1.2] * len(times))


def test_a_density_table_without_the_tanks_state_is_a_warning():
    profile = _tank_profile(
        CYLINDER, liquid={"name": "nitrous oxide", "density": GRID}
    )
    found = _warnings(profile)
    assert found == {
        "tanks.0.temperature": "Tank 1: the density of the liquid is a "
        "table of temperature and pressure, but the tank gives no "
        "temperature: RocketPy reads it at 273.15 K.",
        "tanks.0.pressure": "Tank 1: the density of the liquid is a table "
        "of temperature and pressure, but the tank gives no pressure: "
        "RocketPy reads it at 101325 Pa.",
    }
    assert profile.tanks[0].liquid_density[0] == pytest.approx(
        _grid_density(273.15, 101325)
    )


def test_a_tank_state_outside_the_density_table_is_a_warning():
    profile = _tank_profile(
        CYLINDER,
        liquid={"name": "nitrous oxide", "density": GRID},
        temperature=[[0.0, 300.0], [3.0, 350.0]],
        pressure=5e6,
    )
    found = _warnings(profile)
    assert list(found) == ["tanks.0.liquid.density"]
    message = found["tanks.0.liquid.density"]
    assert "covers 250 K to 330 K and 100000 Pa to 6e+06 Pa" in message
    assert "RocketPy extrapolates" in message
    # Continued linearly past the grid.
    assert profile.tanks[0].liquid_density[-1] == pytest.approx(
        _grid_density(350, 5e6)
    )


@pytest.mark.parametrize(
    "tank, changes, field, said",
    [
        (
            CYLINDER,
            {"liquid_mass": [[1.0, 1.5], [2.0, 0.5]]},
            "liquid_mass",
            "the table of its liquid mass runs from 1 s to 2 s, and its "
            "flux time from 0 s to 3 s: RocketPy holds its first value "
            "before 1 s and its last after 2 s.",
        ),
        (
            CYLINDER,
            {"liquid_mass": [[0.0, 1.5], [2.0, 0.5]]},
            "liquid_mass",
            "the table of its liquid mass runs from 0 s to 2 s, and its "
            "flux time from 0 s to 3 s: RocketPy holds its last value after "
            "2 s.",
        ),
        (
            {**MASS_FLOW_TANK, "geometry": [[[0.0, 0.6], 0.05]]},
            {"liquid_mass_flow_rate_out": [[1.0, 0.4], [2.0, 0.4]]},
            "liquid_mass_flow_rate_out",
            "the table of its liquid mass flow rate out runs from 1 s to 2 "
            "s, and its flux time from 0 s to 3 s: RocketPy takes no flow "
            "before 1 s and after 2 s.",
        ),
        (
            CYLINDER,
            {"temperature": [[-1.0, 280.0], [5.0, 290.0]]},
            "temperature",
            "the table of its temperature runs from -1 s to 5 s, and its "
            "flux time from 0 s to 3 s: its rows before 0 s and after 3 s "
            "are not used.",
        ),
    ],
)
def test_a_table_of_time_off_the_flux_time_is_a_warning(
    tank, changes, field, said
):
    profile = _tank_profile(tank, **changes)
    assert _warnings(profile) == {f"tanks.0.{field}": f"Tank 1: {said}"}


def test_a_table_held_outside_its_times():
    profile = _tank_profile(CYLINDER, liquid_mass=[[1.0, 1.5], [2.0, 0.5]])
    assert profile.curves.time == TIMES
    (tank,) = profile.tanks
    assert tank.liquid_mass == pytest.approx(
        [1.5, 1.5, 1.5, 1.5, 1.0, 0.5, 0.5, 0.5]
    )


def test_a_flow_is_zero_outside_its_table():
    (tank,) = _tank_profile(
        {**MASS_FLOW_TANK, "geometry": [[[0.0, 0.6], 0.05]]},
        liquid_mass_flow_rate_out=[[1.0, 0.4], [2.0, 0.4]],
    ).tanks
    assert tank.liquid_mass[0] == pytest.approx(1.5)
    # 0.4 kg/s for 1 s, sampled every 3/99 s by RocketPy.
    assert tank.liquid_mass[-1] == pytest.approx(1.1, abs=0.02)


def test_a_level_table_through_the_profile():
    level = [[0.0, 0.2], [3.0, -0.25]]
    profile = _tank_profile(_level(CYLINDER, level), points=3)
    # Three times 1.5 s apart, and the thrust curve's own 0.2 s and 2.5 s.
    assert profile.curves.time == [0.0, 0.2, 1.5, 2.5, 3.0]
    heights = [0.2, 0.17, -0.025, -0.175, -0.25]
    (tank,) = profile.tanks
    assert tank.liquid_height == pytest.approx(heights)
    area = math.pi * 0.05**2
    assert tank.liquid_mass == pytest.approx(
        [1000 * area * (h + 0.3) for h in heights]
    )
    (drawn,) = profile.drawing.tanks
    assert drawn.liquid_level_at_ignition == pytest.approx(1.2)
    assert drawn.liquid_level_at_burn_out == pytest.approx(0.75)


def test_the_tank_curves_are_rocketpys():
    spec = _spec(LIQUID, tanks=[{**SPHERE, "liquid_mass": [[0, 2], [3, 1]]}])
    profile = motor_profile(spec, POINTS)
    built = build_motor(spec).positioned_tanks[0]["tank"]
    (tank,) = profile.tanks
    times = profile.curves.time
    for name in (
        "fluid_mass",
        "liquid_mass",
        "gas_mass",
        "liquid_height",
        "liquid_volume",
        "gas_volume",
    ):
        assert getattr(tank, name) == pytest.approx(
            [getattr(built, name)(t) for t in times]
        ), name
    assert tank.volume == pytest.approx(built.geometry.total_volume)


def test_a_geometry_whose_volume_rocketpy_misreads_is_a_warning():
    """A short stretch between two jumps of radius: RocketPy's spline
    through the stretches swings far past them."""
    geometry = [
        [[0.0, 0.3], 0.05],
        [[0.3, 0.303], 0.04],
        [[0.303, 0.6], 0.05],
    ]
    profile = _profile(LIQUID, tanks=[{**MASS_TANK, "geometry": geometry}])
    found = _warnings(profile)
    assert list(found) == ["tanks.0.geometry"]
    assert found["tanks.0.geometry"].startswith(
        "Tank 1: RocketPy reads its radius by a smooth curve through 100 "
        "points a stretch, which overshoots where the radius jumps"
    )
    described = math.pi * (0.05**2 * 0.597 + 0.04**2 * 0.003)
    assert profile.tanks[0].volume > 1.01 * described


def test_a_geometry_with_one_small_jump_is_not_a_warning():
    geometry = [[[0.0, 0.3], 0.05], [[0.3, 0.6], 0.045]]
    profile = _profile(LIQUID, tanks=[{**MASS_TANK, "geometry": geometry}])
    assert profile.problems == []


# ---- a thrust given as an expression ----

DECAY = "2000 * exp(-t / 3)"


def _expression_profile(data: dict, text: str = DECAY, **changes):
    return _profile(
        data,
        thrust_source=[],
        thrust_from={"kind": "expression", "text": text},
        burn_time=3.0,
        **changes,
    )


@pytest.mark.parametrize(
    "data", [SOLID, HYBRID, LIQUID, GENERIC], ids=lambda d: d["motor_kind"]
)
def test_the_profile_of_a_thrust_expression(data):
    profile = _expression_profile(data)
    assert profile.problems == []
    figures = profile.figures
    assert figures.burn_start_time == 0.0
    assert figures.burn_out_time == 3.0
    assert figures.total_impulse == pytest.approx(
        6000 * (1 - math.exp(-1)), rel=1e-4
    )
    assert figures.max_thrust == pytest.approx(2000.0)
    assert figures.max_thrust_time == 0.0
    assert figures.average_exhaust_velocity is not None
    # The curve is what RocketPy made of the expression.
    motor = build_motor(
        _spec(
            data,
            thrust_source=[],
            thrust_from={"kind": "expression", "text": DECAY},
            burn_time=3.0,
        )
    )
    curves = profile.curves
    # RocketPy holds the expression as its values at 50 times evenly spaced
    # over the burn. The 48 between burn start and burn out are among the
    # times, and none is one of the POINTS times 0.5 s apart (3 k / 49 s is
    # never a whole number of half seconds).
    held = np.linspace(0.0, 3.0, 50).tolist()
    assert motor.thrust.x_array.tolist() == held
    evenly = np.linspace(0.0, 3.0, POINTS).tolist()
    assert curves.time == sorted(evenly + held[1:-1])
    assert len(curves.time) == POINTS + 48
    assert curves.thrust == pytest.approx(
        [motor.thrust(t) for t in curves.time]
    )
    assert curves.thrust == pytest.approx(
        [2000 * math.exp(-t / 3) for t in curves.time], rel=1e-4
    )
    for name in CURVES:
        values = getattr(curves, name)
        assert len(values) == len(curves.time), name
        assert all(v is not None for v in values), name
    assert (profile.grains is not None) == (
        data["motor_kind"] in ("SOLID", "HYBRID")
    )
    assert bool(profile.drawing.tanks) == (
        data["motor_kind"] in ("LIQUID", "HYBRID")
    )
    assert (profile.drawing.chamber is not None) == (
        data["motor_kind"] == "GENERIC"
    )


def test_a_thrust_expression_below_zero_is_a_warning():
    profile = _expression_profile(SOLID, "1000 - 600 * t")
    found = _warnings(profile)
    assert list(found) == ["thrust_from.text"]
    # 1000 - 600 t is first below zero after 5/3 s, at the first time the
    # expression was read at past it.
    assert found["thrust_from.text"] == (
        "The thrust expression first goes below zero at t = 1.67337 s. A "
        "negative thrust pushes the rocket backwards, and RocketPy counts "
        "propellant as flowing back into the motor while it lasts: check "
        "the expression if that is not meant."
    )
    assert min(profile.curves.thrust) < 0


def test_a_thrust_expression_says_nothing_of_the_points_beside_it():
    """The points are not flown, so a burn past them is no warning."""
    profile = _profile(
        SOLID,
        thrust_from={"kind": "expression", "text": "1000"},
        burn_time=[0.5, 10.0],
    )
    assert profile.problems == []
    assert profile.figures.total_impulse == pytest.approx(9500.0)


@pytest.mark.parametrize("text", ["1 / t", "0"])
def test_a_thrust_expression_that_cannot_be_flown_is_refused(text):
    with pytest.raises(BuildError) as error:
        _expression_profile(GENERIC, text)
    (found,) = error.value.problems
    assert (found.stage, found.field, found.severity) == (
        "motor",
        "thrust_from.text",
        "error",
    )


# ---- a tank's inputs among its curves ----

# A tank of each kind, its inputs read linearly over the 3 s flux time.
TANK_KINDS = {
    "MASS_FLOW": MASS_FLOW_TANK,
    "MASS": {**CYLINDER, "liquid_mass": [[0.0, 1.5], [3.0, 0.3]]},
    "LEVEL": _level(CYLINDER, [[0.0, 0.2], [3.0, -0.25]]),
    "ULLAGE": {
        **CYLINDER,
        "tank_kind": "ULLAGE",
        "ullage": [[0.0, 0.0001], [3.0, 0.004]],
    },
}
FLOWS = (
    "liquid_mass_flow_rate_in",
    "liquid_mass_flow_rate_out",
    "gas_mass_flow_rate_in",
    "gas_mass_flow_rate_out",
)
INPUTS = ("net_mass_flow_rate", "temperature", "pressure", "center_of_mass")


@pytest.mark.parametrize("kind", list(TANK_KINDS))
def test_a_tanks_inputs_are_among_its_curves(kind):
    spec = _spec(LIQUID, tanks=[TANK_KINDS[kind]])
    profile = motor_profile(spec, 31)
    built = build_motor(spec).positioned_tanks[0]["tank"]
    (tank,) = profile.tanks
    times = profile.curves.time
    # The thrust curve's own 0.2 s and 2.5 s are among the 31 times 0.1 s
    # apart.
    assert times == np.linspace(0.0, 3.0, 31).tolist()
    names = INPUTS + (FLOWS if kind == "MASS_FLOW" else ())
    for name in names:
        values = getattr(tank, name)
        assert len(values) == 31 and None not in values, name
        assert values == pytest.approx(
            [getattr(built, name)(t) for t in times]
        ), name
    for name in FLOWS:
        assert (getattr(tank, name) is None) == (kind != "MASS_FLOW"), name
    # RocketPy's defaults: the tank gives no temperature or pressure.
    assert tank.temperature == pytest.approx([273.15] * 31)
    assert tank.pressure == pytest.approx([101325.0] * 31)
    # The net flow is the change of the fluids' mass, negative as the tank
    # empties. RocketPy's level tank has none in the first and last half
    # step of its samples, so the ends are left out.
    mass, net = np.array(tank.fluid_mass), np.array(tank.net_mass_flow_rate)
    change = (mass[2:] - mass[:-2]) / (times[2] - times[0])
    assert net[1:-1] == pytest.approx(change, rel=1e-3, abs=1e-6)
    assert (net[1:-1] < 0).all()
    # In the tank's own frame: the motor's propellant is this one tank's
    # fluids, 1 m along.
    assert [1.0 + c for c in tank.center_of_mass] == pytest.approx(
        profile.curves.center_of_propellant_mass, rel=1e-5
    )


@pytest.mark.parametrize(
    "given, expected",
    [
        (0.3, lambda t: 0.3),
        ([[0.0, 0.2], [3.0, 0.5]], lambda t: 0.2 + 0.1 * t),
        ({"expression": "0.2 + 0.1 * t"}, lambda t: 0.2 + 0.1 * t),
    ],
    ids=["number", "table", "formula"],
)
def test_a_tanks_flows_are_as_given(given, expected):
    tank = {
        **MASS_FLOW_TANK,
        "liquid_mass_flow_rate_in": given,
        "liquid_mass_flow_rate_out": given,
    }
    profile = _tank_profile(tank)
    (curves,) = profile.tanks
    times = profile.curves.time
    assert times == TIMES
    flow = [expected(t) for t in times]
    # As given, a flow out a positive number as a flow in is.
    assert curves.liquid_mass_flow_rate_in == pytest.approx(flow)
    assert curves.liquid_mass_flow_rate_out == pytest.approx(flow)
    assert min(curves.liquid_mass_flow_rate_out) > 0
    assert curves.gas_mass_flow_rate_in == [0.0] * len(TIMES)
    assert curves.gas_mass_flow_rate_out == [0.0] * len(TIMES)
    # As much liquid comes in as goes out.
    assert curves.net_mass_flow_rate == pytest.approx([0.0] * len(TIMES))
    assert curves.fluid_mass == pytest.approx([1.501] * len(TIMES))


@pytest.mark.parametrize(
    "temperature, pressure, expected",
    [
        (290.0, 5e6, (lambda t: 290.0, lambda t: 5e6)),
        (
            [[0.0, 280.0], [3.0, 300.0]],
            [[0.0, 6e6], [3.0, 3e6]],
            (lambda t: 280 + 20 * t / 3, lambda t: 6e6 - 1e6 * t),
        ),
        (
            {"expression": "280 + 5 * t"},
            {"expression": "6e6 * exp(-t / 3)"},
            (lambda t: 280 + 5 * t, lambda t: 6e6 * math.exp(-t / 3)),
        ),
    ],
    ids=["number", "table", "formula"],
)
def test_a_tanks_state_is_as_given(temperature, pressure, expected):
    profile = _tank_profile(
        MASS_FLOW_TANK, temperature=temperature, pressure=pressure
    )
    (tank,) = profile.tanks
    times = profile.curves.time
    assert times == TIMES
    at_temperature, at_pressure = expected
    assert tank.temperature == pytest.approx(
        [at_temperature(t) for t in times]
    )
    # RocketPy reads its 100 samples by a cubic spline.
    assert tank.pressure == pytest.approx(
        [at_pressure(t) for t in times], rel=1e-6
    )


def test_a_tank_outside_its_flux_time():
    """A burn from 0 s to 5 s, a tank flowing from 1 s to 2 s: RocketPy
    holds its fluids and its state outside, with no net flow; the flows it
    was given hold their first and last values."""
    tank = {
        **MASS_FLOW_TANK,
        "flux_time": [1.0, 2.0],
        "liquid_mass_flow_rate_out": [[1.0, 0.2], [2.0, 0.4]],
        "temperature": [[1.0, 280.0], [2.0, 300.0]],
    }
    profile = _profile(LIQUID, 6, burn_time=[0.0, 5.0], tanks=[tank])
    (curves,) = profile.tanks
    # Six times 1 s apart, and the thrust curve's own 0.2 s and 2.5 s; its
    # last point, 3 s, is one of the evenly spaced.
    assert profile.curves.time == [0.0, 0.2, 1.0, 2.0, 2.5, 3.0, 4.0, 5.0]
    assert curves.net_mass_flow_rate == pytest.approx(
        [0.0, 0.0, -0.2, -0.4, 0.0, 0.0, 0.0, 0.0]
    )
    assert curves.fluid_mass == pytest.approx(
        [1.501, 1.501, 1.501, 1.201, 1.201, 1.201, 1.201, 1.201], abs=1e-4
    )
    assert curves.liquid_mass_flow_rate_out == pytest.approx(
        [0.2, 0.2, 0.2, 0.4, 0.4, 0.4, 0.4, 0.4]
    )
    assert curves.temperature == pytest.approx(
        [280.0, 280.0, 280.0, 300.0, 300.0, 300.0, 300.0, 300.0]
    )
    assert curves.center_of_mass[4:] == pytest.approx(
        [curves.center_of_mass[3]] * 4
    )
