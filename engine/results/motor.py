"""What the Motor page asks of the engine, and what it gets back: the motor's
figures, its curves against time, its grains and tanks, a to-scale cut of
it, thrust points read from a file or downloaded from ThrustCurve.org.

The profile is read from the RocketPy motor a flight would fly (built by
``engine.builders.motor``), so the page shows what RocketPy computes. Names
follow RocketPy's attributes; units are SI (m, kg, s, N, N s, m/s).
"""

from __future__ import annotations

import math
import warnings
from typing import Annotated, Callable, Literal, Optional, Union

import numpy as np
from pydantic import (
    BaseModel,
    Field,
    ValidationError,
    model_validator,
)
from pydantic_core import InitErrorDetails, PydanticCustomError

from engine.builders.expressions import sample, thrust_function
from engine.builders.motor import burn_interval, expression_check_times
from engine.builders.tanks import tank_warnings
from engine.specs.common import (
    BuildError,
    Problem,
    SpecModel,
    Table,
    problem,
)
from engine.specs.motor import (
    MotorSpec,
    ThrustFromExpression,
    ThrustFromFile,
    ThrustFromThrustCurve,
)
from engine.views.interface import ApiBaseView

# ---- requests ----


class MotorProfileRequest(SpecModel):
    """A motor to show, its curves sampled at ``points`` times evenly
    spaced from burn start to burn out, and at the times of the thrust
    curve's own points."""

    motor: MotorSpec
    points: int = Field(200, ge=2, le=2000)


class ThrustFileRequest(SpecModel):
    """A motor file the app read itself: its name (whose extension, .eng,
    .rse or .csv, says how to read it) and its text."""

    name: str = Field(min_length=1)
    text: str


class TableFileRequest(SpecModel):
    """A table file the app read itself (.csv, or any text of rows of
    numbers separated by commas): its name, its text, and how many numbers
    each row holds: 2 for a value against time or a profile, 3 for a
    density against temperature and pressure, up to 12 for a coefficient
    against several variables. Left out, every row holds as many as the
    first, 2 at least."""

    name: str = Field(min_length=1)
    text: str
    columns: Optional[int] = Field(None, ge=2, le=12)


FiniteFloat = Annotated[float, Field(allow_inf_nan=False)]

# How many points an expression is read at: (fewest, most), for the times
# and for the temperatures and the pressures.
EXPRESSION_POINTS = {
    "points": (2, 500),
    "temperatures": (1, 60),
    "pressures": (1, 6),
}


class ExpressionPointsRequest(SpecModel):
    """An expression a person typed, to be read at points for a small plot
    of it. ``of`` says what it is an expression of:

    - ``"time"``, of ``t`` in s: read at ``points`` (2 to 500) times evenly
      spaced from ``start`` to ``end`` (both included), ``end`` after
      ``start``;
    - ``"mach"``, of the Mach number ``M`` (a rocket's drag coefficient):
      read as one of the time is, ``start`` and ``end`` being Mach numbers;
    - ``"state"``, of ``T`` in K and ``p`` in Pa: read at every one of
      ``temperatures`` (1 to 60 of them) at every one of ``pressures`` (1
      to 6).

    The fields of the other kind are refused, each on its field."""

    text: str
    of: Literal["time", "state", "mach"]
    # "time" (s) and "mach" only.
    start: Optional[FiniteFloat] = None
    end: Optional[FiniteFloat] = None
    points: int = 100
    # "state" only, K and Pa.
    temperatures: Optional[list[FiniteFloat]] = None
    pressures: Optional[list[FiniteFloat]] = None

    @model_validator(mode="before")
    @classmethod
    def _its_kind(cls, data):
        if isinstance(data, dict) and data.get("of") not in (
            "time",
            "state",
            "mach",
        ):
            message = (
                'Say what the expression is of: "time" for an expression of '
                't, "mach" for one of M, or "state" for one of T and p.'
            )
            kind = "value_error" if "of" in data else "missing"
            raise ValidationError.from_exception_data(
                cls.__name__, [_refusal("of", data.get("of"), message, kind)]
            )
        return data

    @model_validator(mode="after")
    def _fields_of_its_kind(self):
        errors: list[InitErrorDetails] = []

        def refuse(field: str, message: str, kind: str = "value_error"):
            errors.append(_refusal(field, getattr(self, field), message, kind))

        def count(field: str, given: int) -> None:
            fewest, most = EXPRESSION_POINTS[field]
            if not fewest <= given <= most:
                refuse(
                    field,
                    f"Give from {fewest} to {most} {field} to read the "
                    f"expression at: {given} {'is' if given == 1 else 'are'} "
                    f"too {'few' if given < fewest else 'many'}.",
                )

        if self.of in ("time", "mach"):
            what, where, unit = (
                ("the time", "the times to read it at, in s", " s")
                if self.of == "time"
                else ("the Mach number", "the Mach numbers to read it at", "")
            )
            for field in ("start", "end"):
                if getattr(self, field) is None:
                    refuse(
                        field,
                        f"An expression of {what} needs the {field} of "
                        f"{where}.",
                        "missing",
                    )
            if (
                self.start is not None
                and self.end is not None
                and not self.end > self.start
            ):
                refuse(
                    "end",
                    f"The end ({self.end:g}{unit}) must come after the "
                    f"start ({self.start:g}{unit}).",
                )
            count("points", self.points)
            for field in ("temperatures", "pressures"):
                if getattr(self, field) is not None:
                    refuse(
                        field,
                        f"An expression of {what} is not read at "
                        f"{field}: remove them, or read it as an expression "
                        "of the temperature and the pressure.",
                    )
            return _raised(self, errors)
        for field, unit in (("temperatures", "K"), ("pressures", "Pa")):
            values = getattr(self, field)
            if values is None:
                refuse(
                    field,
                    "An expression of the temperature and the pressure "
                    f"needs the {field} to read it at, in {unit}.",
                    "missing",
                )
            else:
                count(field, len(values))
        # ``points`` has a default: refused only when it is given.
        for field in ("start", "end", "points"):
            if field in self.model_fields_set and (
                getattr(self, field) is not None
            ):
                refuse(
                    field,
                    "An expression of the temperature and the pressure is "
                    f"not read over time, so it takes no {field}: remove "
                    "it, or read it as an expression of the time.",
                )
        return _raised(self, errors)


def _refusal(
    field: str, value, message: str, kind: str = "value_error"
) -> InitErrorDetails:
    """A validation error on ``field`` in ``message``'s own words."""
    return InitErrorDetails(
        type=PydanticCustomError(kind, "{error}", {"error": message}),
        loc=(field,),
        input=value,
    )


def _raised(model: BaseModel, errors: list[InitErrorDetails]):
    if errors:
        raise ValidationError.from_exception_data(type(model).__name__, errors)
    return model


class ThrustCurveCatalogueRequest(SpecModel):
    """ThrustCurve.org's motors: the copy kept on this computer while it is
    younger than a week, unless ``refresh`` asks the service again."""

    refresh: bool = False


class ThrustCurveDownloadRequest(SpecModel):
    """A motor's id on ThrustCurve.org (its ``motorId``)."""

    id: str = Field(min_length=1, max_length=64)


# ---- the profile ----

# A curve sampled on the profile's time grid: one value per time, None for a
# time RocketPy gives no finite value at.
Samples = list[Optional[float]]


class MotorFigures(BaseModel):
    """The motor's figures, SI. A figure is None when RocketPy gives no
    finite value for it (a motor with no propellant, say)."""

    # The integral of the thrust over the burn, N s (RocketPy's
    # ``total_impulse``).
    total_impulse: float
    # Its class letter by the usual doubling from 2.5 N s: "A" up to 2.5,
    # "B" up to 5, ... "M" up to 10240; "1/2A", "1/4A", "1/8A" below 1.25,
    # 0.625 and 0.3125. None for no impulse, or past "Z".
    impulse_class: Optional[str]
    # Total impulse over the burn duration, N.
    average_thrust: float
    max_thrust: float
    max_thrust_time: float
    burn_start_time: float
    burn_out_time: float
    burn_duration: float
    # Propellant at ignition, kg.
    propellant_initial_mass: Optional[float]
    dry_mass: float
    # Dry mass plus propellant at ignition, kg.
    initial_total_mass: Optional[float]
    # Dry mass over the total mass at ignition.
    structural_mass_ratio: Optional[float]
    # The average over the burn of RocketPy's ``exhaust_velocity``, m/s, as
    # RocketPy prints it ("Average Propellant Exhaust Velocity").
    average_exhaust_velocity: Optional[float]
    # The largest radius of the parts RocketPy knows (nozzle exit, grains,
    # chamber, tanks), m.
    max_radius: float
    # From one end of those parts to the other along the axis, m.
    length: float


class MotorCurves(BaseModel):
    """Curves against ``time``: ``points`` times evenly spaced from burn
    start to burn out, and the times of the thrust curve's own points
    between them, every list as long as ``time``. A whole curve is
    None when RocketPy cannot compute it for this motor. RocketPy's signs
    are kept: a mass flow rate out of the motor is negative."""

    time: list[float]
    # N.
    thrust: Samples
    # kg.
    propellant_mass: Optional[Samples]
    total_mass: Optional[Samples]
    # kg/s: RocketPy's ``total_mass_flow_rate``, the thrust over the average
    # exhaust velocity, which the flight uses.
    total_mass_flow_rate: Optional[Samples]
    # kg/s: RocketPy's ``mass_flow_rate``, the kind's own (the grains', the
    # tanks', or both). For a liquid or a hybrid motor it can differ from
    # ``total_mass_flow_rate``.
    mass_flow_rate: Optional[Samples]
    # Positions in the motor's coordinates, m.
    center_of_mass: Optional[Samples]
    center_of_propellant_mass: Optional[Samples]
    # m/s.
    exhaust_velocity: Optional[Samples]
    # The motor's inertia (dry and propellant) about its center of mass at
    # each time, kg m^2: I_11 across the axis (I_22 is the same), I_33
    # about it.
    I_11: Optional[Samples]
    I_33: Optional[Samples]


class MotorGrains(BaseModel):
    """The grains of a solid or a hybrid motor (one grain's values, all the
    grains being alike), against the profile's ``time``."""

    # m.
    grain_inner_radius: Optional[Samples]
    grain_height: Optional[Samples]
    # Of all the grains together, m^2.
    burn_area: Optional[Samples]
    # m/s.
    burn_rate: Optional[Samples]
    # Burn area over the nozzle throat's area.
    Kn: Optional[Samples]
    # When the grains are burnt out, s (RocketPy's ``grain_burn_out``).
    grain_burn_out: Optional[float]


class TankCurves(BaseModel):
    """One tank of a liquid or a hybrid motor against the profile's
    ``time``. Heights are in the tank's own frame, whose zero is the
    tank's ``position`` in the motor: the middle of a cylinder or a sphere,
    the zero of a profile's or a geometry's heights.

    Every curve is read from RocketPy's tank, after its own sampling over
    the tank's flux time. Outside the flux time (a burn that starts before
    it or ends after it) each is what RocketPy gives there, which is not
    the same for every curve and kind. The state, the center of mass, the
    given flows, the masses and the volumes hold their values at the
    nearer end, but a level tank's liquid mass, fluid mass and liquid
    volume are zero. The liquid height holds for a level tank and runs on
    as it ran at the end for the other kinds. The net mass flow rate is
    zero for a tank by mass flow rates or by level, and holds its value at
    the end for one by mass or by ullage."""

    name: str
    # The whole tank, m^3 (RocketPy's ``geometry.total_volume``).
    volume: Optional[float]
    # Its ends in its own frame, m.
    bottom: float
    top: float
    # kg.
    fluid_mass: Optional[Samples]
    liquid_mass: Optional[Samples]
    gas_mass: Optional[Samples]
    # The height of the liquid's surface in the tank's frame, m (RocketPy's
    # ``liquid_height``).
    liquid_height: Optional[Samples]
    # m^3.
    liquid_volume: Optional[Samples]
    gas_volume: Optional[Samples]
    # kg/m^3, at the tank's temperature and pressure at each time (constant
    # for a density given as a number).
    liquid_density: Optional[Samples]
    gas_density: Optional[Samples]
    # kg/s: RocketPy's ``net_mass_flow_rate``, the liquid and the gas that
    # flow in less those that flow out, so negative while the tank empties
    # (the sign RocketPy keeps).
    net_mass_flow_rate: Optional[Samples]
    # kg/s, each a positive number: the four flows a tank by mass flow
    # rates is given, as RocketPy holds them after sampling them over the
    # flux time. None for a tank of the other three kinds.
    liquid_mass_flow_rate_in: Optional[Samples]
    liquid_mass_flow_rate_out: Optional[Samples]
    gas_mass_flow_rate_in: Optional[Samples]
    gas_mass_flow_rate_out: Optional[Samples]
    # The tank's state, K and Pa, as RocketPy holds it: 273.15 K and 101325
    # Pa when the tank gives none.
    temperature: Optional[Samples]
    pressure: Optional[Samples]
    # The center of mass of the tank's fluids, liquid and gas together, m,
    # in the tank's own frame (zero at its ``position`` in the motor), as
    # RocketPy's ``Tank.center_of_mass`` gives it.
    center_of_mass: Optional[Samples]


class NozzleDrawing(BaseModel):
    # Position of the nozzle exit, m.
    position: float
    exit_radius: float
    # None for a liquid or a generic motor, which RocketPy gives no throat.
    throat_radius: Optional[float]


class GrainDrawing(BaseModel):
    """One grain at ignition."""

    # Of its center, m.
    position: float
    outer_radius: float
    inner_radius: float
    height: float


class ChamberDrawing(BaseModel):
    """The propellant chamber of a generic motor."""

    # Of its center, m.
    position: float
    radius: float
    height: float


class TankDrawing(BaseModel):
    name: str
    # Of the zero of its own frame, m.
    position: float
    # Its wall as (x, radius) points from its bottom to its top, x in the
    # motor's coordinates; mirror it about the axis to close it. The points
    # are the heights RocketPy samples the radius at (100 a stretch), where
    # its radius is the shape's own, without the points on a straight line
    # between two others.
    outline: Table
    # Where the liquid's surface is, as x in the motor's coordinates.
    liquid_level_at_ignition: Optional[float]
    liquid_level_at_burn_out: Optional[float]


class CentersOfMass(BaseModel):
    """Positions in the motor's coordinates, m."""

    dry: float
    at_ignition: Optional[float]
    at_burn_out: Optional[float]


class DrawingExtent(BaseModel):
    """What the drawing covers, centers of mass included, m."""

    x_min: float
    x_max: float
    max_radius: float


class MotorDrawing(BaseModel):
    """A to-scale cut of the motor at ignition, in its own coordinates: x
    is the position along its axis as the spec gives positions (growing
    from the nozzle to the chamber, or the other way, as
    ``coordinate_system_orientation`` says), with radii from the axis."""

    coordinate_system_orientation: Literal[
        "nozzle_to_combustion_chamber", "combustion_chamber_to_nozzle"
    ]
    nozzle: NozzleDrawing
    # Solid and hybrid motors, in order along the axis; else empty.
    grains: list[GrainDrawing]
    # Generic motors; else None.
    chamber: Optional[ChamberDrawing]
    # Liquid and hybrid motors; else empty.
    tanks: list[TankDrawing]
    center_of_mass: CentersOfMass
    extent: DrawingExtent


class MotorProfile(ApiBaseView):
    """Everything the Motor page shows of a motor. ``problems`` are
    warnings: things that do not keep the motor from being built but that a
    person should see."""

    message: str = "Motor profile"
    problems: list[Problem] = Field(default_factory=list)
    motor_kind: Literal["SOLID", "HYBRID", "LIQUID", "GENERIC"]
    figures: MotorFigures
    curves: MotorCurves
    # Solid and hybrid motors; else None.
    grains: Optional[MotorGrains] = None
    # Liquid and hybrid motors, in the spec's order; else empty.
    tanks: list[TankCurves] = Field(default_factory=list)
    drawing: MotorDrawing


# ---- thrust points from a file or ThrustCurve.org ----


class MotorFileHeader(BaseModel):
    """What a motor file says of its motor, SI; each None when the file
    does not say it."""

    designation: Optional[str] = None
    manufacturer: Optional[str] = None
    # m.
    diameter: Optional[float] = None
    length: Optional[float] = None
    # The ejection delays, as the file gives them ("6-10-14", "P" for
    # plugged).
    delays: Optional[str] = None
    # kg.
    propellant_mass: Optional[float] = None
    total_mass: Optional[float] = None
    # Of the nozzle, m (.rse files only).
    throat_diameter: Optional[float] = None
    exit_diameter: Optional[float] = None


FoundThrustFrom = Annotated[
    Union[ThrustFromFile, ThrustFromThrustCurve],
    Field(discriminator="kind"),
]


class ThrustPoints(ApiBaseView):
    """Thrust points read from a file or downloaded from ThrustCurve.org,
    ready for the spec's ``thrust_source``, with ``thrust_from`` ready for
    the spec's ``thrust_from``. With an error among the problems the points
    are empty."""

    message: str = "Thrust points read"
    problems: list[Problem] = Field(default_factory=list)
    # (time in s, thrust in N) rows.
    thrust_source: Table = Field(default_factory=list)
    header: Optional[MotorFileHeader] = None
    thrust_from: Optional[FoundThrustFrom] = None


class TablePoints(ApiBaseView):
    """The rows of a table file, each of ``columns`` numbers, ready for a
    table of the spec, and the names of its columns when its first line is
    a header of names (trimmed), else None. With an error among the
    problems the rows are empty."""

    message: str = "Table read"
    problems: list[Problem] = Field(default_factory=list)
    rows: list[list[float]] = Field(default_factory=list)
    header: Optional[list[str]] = None


class ExpressionPoints(ApiBaseView):
    """An expression read at points, as the rows of the table a tank would
    take instead: (t, value) rows for an expression of the time, in the
    order of the times; (T, p, value) rows for one of the state, every
    temperature at the first pressure, then at the next. A point with no
    finite value is left out, and a warning on ``text`` says where the
    first is and why. An expression that cannot be read, or has no value
    at any point, is an error on ``text`` and there are no rows."""

    message: str = "Expression read"
    problems: list[Problem] = Field(default_factory=list)
    rows: list[list[float]] = Field(default_factory=list)


class ThrustCurveMotor(BaseModel):
    """A motor ThrustCurve.org knows, SI; each value None when it gives
    none."""

    # ThrustCurve.org's ``motorId``, to download its thrust points.
    id: str
    designation: Optional[str] = None
    common_name: Optional[str] = None
    manufacturer: Optional[str] = None
    manufacturer_abbreviation: Optional[str] = None
    impulse_class: Optional[str] = None
    # "SU" (single use), "reload" or "hybrid".
    motor_type: Optional[str] = None
    # m.
    diameter: Optional[float] = None
    length: Optional[float] = None
    # N s, N, N, s.
    total_impulse: Optional[float] = None
    average_thrust: Optional[float] = None
    max_thrust: Optional[float] = None
    burn_time: Optional[float] = None
    # kg.
    propellant_mass: Optional[float] = None
    total_mass: Optional[float] = None
    delays: Optional[str] = None
    # How many thrust files it has; 0 when there is none to download.
    data_files: int = 0
    # False when out of production, True when made regularly or at times.
    in_production: Optional[bool] = None
    # "white", "blue thunder", "black powder".
    propellant: Optional[str] = None
    # The case of a reload ("Pro75-3G").
    case: Optional[str] = None


class ThrustCurveCatalogue(ApiBaseView):
    """Every motor ThrustCurve.org knows, as fetched at ``fetched_at`` (ISO
    8601, UTC). The service not reached is a warning on ``catalogue`` when
    an older copy is shown, an error with no motors when there is none."""

    message: str = "ThrustCurve.org catalogue"
    problems: list[Problem] = Field(default_factory=list)
    motors: list[ThrustCurveMotor] = Field(default_factory=list)
    fetched_at: Optional[str] = None


# ---- the profile, worked out ----


def curve_times(motor, points: int) -> np.ndarray:
    """The times a motor's curves are read at: ``points`` evenly spaced
    from burn start to burn out, and with them the times of the thrust
    curve's own points in between. A curve drawn through these samples then
    passes through every point of the thrust curve, where evenly spaced
    samples alone would cut its corners. An evenly spaced time a rounding
    away from one of the curve's own (0.30000000000000004 beside 0.3) is
    that time, and only the curve's own is kept."""
    start = float(motor.burn_start_time)
    out = float(motor.burn_out_time)
    times = np.linspace(start, out, points)
    try:
        own = np.asarray(motor.thrust.x_array, dtype=float).ravel()
    except Exception:  # noqa: BLE001 - a thrust that is not points
        return times
    # Far below any step between the times, far above a rounding.
    close = 1e-9 * (out - start)
    own = np.unique(
        own[np.isfinite(own) & (own > start + close) & (own < out - close)]
    )
    if own.size == 0:
        return times
    inner = times[1:-1]
    at = np.searchsorted(own, inner)
    nearest = np.minimum(
        np.abs(inner - own[np.maximum(at - 1, 0)]),
        np.abs(inner - own[np.minimum(at, own.size - 1)]),
    )
    return np.unique(
        np.concatenate([times[:1], inner[nearest > close], own, times[-1:]])
    )


def motor_profile(spec: MotorSpec, points: int = 200) -> MotorProfile:
    """The profile the page shows for ``spec``.

    Raises :class:`BuildError` for a motor that cannot be built, with
    RocketPy's reason when it fails in a way the builder does not place.
    """
    from engine.builders.motor import build_motor

    try:
        with warnings.catch_warnings():
            # Said in the problems instead (``motor_warnings``).
            warnings.simplefilter("ignore")
            motor = build_motor(spec)
    except BuildError:
        raise
    except Exception as error:  # noqa: BLE001 - RocketPy's own failure
        raise BuildError(
            [
                problem(
                    "motor",
                    f"RocketPy could not build this motor: {_why(error)}.",
                )
            ]
        ) from error

    with np.errstate(all="ignore"), warnings.catch_warnings():
        warnings.simplefilter("ignore")
        times = curve_times(motor, points)
        drawing = motor_drawing(spec, motor)
        return MotorProfile(
            problems=motor_warnings(spec, motor),
            motor_kind=spec.motor_kind,
            figures=motor_figures(motor, drawing),
            curves=motor_curves(motor, times),
            grains=(
                grain_curves(_grains_of(motor), times)
                if spec.motor_kind in ("SOLID", "HYBRID")
                else None
            ),
            tanks=[
                tank_curves(_tank_name(spec, i), positioned["tank"], times)
                for i, positioned in enumerate(_tanks_of(motor))
            ],
            drawing=drawing,
        )


def impulse_class(total_impulse: float) -> Optional[str]:
    """The class letter of a total impulse in N s: "A" up to 2.5 N s, each
    next letter up to twice the last ("M" up to 10240 N s); "1/2A", "1/4A"
    and "1/8A" below."""
    if not total_impulse > 0 or not math.isfinite(total_impulse):
        return None
    if total_impulse <= 0.3125:
        return "1/8A"
    if total_impulse <= 0.625:
        return "1/4A"
    if total_impulse <= 1.25:
        return "1/2A"
    upper = 2.5
    for letter in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
        if total_impulse <= upper:
            return letter
        upper *= 2
    return None


def motor_figures(motor, drawing: MotorDrawing) -> MotorFigures:
    total_impulse = float(motor.total_impulse)
    start, out = float(motor.burn_start_time), float(motor.burn_out_time)
    return MotorFigures(
        total_impulse=total_impulse,
        impulse_class=impulse_class(total_impulse),
        average_thrust=float(motor.average_thrust),
        max_thrust=float(motor.max_thrust),
        max_thrust_time=float(motor.max_thrust_time),
        burn_start_time=start,
        burn_out_time=out,
        burn_duration=float(motor.burn_duration),
        propellant_initial_mass=_value(lambda: motor.propellant_initial_mass),
        dry_mass=float(motor.dry_mass),
        initial_total_mass=_value(lambda: motor.total_mass(start)),
        structural_mass_ratio=_value(lambda: motor.structural_mass_ratio),
        average_exhaust_velocity=_value(
            lambda: motor.exhaust_velocity.average(start, out)
        ),
        max_radius=_parts_radius(drawing),
        length=_parts_length(drawing),
    )


def motor_curves(motor, times: np.ndarray) -> MotorCurves:
    thrust = _samples(lambda: motor.thrust, times)
    return MotorCurves(
        time=[float(t) for t in times],
        thrust=thrust if thrust is not None else [None] * len(times),
        propellant_mass=_samples(lambda: motor.propellant_mass, times),
        total_mass=_samples(lambda: motor.total_mass, times),
        total_mass_flow_rate=_samples(
            lambda: motor.total_mass_flow_rate, times
        ),
        mass_flow_rate=_samples(lambda: motor.mass_flow_rate, times),
        center_of_mass=_samples(lambda: motor.center_of_mass, times),
        center_of_propellant_mass=_samples(
            lambda: motor.center_of_propellant_mass, times
        ),
        exhaust_velocity=_samples(lambda: motor.exhaust_velocity, times),
        I_11=_samples(lambda: motor.I_11, times),
        I_33=_samples(lambda: motor.I_33, times),
    )


def grain_curves(grains, times: np.ndarray) -> MotorGrains:
    """``grains`` is the RocketPy ``SolidMotor`` that holds them (a hybrid
    motor's ``solid``)."""
    return MotorGrains(
        grain_inner_radius=_samples(lambda: grains.grain_inner_radius, times),
        grain_height=_samples(lambda: grains.grain_height, times),
        burn_area=_samples(lambda: grains.burn_area, times),
        burn_rate=_samples(lambda: grains.burn_rate, times),
        # RocketPy's ``Kn`` is against the grain's inner radius; against
        # time it is the burn area over the throat's area.
        Kn=_samples(lambda: grains.burn_area / grains.throat_area, times),
        grain_burn_out=_value(lambda: grains.grain_burn_out),
    )


def tank_curves(name: str, tank, times: np.ndarray) -> TankCurves:
    """``tank`` is a RocketPy tank."""
    geometry = tank.geometry

    def density(fluid):
        # What RocketPy's ``Tank`` keeps as its fluids' densities in time.
        return fluid.get_time_variable_density(tank.temperature, tank.pressure)

    def flow(name: str) -> Optional[Samples]:
        # Only RocketPy's ``MassFlowRateBasedTank`` is given flows.
        if not hasattr(tank, name):
            return None
        return _samples(lambda: getattr(tank, name), times)

    return TankCurves(
        name=name,
        volume=_value(lambda: geometry.total_volume),
        bottom=float(geometry.bottom),
        top=float(geometry.top),
        fluid_mass=_samples(lambda: tank.fluid_mass, times),
        liquid_mass=_samples(lambda: tank.liquid_mass, times),
        gas_mass=_samples(lambda: tank.gas_mass, times),
        liquid_height=_samples(lambda: tank.liquid_height, times),
        liquid_volume=_samples(lambda: tank.liquid_volume, times),
        gas_volume=_samples(lambda: tank.gas_volume, times),
        liquid_density=_samples(lambda: density(tank.liquid), times),
        gas_density=_samples(lambda: density(tank.gas), times),
        net_mass_flow_rate=_samples(lambda: tank.net_mass_flow_rate, times),
        liquid_mass_flow_rate_in=flow("liquid_mass_flow_rate_in"),
        liquid_mass_flow_rate_out=flow("liquid_mass_flow_rate_out"),
        gas_mass_flow_rate_in=flow("gas_mass_flow_rate_in"),
        gas_mass_flow_rate_out=flow("gas_mass_flow_rate_out"),
        temperature=_samples(lambda: tank.temperature, times),
        pressure=_samples(lambda: tank.pressure, times),
        center_of_mass=_samples(lambda: tank.center_of_mass, times),
    )


def motor_drawing(spec: MotorSpec, motor) -> MotorDrawing:
    """The cut of ``motor`` (built from ``spec``) at ignition."""
    start, out = float(motor.burn_start_time), float(motor.burn_out_time)
    grains: list[GrainDrawing] = []
    if spec.motor_kind in ("SOLID", "HYBRID"):
        count = int(motor.grain_number)
        pitch = float(motor.grain_initial_height + motor.grain_separation)
        center = float(motor.grains_center_of_mass_position)
        for k in range(count):
            grains.append(
                GrainDrawing(
                    position=center + (k - (count - 1) / 2) * pitch,
                    outer_radius=float(motor.grain_outer_radius),
                    inner_radius=float(motor.grain_initial_inner_radius),
                    height=float(motor.grain_initial_height),
                )
            )
    chamber = None
    if spec.motor_kind == "GENERIC":
        chamber = ChamberDrawing(
            position=float(motor.chamber_position),
            radius=float(motor.chamber_radius),
            height=float(motor.chamber_height),
        )
    tanks = []
    for i, positioned in enumerate(_tanks_of(motor)):
        tank, position = positioned["tank"], float(positioned["position"])
        tanks.append(
            TankDrawing(
                name=_tank_name(spec, i),
                position=position,
                outline=[
                    (position + h, r) for h, r in tank_outline(tank.geometry)
                ],
                liquid_level_at_ignition=_value(
                    lambda: position + tank.liquid_height(start)
                ),
                liquid_level_at_burn_out=_value(
                    lambda: position + tank.liquid_height(out)
                ),
            )
        )
    nozzle = NozzleDrawing(
        position=float(motor.nozzle_position),
        exit_radius=float(motor.nozzle_radius),
        throat_radius=(
            float(motor.throat_radius)
            if spec.motor_kind in ("SOLID", "HYBRID")
            else None
        ),
    )
    centers = CentersOfMass(
        dry=float(motor.center_of_dry_mass_position),
        at_ignition=_value(lambda: motor.center_of_mass(start)),
        at_burn_out=_value(lambda: motor.center_of_mass(out)),
    )
    drawing = MotorDrawing(
        coordinate_system_orientation=motor.coordinate_system_orientation,
        nozzle=nozzle,
        grains=grains,
        chamber=chamber,
        tanks=tanks,
        center_of_mass=centers,
        extent=DrawingExtent(x_min=0.0, x_max=0.0, max_radius=0.0),
    )
    xs, radii = _parts_span(drawing)
    xs += [
        x
        for x in (centers.dry, centers.at_ignition, centers.at_burn_out)
        if x is not None
    ]
    drawing.extent = DrawingExtent(
        x_min=min(xs), x_max=max(xs), max_radius=max(radii)
    )
    return drawing


def motor_warnings(spec: MotorSpec, motor) -> list[Problem]:
    """What does not keep ``spec`` from being built but a person should
    see, each on its field. What cannot be built at all is refused before
    (by ``MotorSpec``, the builder or RocketPy) and is not repeated here:
    a burn whose end is not after its start, a liquid or a hybrid motor
    without tanks, a tank holding more than its volume."""
    found: list[Problem] = []

    def warn(message: str, field: str) -> None:
        found.append(
            problem("motor", message, field=field, severity="warning")
        )

    if spec.motor_kind in ("SOLID", "HYBRID"):
        if spec.throat_radius > spec.nozzle_radius:
            warn(
                f"The nozzle's throat ({spec.throat_radius:g} m radius) is "
                f"wider than its exit ({spec.nozzle_radius:g} m radius): a "
                "nozzle narrows to its throat and widens to its exit.",
                "throat_radius",
            )
    if spec.motor_kind in ("LIQUID", "HYBRID"):
        built = [positioned["tank"] for positioned in _tanks_of(motor)]
        for index, tank in enumerate(spec.tanks or []):
            found += tank_warnings(
                tank, index, built[index] if index < len(built) else None
            )
    if (
        spec.motor_kind == "GENERIC"
        and spec.center_of_dry_mass_position == 0
        and spec.chamber_position
    ):
        # ``GenericMotor`` takes a center of dry mass of 0 as not given.
        warn(
            "The center of dry mass is at 0 m, which RocketPy's generic "
            "motor takes as not given: it puts it at the chamber's center, "
            f"{spec.chamber_position:g} m. Give it a position other than "
            "0, a very small one if it is at the origin.",
            "center_of_dry_mass_position",
        )
    expression = isinstance(spec.thrust_from, ThrustFromExpression)
    if expression:
        negative = _first_negative(spec)
        if negative is not None:
            warn(
                "The thrust expression first goes below zero at t = "
                f"{negative:g} s. A negative thrust pushes the rocket "
                "backwards, and RocketPy counts propellant as flowing back "
                "into the motor while it lasts: check the expression if "
                "that is not meant.",
                "thrust_from.text",
            )
    elif spec.burn_time is not None and spec.reshape_thrust_curve is False:
        start, out = burn_interval(spec)
        times = [time for time, _ in spec.thrust_source]
        first, last = min(times), max(times)
        if start < first or out > last:
            warn(
                f"The burn, from {start:g} s to {out:g} s, runs past the "
                f"thrust curve, which runs from {first:g} s to {last:g} s: "
                "RocketPy flies only the curve's thrust but keeps the burn "
                "times given, so the burn duration and the average thrust "
                "count time without thrust. Match the burn time to the "
                "curve, or reshape the curve.",
                "burn_time",
            )
    return found


# ---- helpers ----


def _first_negative(spec: MotorSpec) -> Optional[float]:
    """The first time the spec's thrust expression is below zero, of the
    times it is read at before the build; None when it never is. The build
    has read it at all of them, so it has a value at each."""
    thrust = thrust_function(spec.thrust_from.text)
    for time, value in sample(thrust, expression_check_times(spec)):
        if value < 0:
            return time
    return None


def tank_outline(geometry) -> list[tuple[float, float]]:
    """A RocketPy tank geometry's wall as (height, radius) points in its own
    frame, from its bottom to its top: the heights RocketPy samples its
    radius at, where the radius is the shape's own (100 a stretch, which
    is fine enough for a sphere: its chords stray from the circle by half
    a percent of the radius at most), less the points on a straight line
    between their neighbours."""
    radius = geometry.radius
    heights = getattr(radius, "x_array", None)
    if heights is None:
        heights = np.linspace(geometry.bottom, geometry.top, 200)
        radii = np.asarray(radius.get_value(heights), dtype=float)
    else:
        heights = np.asarray(heights, dtype=float)
        radii = np.asarray(radius.y_array, dtype=float)
    points = list(zip(heights.tolist(), radii.tolist()))
    kept = points[:1]
    for k in range(1, len(points) - 1):
        (h0, r0), (h1, r1), (h2, r2) = points[k - 1], points[k], points[k + 1]
        between = r0 + (r2 - r0) * (h1 - h0) / (h2 - h0) if h2 != h0 else r0
        if abs(r1 - between) > 1e-12 * max(1.0, abs(r1)):
            kept.append(points[k])
    if len(points) > 1:
        kept.append(points[-1])
    return kept


def _grains_of(motor):
    """The RocketPy motor holding the grains: a hybrid motor's ``solid``."""
    return getattr(motor, "solid", motor)


def _tanks_of(motor) -> list:
    return list(getattr(motor, "positioned_tanks", None) or [])


def _tank_name(spec: MotorSpec, index: int) -> str:
    tanks = spec.tanks or []
    name = tanks[index].name if index < len(tanks) else None
    return name or f"Tank {index + 1}"


def _parts_span(drawing: MotorDrawing) -> tuple[list[float], list[float]]:
    """Positions and radii the parts reach."""
    nozzle = drawing.nozzle
    xs = [nozzle.position]
    radii = [nozzle.exit_radius]
    for grain in drawing.grains:
        xs += [
            grain.position - grain.height / 2,
            grain.position + grain.height / 2,
        ]
        radii.append(grain.outer_radius)
    if drawing.chamber is not None:
        chamber = drawing.chamber
        xs += [
            chamber.position - chamber.height / 2,
            chamber.position + chamber.height / 2,
        ]
        radii.append(chamber.radius)
    for tank in drawing.tanks:
        xs += [x for x, _ in tank.outline]
        radii += [abs(r) for _, r in tank.outline]
    return xs, radii


def _parts_radius(drawing: MotorDrawing) -> float:
    return max(_parts_span(drawing)[1])


def _parts_length(drawing: MotorDrawing) -> float:
    xs = _parts_span(drawing)[0]
    return max(xs) - min(xs)


def _samples(get: Callable, times: np.ndarray) -> Optional[Samples]:
    """The function ``get()`` returns, at ``times``; None when RocketPy
    cannot compute it."""
    try:
        function = get()
        try:
            values = np.asarray(function(times), dtype=float)
            if values.shape != times.shape:
                raise ValueError
        except Exception:  # noqa: BLE001 - one time at a time instead
            values = np.asarray(
                [function(float(t)) for t in times], dtype=float
            )
    except Exception:  # noqa: BLE001 - a curve RocketPy cannot give
        return None
    return [float(v) if math.isfinite(v) else None for v in values]


def _value(get: Callable) -> Optional[float]:
    """``get()`` as a float; None when RocketPy gives no finite value."""
    try:
        value = float(get())
    except Exception:  # noqa: BLE001 - a figure RocketPy cannot give
        return None
    return value if math.isfinite(value) else None


def _why(error: BaseException) -> str:
    """RocketPy's words, on one line, without the closing full stop."""
    text = " ".join(str(error).split()) or type(error).__name__
    return text[:-1] if text.endswith(".") else text
