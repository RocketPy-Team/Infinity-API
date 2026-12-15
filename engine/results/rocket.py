"""What the Rocket page asks of the engine, and what it gets back: the
rocket's figures, its curves against time from burn start to burn out, its
aerodynamics against Mach number, the center of pressure of each of its
lifting parts, and what the app needs to draw it to scale with its motor.

The rocket is built with its motor as a flight builds them (the motor by
``engine.builders.motor``, the rocket and its parts by
``engine.builders.rocket``, code written by the user compiled in a
``CodeScope``), without the environment and without flying, so the page
shows what RocketPy computes. Names follow RocketPy's attributes; units are
SI (m, kg, s, kg m^2).

Every position is along the rocket's axis in the rocket's own coordinates,
as the spec gives positions: growing towards the nose for ``tail_to_nose``,
towards the tail for ``nose_to_tail``, from the origin the spec measures
from. Margins are in calibres (the rocket's diameter) and are positive for a
stable rocket, whichever way the axis runs.

"Ignition" is the motor's burn start time and "burnout" its burn out time.
RocketPy works the center of pressure and the margins out for the rocket
after burnout (its ``stability_phase``, "power_off"): a part active only
while the motor burns, or that starts the flight switched off, is left out
of them, during the burn too.
"""

from __future__ import annotations

import math
import warnings
from typing import Callable, Literal, Optional

import numpy as np
from pydantic import BaseModel, Field, model_validator
from pydantic_core import InitErrorDetails

from engine.builders.expressions import FLOW_VARIABLES
from engine.results.motor import (
    FiniteFloat,
    Samples,
    _parts_span,
    _raised,
    _refusal,
    _samples,
    _value,
    _why,
    motor_drawing,
)
from engine.specs.common import (
    BuildError,
    Id,
    Problem,
    SpecModel,
    check_names,
    code_name,
    problem,
)
from engine.specs.motor import MotorSpec
from engine.specs.rocket import RocketSpec
from engine.views.interface import ApiBaseView

# The Mach numbers the aerodynamics are read at: ``points`` of them, evenly
# spaced from the first to the last, both included.
MACH_RANGE = (0.0, 2.0)

# Standard gravity, m/s^2: what RocketPy's ``thrust_to_weight`` divides by.
STANDARD_GRAVITY = 9.80665

# Below this a lift coefficient derivative (1/rad) is taken as none.
_NO_LIFT = 1e-12

# ---- the request ----


class RocketProfileRequest(SpecModel):
    """A rocket and its motor to show: its curves sampled at ``points``
    times from burn start to burn out, its aerodynamics at ``points`` Mach
    numbers from 0 to 2."""

    rocket: RocketSpec
    motor: MotorSpec
    points: int = Field(200, ge=2, le=2000)


# The most points a coefficient's expression is read at in one request.
COEFFICIENT_POINTS = 2000


class CoefficientPointsRequest(SpecModel):
    """A coefficient's expression a person typed, to be read at points for
    a plot of it, on a surface with ``controls`` (none for the model of the
    whole rocket). Each of ``points`` gives the value of each of
    ``variables``, in their order: RocketPy's names for a coefficient's
    variables (``alpha``, ``mach`` and the rest) and the controls. A
    variable the expression uses that is not among them is taken as 0.
    With no points the answer only says what the expression uses."""

    text: str
    controls: list[str] = Field(default_factory=list)
    variables: list[str] = Field(default_factory=list)
    # 0 to 2000 rows, each as long as ``variables``.
    points: list[list[FiniteFloat]] = Field(default_factory=list)

    @model_validator(mode="after")
    def _points_of_the_variables(self):
        errors: list[InitErrorDetails] = []

        def refuse(field: str, message: str) -> None:
            errors.append(_refusal(field, getattr(self, field), message))

        try:
            check_names(self.controls, "control")
        except ValueError as error:
            refuse("controls", str(error))
        known = (*FLOW_VARIABLES, *self.controls)
        unknown = [name for name in self.variables if name not in known]
        if unknown:
            refuse(
                "variables",
                f"'{unknown[0]}' is neither a variable of a coefficient nor "
                f"one of the controls: the variables are "
                f"{', '.join(FLOW_VARIABLES)} and the controls.",
            )
        elif len(set(self.variables)) != len(self.variables):
            refuse("variables", "Each variable must be named only once.")
        if len(self.points) > COEFFICIENT_POINTS:
            refuse(
                "points",
                f"Give at most {COEFFICIENT_POINTS} points to read the "
                f"expression at: {len(self.points)} are too many.",
            )
        width = len(self.variables)
        for k, row in enumerate(self.points):
            if len(row) != width:
                refuse(
                    "points",
                    f"Each point needs {width} "
                    f"{'value' if width == 1 else 'values'}, one per "
                    f"variable: point {k + 1} has {len(row)}.",
                )
                break
        return _raised(self, errors)


# ---- the profile ----


class RocketFigures(BaseModel):
    """The rocket's figures with its motor, SI. A figure is None when
    RocketPy gives no finite value for it. Positions are in the rocket's
    coordinates (see the module); margins are in calibres, positive for a
    stable rocket."""

    # The times ignition and burnout are read at, s (the motor's
    # ``burn_start_time`` and ``burn_out_time``).
    burn_start_time: float
    burn_out_time: float

    # kg. The rocket without its motor (RocketPy's ``mass``, the spec's).
    mass_without_motor: float
    # The motor without propellant (the motor's ``dry_mass``).
    motor_dry_mass: float
    # The propellant at ignition (the motor's ``propellant_initial_mass``).
    propellant_initial_mass: Optional[float]
    # The rocket and its motor without propellant (RocketPy's ``dry_mass``).
    dry_mass: float
    # The rocket, the motor and its propellant (RocketPy's ``total_mass``).
    total_mass_at_ignition: Optional[float]
    total_mass_at_burn_out: Optional[float]
    # The dry mass over the total mass at ignition (RocketPy's
    # ``structural_mass_ratio``).
    structural_mass_ratio: Optional[float]

    # Positions, m. The rocket without its motor, as the spec gives it
    # (RocketPy's ``center_of_mass_without_motor``).
    center_of_mass_without_motor: float
    # With the motor, without propellant (RocketPy's
    # ``center_of_dry_mass_position``).
    center_of_dry_mass: float
    # With the motor and its propellant (RocketPy's ``center_of_mass``).
    center_of_mass_at_ignition: Optional[float]
    center_of_mass_at_burn_out: Optional[float]
    # At Mach 0 (RocketPy's ``cp_position``). None when nothing on the rocket
    # makes lift, where RocketPy keeps 0 m in its place.
    center_of_pressure: Optional[float]
    # The sum over the parts of how fast their normal force coefficient
    # grows with the angle of attack, at Mach 0, 1/rad, referenced to the
    # rocket's cross section (RocketPy's ``total_lift_coeff_der``).
    total_lift_coeff_der: float

    # Calibres: from the center of mass to the center of pressure at Mach 0,
    # over the rocket's diameter (RocketPy's ``static_margin``). None when
    # nothing makes lift.
    static_margin_at_ignition: Optional[float]
    static_margin_at_burn_out: Optional[float]
    # The same distance as a share of the rocket's length, in percent; None
    # when the length is not known.
    static_margin_at_ignition_percent_of_length: Optional[float]
    static_margin_at_burn_out_percent_of_length: Optional[float]
    # What one calibre of any of the rocket's margins is as a share of its
    # length, in percent: its diameter over its length, times 100, as
    # RocketPy's prints and plots take it. None when the length is not
    # known.
    percent_of_length_per_caliber: Optional[float] = None
    # False when the rocket is not the same in every plane through its axis
    # (RocketPy's ``is_axisymmetric``): the center of pressure and the margins
    # above are then those of the pitch plane, and the yaw plane's static
    # margins (RocketPy's ``static_margin_yaw``) are given here; None for an
    # axisymmetric rocket, whose two planes are the same.
    axisymmetric: bool
    static_margin_yaw_at_ignition: Optional[float]
    static_margin_yaw_at_burn_out: Optional[float]

    # m. From the nose cone's tip to the aft-most of the tails, the fins and
    # the nozzle (RocketPy's ``length``), or the spec's when it gives one.
    # None without a nose cone, or without anything aft, and no length given.
    length: Optional[float]
    radius: float
    # The cross section, m^2 (RocketPy's ``area``).
    area: float

    # RocketPy's ``thrust_to_weight`` at ignition: the motor's thrust then
    # over the total mass then times standard gravity (9.80665 m/s^2). A
    # thrust curve that starts at 0 N gives 0 here.
    thrust_to_weight_at_ignition: Optional[float]
    # The motor's average thrust over the total mass at ignition times
    # standard gravity.
    average_thrust_to_weight: Optional[float]

    # kg m^2, of the rocket with its motor and the propellant left, about
    # the center of dry mass (where RocketPy takes them, not about the
    # center of mass at that time): I_11 across the axis (I_22 is the same
    # for a rocket given so), I_33 about it (RocketPy's ``I_11``, ``I_33``).
    I_11_at_ignition: Optional[float]
    I_11_at_burn_out: Optional[float]
    I_33_at_ignition: Optional[float]
    I_33_at_burn_out: Optional[float]

    # Where the motor's nozzle exit is on the rocket, m (RocketPy's
    # ``nozzle_position``).
    nozzle_position: float


class RocketCurves(BaseModel):
    """Curves against ``time``: ``points`` times in s evenly spaced from
    burn start to burn out, every list as long as ``time``. A whole curve is
    None when RocketPy cannot give it."""

    time: list[float]
    # kg (RocketPy's ``total_mass``).
    total_mass: Optional[Samples]
    # Position, m (RocketPy's ``center_of_mass``).
    center_of_mass: Optional[Samples]
    # Calibres, at Mach 0 (RocketPy's ``static_margin``, which RocketPy
    # holds at 200 times from 0 s to burn out and interpolates between
    # them). None when nothing makes lift.
    static_margin: Optional[Samples]
    # kg m^2, about the center of dry mass (RocketPy's ``I_11``, ``I_33``).
    I_11: Optional[Samples]
    I_33: Optional[Samples]
    # kg: the propellant's mass times the dry mass over their sum
    # (RocketPy's ``reduced_mass``).
    reduced_mass: Optional[Samples]
    # The motor's thrust over the total mass times standard gravity
    # (RocketPy's ``thrust_to_weight``).
    thrust_to_weight: Optional[Samples]


class RocketAerodynamics(BaseModel):
    """Against ``mach``: ``points`` Mach numbers evenly spaced from 0 to 2
    (``MACH_RANGE``), every list as long as ``mach``. A value is None at a
    Mach number where RocketPy gives no finite one, and the center of
    pressure and the margins are None where nothing makes lift."""

    mach: list[float]
    # Position, m (RocketPy's ``cp_position``).
    center_of_pressure: Optional[Samples]
    # Calibres, at zero angle of attack, with the center of mass at ignition
    # and at burnout (RocketPy's ``stability_margin``, of Mach and time).
    stability_margin_at_ignition: Optional[Samples]
    stability_margin_at_burn_out: Optional[Samples]
    # The drag coefficients the flight uses at zero angle of attack, after
    # burnout and while the motor burns: RocketPy's own curves
    # (``power_off_drag``, ``power_on_drag``: the spec's, held at their ends
    # past them, and 0 when whole-rocket aerodynamics replace them), plus
    # the axial force coefficient of every surface that gives one (the
    # whole-rocket aerodynamics, a generic surface) and is active then,
    # brought to the rocket's cross section. Controls are at the values
    # they start at, the rates and the Reynolds number at 0. Air brakes
    # are not counted: what they add is theirs to set in flight.
    power_off_drag: Optional[Samples]
    power_on_drag: Optional[Samples]
    # 1/rad, referenced to the rocket's cross section (RocketPy's
    # ``total_lift_coeff_der``).
    total_lift_coeff_der: Optional[Samples]


class SurfaceProfile(BaseModel):
    """One aerodynamic part that makes lift, as RocketPy counts it: a nose
    cone, a fin set, a tail, control fins, a generic surface, air brakes
    that make lift, and the whole-rocket aerodynamics. A fin set of 1 or 2
    fins, which RocketPy holds as single fins, is one entry: its lift is
    theirs added up, its center of pressure theirs weighted by their lift in
    both planes."""

    # The part's id; None for the whole-rocket aerodynamics of the spec's
    # ``aerodynamics``.
    id: Optional[Id]
    name: str
    # The part's ``kind``; "aerodynamics" for the whole-rocket aerodynamics.
    kind: str
    # Its center of pressure at Mach 0 on the rocket, m (the point RocketPy
    # adds into the rocket's, as its own print of the rocket gives it).
    center_of_pressure: float
    # How fast its normal force coefficient grows with the angle of attack,
    # at Mach 0, 1/rad, referenced to the rocket's cross section, so the
    # parts' values add up to the rocket's ``total_lift_coeff_der``. A tail
    # that narrows towards the back gives a negative one.
    lift_coeff_der: float
    # False for a part RocketPy leaves out of the center of pressure and
    # the margins: one active only while the motor burns, or that starts
    # the flight switched off.
    counted_in_stability: bool


class RocketCentersOfMass(BaseModel):
    """Positions, m (see ``RocketFigures`` for each)."""

    without_motor: float
    dry: float
    at_ignition: Optional[float]
    at_burn_out: Optional[float]


class AxialExtent(BaseModel):
    """From one end to the other along the axis, m: the smaller and the
    larger position."""

    x_min: float
    x_max: float


class RocketDrawing(BaseModel):
    """What the app needs, beyond the spec, to draw the rocket to scale
    with its motor. The app draws the parts from the spec, and the motor's
    pieces from the motor's profile drawing, whose positions x are in the
    motor's coordinates: on the rocket each is at ``motor_position +
    motor_direction * x``."""

    coordinate_system_orientation: Literal["tail_to_nose", "nose_to_tail"]
    # 1 when the motor's coordinates grow the way the rocket's do, -1 when
    # they grow the other way.
    motor_direction: Literal[1, -1]
    # The nozzle exit on the rocket, m (RocketPy's ``nozzle_position``).
    nozzle_exit: float
    # The motor's ends on the rocket, m: of its nozzle exit, grains,
    # chamber and tanks, the one nearest the nose and the one farthest.
    motor_fore_end: float
    motor_aft_end: float
    # The largest radius of those pieces, m.
    motor_radius: float
    center_of_mass: RocketCentersOfMass
    # At Mach 0, m; None when nothing makes lift.
    center_of_pressure: Optional[float]
    # What the drawing covers: the parts RocketPy measures its length from
    # (nose cones, fins, tails), the other aerodynamic parts' positions, the
    # rail buttons, the motor, and the centers above.
    extent: AxialExtent


class RocketProfile(ApiBaseView):
    """Everything the Rocket page shows of a rocket with its motor before
    any flight. ``problems`` are warnings, on the rocket stage: things that
    do not keep the rocket from being built but that a person should see."""

    message: str = "Rocket profile"
    problems: list[Problem] = Field(default_factory=list)
    figures: RocketFigures
    curves: RocketCurves
    aerodynamics: RocketAerodynamics
    # In the order RocketPy holds them (the spec's order of the parts).
    surfaces: list[SurfaceProfile] = Field(default_factory=list)
    drawing: RocketDrawing


class CoefficientPoints(ApiBaseView):
    """A coefficient's expression read at points: each row is a point, the
    value of each of the request's ``variables``, followed by the
    expression's value there, in the order of the points. ``used`` is what
    the expression uses: RocketPy's variables in RocketPy's order, then
    the controls. A point with no finite value is left out, and a warning
    on ``text`` says where the first is and why. An expression that cannot
    be read, or has no value at any point, is an error on ``text``; there
    are no rows then, and nothing is used of one that cannot be read."""

    message: str = "Expression read"
    problems: list[Problem] = Field(default_factory=list)
    rows: list[list[float]] = Field(default_factory=list)
    used: list[str] = Field(default_factory=list)


# ---- the profile, worked out ----


def rocket_profile(
    rocket_spec: RocketSpec, motor_spec: MotorSpec, points: int = 200
) -> RocketProfile:
    """The profile the page shows for ``rocket_spec`` with ``motor_spec``.

    Raises :class:`BuildError` for a motor that cannot be built (problems on
    the motor stage) or a rocket that cannot be built (on the rocket stage,
    on its parts and fields), with RocketPy's reason when it fails in a way
    the builders do not place.
    """
    from engine.builders.code import CodeScope
    from engine.builders.motor import build_motor
    from engine.builders.rocket import build_rocket

    with warnings.catch_warnings():
        # Said in the problems instead (``rocket_warnings``).
        warnings.simplefilter("ignore")
        motor = _built("motor", "this motor", lambda: build_motor(motor_spec))
        scope = CodeScope()
        rocket = _built(
            "rocket",
            "this rocket",
            lambda: build_rocket(rocket_spec, motor, scope),
        )

    with np.errstate(all="ignore"), warnings.catch_warnings():
        warnings.simplefilter("ignore")
        start = float(motor.burn_start_time)
        out = float(motor.burn_out_time)
        times = np.linspace(start, out, points)
        machs = np.linspace(*MACH_RANGE, points)
        figures = rocket_figures(rocket, motor)
        surfaces = rocket_surfaces(rocket_spec, rocket, scope)
        drawing = rocket_drawing(rocket_spec, motor_spec, rocket, motor)
        return RocketProfile(
            problems=rocket_warnings(
                rocket_spec, rocket, figures, surfaces, drawing
            ),
            figures=figures,
            curves=rocket_curves(rocket, times, _lifts(rocket, 0.0)),
            aerodynamics=rocket_aerodynamics(rocket, machs, start, out),
            surfaces=surfaces,
            drawing=drawing,
        )


def _built(stage, what: str, build: Callable):
    """``build()``, with what RocketPy raises that the builders do not
    place as one problem on ``stage``."""
    try:
        return build()
    except BuildError:
        raise
    except Exception as error:  # noqa: BLE001 - RocketPy's own failure
        raise BuildError(
            [
                problem(
                    stage, f"RocketPy could not build {what}: {_why(error)}."
                )
            ]
        ) from error


def percent_of_length_per_caliber(rocket) -> Optional[float]:
    """What one calibre of a margin of ``rocket`` is as a share of its
    length, in percent. A margin in calibres is a distance over the
    diameter, so the same distance over RocketPy's ``length`` is the margin
    times the diameter over that length: the factor RocketPy's own prints
    and plots use. None when RocketPy gives the rocket no length (no nose
    cone and none given), as RocketPy leaves the percentage out then."""
    length = _value(lambda: rocket.length)
    radius = _value(lambda: float(rocket.radius))
    if not length or length <= 0 or not radius:
        return None
    return 2 * radius / length * 100


def rocket_figures(rocket, motor) -> RocketFigures:
    start, out = float(motor.burn_start_time), float(motor.burn_out_time)
    lifts = _lifts(rocket, 0.0)
    radius = float(rocket.radius)
    length = _value(lambda: rocket.length)
    per_caliber = percent_of_length_per_caliber(rocket)

    def margin(at: float, which: str = "static_margin") -> Optional[float]:
        if not lifts:
            return None
        return _value(lambda: getattr(rocket, which).get_value(at))

    def percent(value: Optional[float]) -> Optional[float]:
        if value is None or per_caliber is None:
            return None
        return value * per_caliber

    at_ignition, at_burn_out = margin(start), margin(out)
    axisymmetric = bool(rocket.is_axisymmetric)
    total_at_ignition = _value(lambda: rocket.total_mass(start))
    return RocketFigures(
        burn_start_time=start,
        burn_out_time=out,
        mass_without_motor=float(rocket.mass),
        motor_dry_mass=float(motor.dry_mass),
        propellant_initial_mass=_value(lambda: motor.propellant_initial_mass),
        dry_mass=float(rocket.dry_mass),
        total_mass_at_ignition=total_at_ignition,
        total_mass_at_burn_out=_value(lambda: rocket.total_mass(out)),
        structural_mass_ratio=_value(lambda: rocket.structural_mass_ratio),
        center_of_mass_without_motor=float(
            rocket.center_of_mass_without_motor
        ),
        center_of_dry_mass=float(rocket.center_of_dry_mass_position),
        center_of_mass_at_ignition=_value(
            lambda: rocket.center_of_mass(start)
        ),
        center_of_mass_at_burn_out=_value(lambda: rocket.center_of_mass(out)),
        center_of_pressure=(
            _value(lambda: rocket.cp_position.get_value(0)) if lifts else None
        ),
        total_lift_coeff_der=_value(
            lambda: rocket.total_lift_coeff_der.get_value(0)
        )
        or 0.0,
        static_margin_at_ignition=at_ignition,
        static_margin_at_burn_out=at_burn_out,
        static_margin_at_ignition_percent_of_length=percent(at_ignition),
        static_margin_at_burn_out_percent_of_length=percent(at_burn_out),
        percent_of_length_per_caliber=per_caliber,
        axisymmetric=axisymmetric,
        static_margin_yaw_at_ignition=(
            None if axisymmetric else margin(start, "static_margin_yaw")
        ),
        static_margin_yaw_at_burn_out=(
            None if axisymmetric else margin(out, "static_margin_yaw")
        ),
        length=length,
        radius=radius,
        area=float(rocket.area),
        thrust_to_weight_at_ignition=_value(
            lambda: rocket.thrust_to_weight(start)
        ),
        average_thrust_to_weight=_value(
            lambda: motor.average_thrust
            / (STANDARD_GRAVITY * total_at_ignition)
        ),
        I_11_at_ignition=_value(lambda: rocket.I_11(start)),
        I_11_at_burn_out=_value(lambda: rocket.I_11(out)),
        I_33_at_ignition=_value(lambda: rocket.I_33(start)),
        I_33_at_burn_out=_value(lambda: rocket.I_33(out)),
        nozzle_position=float(rocket.nozzle_position),
    )


def rocket_curves(rocket, times: np.ndarray, lifts: bool) -> RocketCurves:
    return RocketCurves(
        time=[float(t) for t in times],
        total_mass=_samples(lambda: rocket.total_mass, times),
        center_of_mass=_samples(lambda: rocket.center_of_mass, times),
        static_margin=(
            _samples(lambda: rocket.static_margin, times) if lifts else None
        ),
        I_11=_samples(lambda: rocket.I_11, times),
        I_33=_samples(lambda: rocket.I_33, times),
        reduced_mass=_samples(lambda: rocket.reduced_mass, times),
        thrust_to_weight=_samples(lambda: rocket.thrust_to_weight, times),
    )


def rocket_aerodynamics(
    rocket, machs: np.ndarray, start: float, out: float
) -> RocketAerodynamics:
    lift = _samples(lambda: rocket.total_lift_coeff_der, machs)

    def where_lift(values: Optional[Samples]) -> Optional[Samples]:
        """``values``, None at a Mach number without lift."""
        if values is None or lift is None:
            return None
        return [
            value if slope is not None and abs(slope) > _NO_LIFT else None
            for value, slope in zip(values, lift)
        ]

    def margin(at: float) -> Optional[Samples]:
        return where_lift(
            _pointwise(
                lambda mach: rocket.stability_margin.get_value_opt(mach, at),
                machs,
            )
        )

    return RocketAerodynamics(
        mach=[float(mach) for mach in machs],
        center_of_pressure=where_lift(
            _samples(lambda: rocket.cp_position, machs)
        ),
        stability_margin_at_ignition=margin(start),
        stability_margin_at_burn_out=margin(out),
        power_off_drag=_drag(rocket, "power_off", machs),
        power_on_drag=_drag(rocket, "power_on", machs),
        total_lift_coeff_der=lift,
    )


def _drag(rocket, phase: str, machs: np.ndarray) -> Optional[Samples]:
    """The drag coefficient of ``rocket`` at zero angle of attack in
    ``phase`` ("power_off" or "power_on"), at ``machs``: RocketPy's drag
    curve of that phase plus the axial force coefficients of the surfaces
    active in it (see ``RocketAerodynamics``)."""
    from rocketpy import AirBrakes

    curve = _samples(lambda: getattr(rocket, f"{phase}_drag"), machs)
    if curve is None:
        return None
    total = list(curve)
    for surface, _ in rocket.aerodynamic_surfaces:
        axial = getattr(surface, "cA", None)
        if (
            axial is None
            or isinstance(surface, AirBrakes)
            or not getattr(surface, "active", True)
            or getattr(surface, "active_during", "always")
            not in ("always", phase)
        ):
            continue
        try:
            names = list(surface.independent_vars)
            defaults = dict(getattr(surface, "control_defaults", None) or {})
            at = [float(defaults.get(name, 0.0)) for name in names]
            mach = names.index("mach")
            scale = float(surface.reference_area) / float(rocket.area)
        except Exception:  # noqa: BLE001 - a surface that is not read so
            continue

        def added(value: float, at=at, mach=mach, axial=axial) -> float:
            at[mach] = value
            return float(axial(*at))

        more = _pointwise(added, machs)
        if more is None:
            continue
        total = [
            None if value is None or extra is None else value + scale * extra
            for value, extra in zip(total, more)
        ]
    return total


def rocket_surfaces(spec: RocketSpec, rocket, scope) -> list[SurfaceProfile]:
    """Each aerodynamic surface of ``rocket`` that makes lift at Mach 0,
    pitch or yaw (the ones RocketPy's own print of the rocket lists), with
    the part of ``spec`` it was built from."""
    from rocketpy.rocket._helpers import stability_surfaces

    parts = _parts_by_object(spec, scope)
    counted = {id(surface) for surface, _ in stability_surfaces(rocket)}
    found: list[SurfaceProfile] = []
    # A fin set of 1 or 2 fins is one entry, at its first fin: by part id,
    # that entry and the lift its center of pressure is weighted by so far.
    fin_sets: dict[str, tuple[int, float]] = {}
    for surface, position in rocket.aerodynamic_surfaces:
        factor = surface.reference_area / rocket.area
        pitch = _value(
            lambda: factor * surface.cN_alpha.slice("mach").get_value(0)
        )
        yaw = _value(
            lambda: -factor * surface.cY_beta.slice("mach").get_value(0)
        )
        if not (abs(pitch or 0) > _NO_LIFT or abs(yaw or 0) > _NO_LIFT):
            continue
        # pylint: disable-next=protected-access
        origin = rocket._surface_origin(surface, position)
        center = _value(
            lambda: origin.z
            # pylint: disable-next=protected-access
            + rocket._csys * surface.aerodynamic_center.get_value_opt(0)
        )
        if center is None:
            continue
        part = parts.get(id(surface))
        if part is not None and part.kind == "fins":
            # Its fins have the same shape at the same position: they differ
            # in their share of each plane, and in the cant angle's shift.
            weight = abs(pitch or 0) + abs(yaw or 0)
            if part.id in fin_sets:
                index, before = fin_sets[part.id]
                kept = found[index]
                found[index] = kept.model_copy(
                    update={
                        "center_of_pressure": (
                            kept.center_of_pressure * before + center * weight
                        )
                        / (before + weight),
                        "lift_coeff_der": kept.lift_coeff_der + (pitch or 0),
                        "counted_in_stability": kept.counted_in_stability
                        or id(surface) in counted,
                    }
                )
                fin_sets[part.id] = (index, before + weight)
                continue
            fin_sets[part.id] = (len(found), weight)
        found.append(
            SurfaceProfile(
                id=part.id if part is not None else None,
                name=part.name if part is not None else str(surface.name),
                kind=part.kind if part is not None else "aerodynamics",
                center_of_pressure=center,
                lift_coeff_der=pitch or 0.0,
                counted_in_stability=id(surface) in counted,
            )
        )
    return found


def rocket_drawing(
    spec: RocketSpec, motor_spec: MotorSpec, rocket, motor
) -> RocketDrawing:
    # pylint: disable=protected-access
    csys = rocket._csys
    direction = 1 if csys * motor._csys > 0 else -1
    position = float(rocket.motor_position)
    xs, radii = _parts_span(motor_drawing(motor_spec, motor))
    on_rocket = [position + direction * x for x in xs]
    # Nearest the nose: the largest position for "tail_to_nose", the
    # smallest for "nose_to_tail".
    fore = max(on_rocket, key=lambda x: csys * x)
    aft = min(on_rocket, key=lambda x: csys * x)
    start, out = float(motor.burn_start_time), float(motor.burn_out_time)
    centers = RocketCentersOfMass(
        without_motor=float(rocket.center_of_mass_without_motor),
        dry=float(rocket.center_of_dry_mass_position),
        at_ignition=_value(lambda: rocket.center_of_mass(start)),
        at_burn_out=_value(lambda: rocket.center_of_mass(out)),
    )
    pressure = (
        _value(lambda: rocket.cp_position.get_value(0))
        if _lifts(rocket, 0.0)
        else None
    )
    reach = [
        *on_rocket,
        float(rocket.nozzle_position),
        *_surfaces_reach(rocket),
        *(
            x
            for x in (
                centers.without_motor,
                centers.dry,
                centers.at_ignition,
                centers.at_burn_out,
                pressure,
            )
            if x is not None
        ),
    ]
    for part in spec.parts:
        if part.kind == "rail_buttons":
            reach += [part.upper_button_position, part.lower_button_position]
    return RocketDrawing(
        coordinate_system_orientation=spec.coordinate_system_orientation,
        motor_direction=direction,
        nozzle_exit=float(rocket.nozzle_position),
        motor_fore_end=fore,
        motor_aft_end=aft,
        motor_radius=max(radii),
        center_of_mass=centers,
        center_of_pressure=pressure,
        extent=AxialExtent(x_min=min(reach), x_max=max(reach)),
    )


def rocket_warnings(
    spec: RocketSpec,
    rocket,
    figures: RocketFigures,
    surfaces: list[SurfaceProfile],
    drawing: RocketDrawing,
) -> list[Problem]:
    """What does not keep ``spec`` from being built but a person should
    see, on the rocket stage (on a part, on a field, where it is about
    one). What cannot be built at all is refused before and is not repeated
    here."""
    found: list[Problem] = []

    def warn(message: str, part=None, field=None) -> None:
        found.append(
            problem(
                "rocket", message, part=part, field=field, severity="warning"
            )
        )

    kinds = {part.kind for part in spec.parts}
    by_parts = spec.aerodynamics.kind == "parts"
    if figures.center_of_pressure is None:
        warn(
            "Nothing on the rocket makes lift, so it has no center of "
            "pressure and no static margin: add a nose cone and a fin set."
        )
    else:
        if by_parts and "nose" not in kinds:
            warn(
                "The rocket has no nose cone, so its lift comes from the "
                "other parts alone and RocketPy cannot measure its length. "
                "Add a nose cone, unless another part stands for it."
            )
        steadying = {"fins", "control_fins", "tail", "generic_surface"}
        if by_parts and not kinds & steadying:
            warn(
                "The rocket has no fins and no tail, so nothing behind its "
                "center of mass holds it straight: add a fin set."
            )
        unstable = [
            (when, value)
            for when, value in (
                ("ignition", figures.static_margin_at_ignition),
                ("burnout", figures.static_margin_at_burn_out),
            )
            if value is not None and value < 0
        ]
        if unstable:
            if len(unstable) == 2:
                (_, first), (_, second) = unstable
                said = (
                    "at ignition and at burnout: its static margin is "
                    f"{first:.2f} calibres at ignition and {second:.2f} at "
                    "burnout"
                )
            else:
                ((when, value),) = unstable
                said = (
                    f"at {when}: its static margin is {value:.2f} calibres "
                    f"then"
                )
            warn(
                f"The rocket is unstable {said}, so its center of pressure "
                "is ahead of its center of mass. Move the center of mass "
                "forward (mass in the nose) or the center of pressure back "
                "(larger fins, or fins further back)."
            )
        if not figures.axisymmetric:
            warn(
                "The rocket is not the same in every plane through its "
                "axis, so its center of pressure and its margins here are "
                "those of the pitch plane; the figures give the yaw "
                "plane's static margins beside them."
            )
    by_id = {part.id: part for part in spec.parts}
    for surface in surfaces:
        part = by_id.get(surface.id)
        if surface.counted_in_stability or part is None:
            continue
        if getattr(part, "active_during", "always") == "power_on":
            warn(
                f"{part.name} acts only while the motor burns, so RocketPy "
                "leaves it out of the center of pressure and the margins, "
                "which are those of the rocket after burnout.",
                part=part.id,
                field="active_during",
            )
        else:
            warn(
                f"{part.name} starts the flight switched off, so RocketPy "
                "leaves it out of the center of pressure and the margins.",
                part=part.id,
                field="active",
            )
    found += _ahead_of_the_nose(spec, rocket, drawing)
    return found


def _ahead_of_the_nose(
    spec: RocketSpec, rocket, drawing: RocketDrawing
) -> list[Problem]:
    """A warning for each position ahead of the nose cone's tip, where no
    part of a rocket can be: on the part and the field that gives it."""
    noses = [part for part in spec.parts if part.kind == "nose"]
    if not noses:
        return []
    tip = noses[0].position
    # pylint: disable-next=protected-access
    csys = rocket._csys
    grows = (
        "towards the nose"
        if spec.coordinate_system_orientation == "tail_to_nose"
        else "towards the tail"
    )

    def ahead(x: float) -> bool:
        return csys * (x - tip) > 1e-9

    def said(what: str, x: float, check: str) -> str:
        return (
            f"{what} is at {x:g} m, ahead of the nose cone's tip at {tip:g} "
            f"m, and nothing of a rocket is ahead of its nose: check "
            f"{check}. Positions here grow {grows} "
            f"({spec.coordinate_system_orientation})."
        )

    found: list[Problem] = []
    for part in spec.parts:
        for field, x in _axial_positions(part):
            if ahead(x):
                found.append(
                    problem(
                        "rocket",
                        said(part.name, x, f"its {field.replace('_', ' ')}"),
                        part=part.id,
                        field=field,
                        severity="warning",
                    )
                )
    if ahead(spec.center_of_mass_without_motor):
        found.append(
            problem(
                "rocket",
                said(
                    "The center of mass without the motor",
                    spec.center_of_mass_without_motor,
                    "it",
                ),
                field="center_of_mass_without_motor",
                severity="warning",
            )
        )
    if ahead(drawing.motor_fore_end):
        found.append(
            problem(
                "rocket",
                said(
                    "The motor's fore end",
                    drawing.motor_fore_end,
                    "the motor position",
                ),
                field="motor_position",
                severity="warning",
            )
        )
    return found


# ---- helpers ----


def _axial_positions(part) -> list[tuple[str, float]]:
    """The positions along the axis a part's spec gives, by field: a
    position given as a point (x, y, z) counts by its z."""
    match part.kind:
        case "fins" | "tail":
            return [("position", part.position)]
        case "rail_buttons":
            return [
                ("upper_button_position", part.upper_button_position),
                ("lower_button_position", part.lower_button_position),
            ]
        case "generic_surface" | "air_brakes" | "force_effector" | "sensor":
            position = part.position
            if position is None:
                return []
            if isinstance(position, (tuple, list)):
                return [("position", float(position[2]))]
            return [("position", float(position))]
    return []


def _parts_by_object(spec: RocketSpec, scope) -> dict:
    """The part of ``spec`` each RocketPy object built for it came from, by
    the object's ``id``. Control fins stand in for the fin set they turn,
    whose name leads to them too: they are kept as the control fins. A fin
    set of 1 or 2 fins is built as a tuple of single fins: each fin is
    kept."""
    turned = {part.fins for part in spec.parts if part.kind == "control_fins"}
    found = {}
    for part in spec.parts:
        name = code_name(part.name)
        if part.id in turned or name not in scope.parts:
            continue
        built = getattr(scope.parts, name)
        for each in built if isinstance(built, tuple) else (built,):
            found[id(each)] = part
    return found


def _surfaces_reach(rocket) -> list[float]:
    """The positions along the axis the aerodynamic surfaces reach, as
    RocketPy measures the rocket's length: a nose cone, a tail and a fin
    set from their position over their length (a fin set's root chord)
    towards the tail; the other surfaces at their position."""
    from rocketpy import Fin, Fins, NoseCone, Tail

    # pylint: disable-next=protected-access
    csys = rocket._csys
    reach: list[float] = []
    for surface, position in rocket.aerodynamic_surfaces:
        z = float(position.z)
        reach.append(z)
        if isinstance(surface, (NoseCone, Tail)):
            reach.append(z - csys * float(surface.length))
        elif isinstance(surface, (Fins, Fin)):
            reach.append(z - csys * float(surface.root_chord))
    return reach


def _lifts(rocket, mach: float) -> bool:
    """Whether anything on ``rocket`` makes lift at ``mach``: without it
    RocketPy keeps 0 m as the center of pressure, which is no position."""
    slope = _value(lambda: rocket.total_lift_coeff_der.get_value(mach))
    return slope is not None and abs(slope) > _NO_LIFT


def _pointwise(function: Callable, xs: np.ndarray) -> Optional[Samples]:
    """``function`` at each of ``xs``, None where it has no finite value;
    None for a function that fails at the first."""
    values: Samples = []
    for x in xs:
        try:
            value = float(function(float(x)))
        except Exception:  # noqa: BLE001 - a curve RocketPy cannot give
            if not values:
                return None
            value = math.nan
        values.append(value if math.isfinite(value) else None)
    return values
