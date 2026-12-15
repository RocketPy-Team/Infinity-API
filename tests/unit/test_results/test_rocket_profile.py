"""What the Rocket page shows of a rocket with its motor, against the same
rocket built with RocketPy's own calls and values worked out by hand. No
rocket here is flown."""

import copy

import numpy as np
import pytest
from rocketpy import SolidMotor

from engine.results.rocket import MACH_RANGE, rocket_profile
from engine.specs.common import BuildError
from engine.specs.motor import MotorSpec
from engine.specs.rocket import RocketSpec
from tests.unit.test_builders.test_rocket import (
    AIR_BRAKES,
    BAD_FINS,
    DROGUE,
    FINS,
    NOSE,
    TAIL,
    TAIL_FINS,
    THRUST_EFFECTOR,
    _rocketpy_calisto,
)
from tests.unit.test_specs.calisto import CALISTO_CASE

ROCKET = CALISTO_CASE["rocket"]
MOTOR = CALISTO_CASE["motor"]
POINTS = 7
TIME_CURVES = (
    "total_mass",
    "center_of_mass",
    "static_margin",
    "I_11",
    "I_33",
    "reduced_mass",
    "thrust_to_weight",
)
MACH_CURVES = (
    "center_of_pressure",
    "stability_margin_at_ignition",
    "stability_margin_at_burn_out",
    "power_off_drag",
    "power_on_drag",
    "total_lift_coeff_der",
)
# The Calisto's nose cone tip, the front of the rocket.
TIP = NOSE["position"]


@pytest.fixture
def sidecar(monkeypatch):
    monkeypatch.setenv("SIDECAR_MODE", "1")


@pytest.fixture(scope="module")
def rocketpy_calisto():
    """The Calisto, built with RocketPy's own calls."""
    arguments = dict(MOTOR)
    arguments.pop("motor_kind")
    return _rocketpy_calisto(SolidMotor(**arguments))


def _rocket(*parts, **changes) -> dict:
    """The Calisto with these parts in place of its own."""
    return {**copy.deepcopy(ROCKET), "parts": list(parts), **changes}


def _profile(rocket=None, motor=None, points=POINTS):
    rocket = copy.deepcopy(ROCKET) if rocket is None else rocket
    return rocket_profile(
        RocketSpec(**rocket), MotorSpec(**(motor or MOTOR)), points
    )


def _from_the_nose(rocket: dict) -> dict:
    """``rocket`` given ``nose_to_tail``, with the nose cone's tip at 0, as
    the app sends it: every position x along the axis is ``TIP - x``."""
    flipped = copy.deepcopy(rocket)

    def flip(x):
        return TIP - x

    flipped["coordinate_system_orientation"] = "nose_to_tail"
    flipped["motor_position"] = flip(rocket["motor_position"])
    flipped["center_of_mass_without_motor"] = flip(
        rocket["center_of_mass_without_motor"]
    )
    for part in flipped["parts"]:
        for name in (
            "position",
            "upper_button_position",
            "lower_button_position",
        ):
            if isinstance(part.get(name), (int, float)):
                part[name] = flip(part[name])
    return flipped


def test_the_calisto_figures_are_rocketpys(rocketpy_calisto):
    rocket = rocketpy_calisto
    profile = _profile()
    figures = profile.figures
    assert profile.problems == []
    assert (figures.burn_start_time, figures.burn_out_time) == (0.0, 3.9)
    assert figures.mass_without_motor == 14.426
    assert figures.motor_dry_mass == 1.815
    assert figures.propellant_initial_mass == pytest.approx(
        rocket.motor.propellant_initial_mass
    )
    assert figures.dry_mass == pytest.approx(14.426 + 1.815)
    assert figures.total_mass_at_ignition == pytest.approx(
        rocket.total_mass(0)
    )
    assert figures.total_mass_at_burn_out == pytest.approx(16.241)
    assert figures.structural_mass_ratio == pytest.approx(
        rocket.structural_mass_ratio
    )
    assert figures.center_of_mass_without_motor == 0
    assert figures.center_of_dry_mass == pytest.approx(
        rocket.center_of_dry_mass_position
    )
    assert figures.center_of_mass_at_ignition == pytest.approx(
        rocket.center_of_mass(0)
    )
    assert figures.center_of_mass_at_burn_out == pytest.approx(
        rocket.center_of_mass(3.9)
    )
    assert figures.center_of_pressure == pytest.approx(rocket.cp_position(0))
    assert figures.total_lift_coeff_der == pytest.approx(
        rocket.total_lift_coeff_der(0)
    )
    assert figures.static_margin_at_ignition == pytest.approx(
        rocket.static_margin(0)
    )
    assert figures.static_margin_at_burn_out == pytest.approx(
        rocket.static_margin(3.9)
    )
    # The Calisto is stable: about 2.1 calibres at ignition, 3.0 after.
    assert figures.static_margin_at_ignition == pytest.approx(2.13, abs=0.01)
    assert figures.static_margin_at_burn_out == pytest.approx(3.04, abs=0.01)
    assert figures.length == pytest.approx(rocket.length)
    # From the nose cone's tip to the nozzle exit.
    assert figures.length == pytest.approx(1.278 + 1.255)
    assert figures.static_margin_at_ignition_percent_of_length == (
        pytest.approx(rocket.static_margin(0) * 0.127 / 2.533 * 100)
    )
    # One calibre as a share of the length: the diameter over the length.
    assert figures.percent_of_length_per_caliber == pytest.approx(
        0.127 / 2.533 * 100
    )
    assert figures.static_margin_at_burn_out_percent_of_length == (
        pytest.approx(
            figures.static_margin_at_burn_out
            * figures.percent_of_length_per_caliber
        )
    )
    assert figures.axisymmetric is True
    assert figures.static_margin_yaw_at_ignition is None
    assert (figures.radius, figures.area) == (
        0.0635,
        pytest.approx(np.pi * 0.0635**2),
    )
    # 2200 N from the start of the burn.
    weight = 9.80665 * rocket.total_mass(0)
    assert figures.thrust_to_weight_at_ignition == pytest.approx(2200 / weight)
    assert figures.average_thrust_to_weight == pytest.approx(2200 / weight)
    assert figures.I_11_at_ignition == pytest.approx(rocket.I_11(0))
    assert figures.I_11_at_burn_out == pytest.approx(rocket.dry_I_11)
    assert figures.I_33_at_ignition == pytest.approx(rocket.I_33(0))
    assert figures.I_33_at_burn_out == pytest.approx(rocket.I_33(3.9))
    assert figures.nozzle_position == -1.255


def test_the_curves_are_rocketpys(rocketpy_calisto):
    rocket = rocketpy_calisto
    profile = _profile()
    curves = profile.curves
    assert curves.time == pytest.approx(list(np.linspace(0, 3.9, POINTS)))
    for name in TIME_CURVES:
        values = getattr(curves, name)
        assert len(values) == POINTS, name
        expected = [getattr(rocket, name)(t) for t in curves.time]
        assert values == pytest.approx(expected, abs=1e-9), name
    assert curves.total_mass[0] == pytest.approx(rocket.total_mass(0))
    assert curves.total_mass[-1] == pytest.approx(16.241)
    # The propellant gone, nothing is left to make the reduced mass of.
    assert curves.reduced_mass[-1] == pytest.approx(0, abs=1e-9)

    aerodynamics = profile.aerodynamics
    assert aerodynamics.mach == pytest.approx(
        list(np.linspace(*MACH_RANGE, POINTS))
    )
    for name in MACH_CURVES:
        assert len(getattr(aerodynamics, name)) == POINTS, name
    machs = aerodynamics.mach
    assert aerodynamics.center_of_pressure == pytest.approx(
        [rocket.cp_position(m) for m in machs]
    )
    assert aerodynamics.total_lift_coeff_der == pytest.approx(
        [rocket.total_lift_coeff_der(m) for m in machs]
    )
    assert aerodynamics.stability_margin_at_ignition == pytest.approx(
        [rocket.stability_margin(m, 0) for m in machs]
    )
    assert aerodynamics.stability_margin_at_burn_out == pytest.approx(
        [rocket.stability_margin(m, 3.9) for m in machs]
    )
    # At Mach 0 the stability margin is the static margin.
    assert aerodynamics.stability_margin_at_ignition[0] == pytest.approx(
        profile.figures.static_margin_at_ignition
    )
    assert aerodynamics.power_off_drag == [0.5] * POINTS
    assert aerodynamics.power_on_drag == [0.5] * POINTS


def test_the_surfaces(rocketpy_calisto):
    rocket = rocketpy_calisto
    surfaces = _profile().surfaces
    # The rail buttons make no lift, and the parachutes are no surfaces.
    assert [(s.id, s.name, s.kind) for s in surfaces] == [
        ("nose", "Nose cone", "nose"),
        ("fins", "Fins", "fins"),
        ("tail", "Tail", "tail"),
    ]
    nose, fins, tail = surfaces
    # A nose cone's lift slope is 2; a tail that narrows gives a negative.
    assert nose.lift_coeff_der == pytest.approx(2.0)
    assert tail.lift_coeff_der < 0
    assert sum(s.lift_coeff_der for s in surfaces) == pytest.approx(
        rocket.total_lift_coeff_der(0)
    )
    # The center of pressure is the surfaces' weighted by their lift.
    weighted = sum(s.lift_coeff_der * s.center_of_pressure for s in surfaces)
    assert weighted / sum(s.lift_coeff_der for s in surfaces) == (
        pytest.approx(rocket.cp_position(0))
    )
    # A von Karman nose cone's center of pressure is half its length aft of
    # its tip.
    assert nose.center_of_pressure == pytest.approx(1.278 - 0.55829 / 2)
    assert all(s.counted_in_stability for s in surfaces)


def test_the_drawing():
    drawing = _profile().drawing
    assert drawing.coordinate_system_orientation == "tail_to_nose"
    assert drawing.motor_direction == 1
    assert drawing.nozzle_exit == -1.255
    # Five grains of 0.12 m, 0.005 m apart, centerd 0.397 m from the
    # nozzle.
    top = 0.397 + 2 * 0.125 + 0.06
    assert drawing.motor_fore_end == pytest.approx(-1.255 + top)
    assert drawing.motor_aft_end == pytest.approx(-1.255)
    assert drawing.motor_radius == 0.033
    centers = drawing.center_of_mass
    figures = _profile().figures
    assert (
        centers.without_motor,
        centers.dry,
        centers.at_ignition,
        centers.at_burn_out,
        drawing.center_of_pressure,
    ) == (
        figures.center_of_mass_without_motor,
        figures.center_of_dry_mass,
        figures.center_of_mass_at_ignition,
        figures.center_of_mass_at_burn_out,
        figures.center_of_pressure,
    )
    assert (drawing.extent.x_min, drawing.extent.x_max) == (-1.255, 1.278)


def test_the_other_direction_of_the_axis_mirrors_the_positions():
    tail_first = _profile()
    nose_first = _profile(_from_the_nose(ROCKET))
    assert nose_first.problems == []
    a, b = tail_first.figures, nose_first.figures
    for name in (
        "static_margin_at_ignition",
        "static_margin_at_burn_out",
        "static_margin_at_ignition_percent_of_length",
        "percent_of_length_per_caliber",
        "length",
        "total_mass_at_ignition",
        "thrust_to_weight_at_ignition",
        "I_11_at_ignition",
        "I_33_at_burn_out",
        "total_lift_coeff_der",
    ):
        assert getattr(b, name) == pytest.approx(getattr(a, name)), name
    for name in (
        "center_of_mass_without_motor",
        "center_of_dry_mass",
        "center_of_mass_at_ignition",
        "center_of_mass_at_burn_out",
        "center_of_pressure",
        "nozzle_position",
    ):
        assert getattr(b, name) == pytest.approx(TIP - getattr(a, name)), name
    assert nose_first.curves.static_margin == pytest.approx(
        tail_first.curves.static_margin
    )
    assert nose_first.curves.center_of_mass == pytest.approx(
        [TIP - x for x in tail_first.curves.center_of_mass]
    )
    assert nose_first.aerodynamics.stability_margin_at_burn_out == (
        pytest.approx(tail_first.aerodynamics.stability_margin_at_burn_out)
    )
    assert nose_first.aerodynamics.center_of_pressure == pytest.approx(
        [TIP - x for x in tail_first.aerodynamics.center_of_pressure]
    )
    assert [
        (s.id, s.center_of_pressure, s.lift_coeff_der)
        for s in nose_first.surfaces
    ] == [
        (s.id, pytest.approx(TIP - s.center_of_pressure), s.lift_coeff_der)
        for s in tail_first.surfaces
    ]
    drawing = nose_first.drawing
    assert drawing.coordinate_system_orientation == "nose_to_tail"
    # The motor's coordinates still grow from its nozzle forwards.
    assert drawing.motor_direction == -1
    assert drawing.nozzle_exit == pytest.approx(TIP + 1.255)
    assert drawing.motor_fore_end == pytest.approx(
        TIP - tail_first.drawing.motor_fore_end
    )
    assert (drawing.extent.x_min, drawing.extent.x_max) == (
        pytest.approx(0),
        pytest.approx(TIP + 1.255),
    )


def test_a_rocket_with_no_parts():
    profile = _profile(_rocket())
    figures = profile.figures
    # Its masses and centers of mass are there, its aerodynamics are not.
    assert figures.total_mass_at_ignition == pytest.approx(
        _profile().figures.total_mass_at_ignition
    )
    assert figures.center_of_mass_at_ignition == pytest.approx(
        _profile().figures.center_of_mass_at_ignition
    )
    assert (
        figures.center_of_pressure,
        figures.static_margin_at_ignition,
        figures.static_margin_at_burn_out,
        figures.static_margin_at_ignition_percent_of_length,
        figures.percent_of_length_per_caliber,
        figures.length,
        figures.total_lift_coeff_der,
    ) == (None, None, None, None, None, None, 0.0)
    assert profile.surfaces == []
    assert profile.curves.static_margin is None
    assert len(profile.curves.total_mass) == POINTS
    aerodynamics = profile.aerodynamics
    assert aerodynamics.center_of_pressure == [None] * POINTS
    assert aerodynamics.stability_margin_at_ignition == [None] * POINTS
    assert aerodynamics.total_lift_coeff_der == [0.0] * POINTS
    assert aerodynamics.power_off_drag == [0.5] * POINTS
    assert profile.drawing.center_of_pressure is None
    (found,) = profile.problems
    assert (found.stage, found.part, found.field, found.severity) == (
        "rocket",
        None,
        None,
        "warning",
    )
    assert found.message == (
        "Nothing on the rocket makes lift, so it has no center of pressure "
        "and no static margin: add a nose cone and a fin set."
    )


def test_a_rocket_with_a_nose_cone_alone():
    profile = _profile(_rocket(NOSE))
    messages = [p.message for p in profile.problems]
    assert messages[0] == (
        "The rocket has no fins and no tail, so nothing behind its center of "
        "mass holds it straight: add a fin set."
    )
    assert messages[1].startswith(
        "The rocket is unstable at ignition and at burnout: its static "
        "margin is -9.60 calibres at ignition and -8.69 at burnout"
    )
    assert len(messages) == 2


def test_an_unstable_rocket():
    # The mass of the rocket behind its fins.
    profile = _profile(
        _rocket(NOSE, FINS, TAIL, center_of_mass_without_motor=-1.2)
    )
    figures = profile.figures
    assert figures.static_margin_at_ignition < 0
    assert figures.static_margin_at_burn_out < 0
    (found,) = profile.problems
    assert (found.stage, found.part, found.field, found.severity) == (
        "rocket",
        None,
        None,
        "warning",
    )
    assert found.message == (
        "The rocket is unstable at ignition and at burnout: its static "
        f"margin is {figures.static_margin_at_ignition:.2f} calibres at "
        f"ignition and {figures.static_margin_at_burn_out:.2f} at burnout, "
        "so its center of pressure is ahead of its center of mass. Move the "
        "center of mass forward (mass in the nose) or the center of pressure "
        "back (larger fins, or fins further back)."
    )


def test_a_rocket_unstable_only_at_ignition():
    # Heavy propellant aft makes it unstable until it burns.
    motor = {**MOTOR, "grain_density": 18150}
    profile = _profile(
        _rocket(NOSE, FINS, TAIL, center_of_mass_without_motor=-0.2),
        motor,
    )
    figures = profile.figures
    assert figures.static_margin_at_ignition < 0
    assert figures.static_margin_at_burn_out > 0
    (found,) = profile.problems
    assert found.message.startswith(
        "The rocket is unstable at ignition: its static margin is "
        f"{figures.static_margin_at_ignition:.2f} calibres then, so"
    )


def test_a_large_static_margin_is_no_warning():
    profile = _profile(
        _rocket(NOSE, FINS, TAIL, center_of_mass_without_motor=1.0)
    )
    assert profile.figures.static_margin_at_burn_out > 8
    assert profile.problems == []


def test_a_rocket_without_a_nose_cone():
    profile = _profile(_rocket(FINS, TAIL))
    assert profile.figures.length is None
    assert profile.figures.static_margin_at_ignition_percent_of_length is None
    (found,) = profile.problems
    assert (found.part, found.field) == (None, None)
    assert found.message == (
        "The rocket has no nose cone, so its lift comes from the other parts "
        "alone and RocketPy cannot measure its length. Add a nose cone, "
        "unless another part stands for it."
    )


def test_a_given_length_is_the_length():
    profile = _profile(_rocket(FINS, TAIL, length=2.0))
    assert profile.figures.length == 2.0
    assert profile.figures.static_margin_at_burn_out_percent_of_length == (
        pytest.approx(
            profile.figures.static_margin_at_burn_out * 0.127 / 2 * 100
        )
    )


@pytest.mark.parametrize(
    "rocket, part, field, said",
    [
        (
            _rocket(NOSE, {**FINS, "position": 1.5}, TAIL),
            "fins",
            "position",
            "Fins is at 1.5 m, ahead of the nose cone's tip at 1.278 m, and "
            "nothing of a rocket is ahead of its nose: check its position. "
            "Positions here grow towards the nose (tail_to_nose).",
        ),
        (
            _rocket(NOSE, FINS, TAIL, center_of_mass_without_motor=1.3),
            None,
            "center_of_mass_without_motor",
            "The center of mass without the motor is at 1.3 m, ahead of the "
            "nose cone's tip",
        ),
        (
            _rocket(NOSE, FINS, TAIL, motor_position=1.0),
            None,
            "motor_position",
            "The motor's fore end is at 1.707 m, ahead of the nose cone's tip",
        ),
        (
            _from_the_nose(
                _rocket(
                    NOSE,
                    FINS,
                    TAIL,
                    {
                        "id": "buttons",
                        "name": "Rail buttons",
                        "kind": "rail_buttons",
                        "upper_button_position": 1.4,
                        "lower_button_position": -0.618,
                    },
                )
            ),
            "buttons",
            "upper_button_position",
            "Rail buttons is at -0.122 m, ahead of the nose cone's tip at 0 "
            "m, and nothing of a rocket is ahead of its nose: check its "
            "upper button position. Positions here grow towards the tail "
            "(nose_to_tail).",
        ),
    ],
    ids=["fins", "center of mass", "motor", "rail buttons from the nose"],
)
def test_a_position_ahead_of_the_nose(rocket, part, field, said):
    ahead = [
        p
        for p in _profile(rocket).problems
        if "ahead of the nose cone's tip" in p.message
    ]
    (found,) = ahead
    assert (found.stage, found.part, found.field, found.severity) == (
        "rocket",
        part,
        field,
        "warning",
    )
    assert found.message.startswith(said)


def test_a_part_left_out_of_the_stability():
    canard = {
        "id": "canard",
        "name": "Canard",
        "kind": "generic_surface",
        "reference_area": 0.01,
        "reference_length": 0.1,
        "coefficients": {
            "cN": {
                "variables": ["alpha"],
                "points": [[-0.2, -0.4], [0.2, 0.4]],
            }
        },
        "position": 0.5,
    }
    counted = _profile(_rocket(NOSE, FINS, TAIL, canard))
    left_out = _profile(
        _rocket(NOSE, FINS, TAIL, {**canard, "active_during": "power_on"})
    )
    switched_off = _profile(
        _rocket(NOSE, FINS, TAIL, {**canard, "active": False})
    )
    # A canard on one axis: RocketPy counts it in the pitch plane only.
    assert counted.figures.axisymmetric is False
    assert counted.figures.static_margin_yaw_at_ignition is not None
    assert counted.figures.static_margin_yaw_at_ignition != pytest.approx(
        counted.figures.static_margin_at_ignition
    )
    assert [p.message for p in counted.problems] == [
        "The rocket is not the same in every plane through its axis, so its "
        "center of pressure and its margins here are those of the pitch "
        "plane; the figures give the yaw plane's static margins beside them."
    ]
    calisto = _profile(_rocket(NOSE, FINS, TAIL))
    for profile, field, words in (
        (left_out, "active_during", "acts only while the motor burns"),
        (switched_off, "active", "starts the flight switched off"),
    ):
        canard_surface = profile.surfaces[-1]
        assert (canard_surface.id, canard_surface.counted_in_stability) == (
            "canard",
            False,
        )
        assert profile.figures.center_of_pressure == pytest.approx(
            calisto.figures.center_of_pressure
        )
        (found,) = profile.problems
        assert (found.part, found.field, found.severity) == (
            "canard",
            field,
            "warning",
        )
        assert found.message.startswith(f"Canard {words}, so RocketPy")


def test_control_fins_stand_for_the_fins_they_turn():
    turned = _profile(_rocket(NOSE, FINS, TAIL_FINS, TAIL), points=3)
    fixed = _profile(_rocket(NOSE, FINS, TAIL), points=3)
    assert [s.id for s in turned.surfaces] == ["nose", "tail-fins", "tail"]
    assert turned.surfaces[1].kind == "control_fins"
    assert turned.figures.center_of_pressure == pytest.approx(
        fixed.figures.center_of_pressure
    )
    assert turned.surfaces[1].lift_coeff_der == pytest.approx(
        fixed.surfaces[1].lift_coeff_der
    )


def test_two_fins_are_one_surface_of_the_fin_set():
    """Two fins across the pitch plane lift there as a set of 4 does; RocketPy
    holds them as two fins, the profile as the one part."""
    two = {
        **FINS,
        "n": 2,
        "angular_positions": [90, 270],
        "cant_angles": [1.0, -1.0],
    }
    profile = _profile(_rocket(NOSE, two, TAIL), points=3)
    four = _profile(_rocket(NOSE, FINS, TAIL), points=3)
    assert [(s.id, s.name, s.kind) for s in profile.surfaces] == [
        ("nose", "Nose cone", "nose"),
        ("fins", "Fins", "fins"),
        ("tail", "Tail", "tail"),
    ]
    fins = profile.surfaces[1]
    assert fins.counted_in_stability
    assert fins.lift_coeff_der == pytest.approx(
        four.surfaces[1].lift_coeff_der, rel=1e-3
    )
    assert sum(s.lift_coeff_der for s in profile.surfaces) == pytest.approx(
        profile.figures.total_lift_coeff_der
    )
    assert fins.center_of_pressure == pytest.approx(
        four.surfaces[1].center_of_pressure, abs=1e-3
    )
    figures = profile.figures
    assert not figures.axisymmetric
    assert figures.static_margin_at_burn_out == pytest.approx(
        four.figures.static_margin_at_burn_out, rel=1e-3
    )
    # Nothing lifts in the yaw plane but the nose cone and the tail.
    assert figures.static_margin_yaw_at_burn_out < 0
    assert profile.drawing.extent.x_min == four.drawing.extent.x_min
    assert all(
        len(curve) == 3 for curve in profile.curves.model_dump().values()
    )


def test_one_fin_lifts_only_in_the_yaw_plane_at_0_degrees():
    profile = _profile(_rocket(NOSE, {**FINS, "n": 1}, TAIL), points=3)
    without = _profile(_rocket(NOSE, TAIL), points=3)
    fins = profile.surfaces[1]
    assert (fins.id, fins.lift_coeff_der) == ("fins", 0.0)
    figures = profile.figures
    # The pitch plane's margin is that of the rocket without the fin.
    assert figures.static_margin_at_burn_out == pytest.approx(
        without.figures.static_margin_at_burn_out
    )
    assert (
        figures.static_margin_yaw_at_burn_out
        > figures.static_margin_at_burn_out
    )


def test_air_brakes_make_no_lift():
    profile = _profile(
        _rocket(NOSE, FINS, TAIL, {**AIR_BRAKES, "position": -0.5})
    )
    assert [s.id for s in profile.surfaces] == ["nose", "fins", "tail"]
    assert profile.problems == []


def test_whole_rocket_aerodynamics():
    aerodynamics = {
        "kind": "coefficients",
        "file": {"name": "calisto.csv"},
        "coefficients": {
            "cN": {
                "variables": ["alpha"],
                "points": [[-0.2, -2.0], [0.2, 2.0]],
            },
            "cY": {
                "variables": ["beta"],
                "points": [[-0.2, 2.0], [0.2, -2.0]],
            },
            "cA": 0.4,
        },
        "overwrite": True,
        "position": -0.6,
    }
    profile = _profile(_rocket(NOSE, FINS, aerodynamics=aerodynamics))
    # The model replaces the parts and the drag curves.
    ((surface,),) = [profile.surfaces]
    assert (surface.id, surface.kind, surface.name) == (
        None,
        "aerodynamics",
        "Full body aerodynamics",
    )
    assert surface.center_of_pressure == pytest.approx(-0.6)
    assert surface.lift_coeff_der == pytest.approx(10.0)
    assert profile.figures.center_of_pressure == pytest.approx(-0.6)
    # RocketPy's own drag curves are cleared, so the drag is the model's
    # axial force.
    assert profile.aerodynamics.power_off_drag == pytest.approx([0.4] * POINTS)
    assert profile.aerodynamics.power_on_drag == pytest.approx([0.4] * POINTS)
    # No nose cone left to measure the length from.
    assert profile.figures.length is None
    assert profile.problems == []


def test_a_linear_whole_rocket_model():
    aerodynamics = {
        "kind": "coefficients",
        "coefficients": {
            "cN_alpha": 10.0,
            "cA_0": {
                "variables": ["mach"],
                "points": [[0.0, 0.3], [2.0, 0.5]],
            },
        },
        "linear": True,
        "axisymmetric": True,
        "overwrite": True,
        "position": -0.6,
    }
    profile = _profile(_rocket(NOSE, FINS, aerodynamics=aerodynamics))
    ((surface,),) = [profile.surfaces]
    assert (surface.id, surface.kind, surface.name) == (
        None,
        "aerodynamics",
        "Full body aerodynamics",
    )
    assert surface.center_of_pressure == pytest.approx(-0.6)
    assert surface.lift_coeff_der == pytest.approx(10.0)
    assert profile.figures.center_of_pressure == pytest.approx(-0.6)
    # Filled in by axisymmetric, so the rocket is the same in every plane.
    assert profile.figures.axisymmetric is True
    assert profile.aerodynamics.total_lift_coeff_der == pytest.approx(
        [10.0] * POINTS
    )
    # The drag is the model's axial force at zero angle, cA_0.
    drag = [0.3 + 0.1 * mach for mach in profile.aerodynamics.mach]
    assert profile.aerodynamics.power_off_drag == pytest.approx(drag)
    assert profile.aerodynamics.power_on_drag == pytest.approx(drag)
    assert profile.problems == []


def test_the_drag_follows_an_axial_force_written_as_an_expression():
    expression = {"expression": "0.3 + 0.1 * mach**2"}
    aerodynamics = {
        "kind": "coefficients",
        "coefficients": {
            "cN": {"expression": "2 * alpha"},
            "cY": {"expression": "-2 * beta"},
            "cA": expression,
        },
        "overwrite": True,
        "position": -0.6,
    }
    profile = _profile(_rocket(NOSE, FINS, aerodynamics=aerodynamics))
    # The drag curves are cleared, so the drag is the model's cA.
    drag = [0.3 + 0.1 * mach**2 for mach in profile.aerodynamics.mach]
    assert profile.aerodynamics.mach[-1] == MACH_RANGE[1]
    assert profile.aerodynamics.power_off_drag == pytest.approx(drag)
    assert profile.aerodynamics.power_on_drag == pytest.approx(drag)
    ((surface,),) = [profile.surfaces]
    assert surface.lift_coeff_der == pytest.approx(2.0)
    assert profile.problems == []
    # Added to the parts, it is added to their drag.
    calisto = _profile(_rocket(NOSE, FINS))
    added = {**aerodynamics, "overwrite": False}
    profile = _profile(_rocket(NOSE, FINS, aerodynamics=added))
    assert profile.aerodynamics.power_off_drag == pytest.approx(
        [d + e for d, e in zip(calisto.aerodynamics.power_off_drag, drag)]
    )


def test_a_linear_generic_surface_adds_its_axial_force_to_the_drag():
    surface = {
        "id": "body-lift",
        "name": "Body lift",
        "kind": "generic_surface",
        "reference_area": 0.0127,
        "reference_length": 0.127,
        "coefficients": {"cN_alpha": 0.5, "cA_0": 0.2},
        "linear": True,
        "axisymmetric": True,
        "position": 0.5,
    }
    calisto = _profile(_rocket(NOSE, FINS, TAIL))
    profile = _profile(_rocket(NOSE, FINS, TAIL, surface))
    assert [s.id for s in profile.surfaces] == [
        "nose",
        "fins",
        "tail",
        "body-lift",
    ]
    added = profile.surfaces[-1]
    assert added.counted_in_stability is True
    scale = 0.0127 / (np.pi * ROCKET["radius"] ** 2)
    assert added.lift_coeff_der == pytest.approx(scale * 0.5)
    assert profile.aerodynamics.power_off_drag == pytest.approx(
        [d + scale * 0.2 for d in calisto.aerodynamics.power_off_drag]
    )
    assert profile.problems == []


def test_a_rocket_with_a_parachute_triggered_by_code(sidecar):
    drogue = {
        **DROGUE,
        "trigger": {
            "kind": "code",
            "code": "def trigger(context):\n    return context.time > 6\n",
        },
    }
    profile = _profile(_rocket(NOSE, FINS, TAIL, drogue))
    assert profile.problems == []
    assert profile.figures.static_margin_at_ignition == pytest.approx(
        _profile(_rocket(NOSE, FINS, TAIL)).figures.static_margin_at_ignition
    )


def test_a_rocket_with_a_controller_and_an_effector(sidecar):
    controller = {
        "id": "ctrl",
        "name": "Apogee controller",
        "kind": "controller",
        "controller_kind": "sampled",
        "sampling_rate": 10,
        "code": "def controller(context):\n    pass\n",
    }
    profile = _profile(_rocket(NOSE, FINS, TAIL, controller, THRUST_EFFECTOR))
    assert profile.problems == []
    assert [s.id for s in profile.surfaces] == ["nose", "fins", "tail"]


def test_code_that_cannot_be_read_is_a_problem_on_its_part(sidecar):
    controller = {
        "id": "ctrl",
        "name": "Apogee controller",
        "kind": "controller",
        "controller_kind": "sampled",
        "sampling_rate": 10,
        "code": "def controller(context:\n    pass\n",
    }
    with pytest.raises(BuildError) as error:
        _profile(_rocket(NOSE, FINS, controller))
    (found,) = error.value.problems
    assert (found.stage, found.part, found.field) == ("rocket", "ctrl", "code")
    assert found.message.startswith("Apogee controller, line 1")


def test_code_is_refused_outside_the_sidecar(monkeypatch):
    monkeypatch.delenv("SIDECAR_MODE", raising=False)
    with pytest.raises(BuildError) as error:
        _profile(_rocket(NOSE, FINS, THRUST_EFFECTOR))
    (found,) = error.value.problems
    assert (found.stage, found.part, found.field) == (
        "rocket",
        "gimbal",
        "code",
    )
    assert "does not run" in found.message


def test_a_motor_that_cannot_be_built_is_refused():
    with pytest.raises(BuildError) as error:
        _profile(motor={**MOTOR, "grain_initial_inner_radius": 0.033})
    (found,) = error.value.problems
    assert (found.stage, found.field) == (
        "motor",
        "grain_initial_inner_radius",
    )


def test_a_part_rocketpy_refuses_is_refused_on_that_part():
    with pytest.raises(BuildError) as error:
        _profile(_rocket(NOSE, BAD_FINS))
    (found,) = error.value.problems
    assert (found.stage, found.part, found.field) == (
        "rocket",
        "fins",
        "shape_points",
    )


def test_the_points():
    profile = _profile(points=2)
    assert profile.curves.time == [0.0, 3.9]
    assert profile.aerodynamics.mach == [0.0, 2.0]
