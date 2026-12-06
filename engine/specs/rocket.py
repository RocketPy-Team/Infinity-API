"""A rocket and its parts (``design/DECISIONS.md`` 13.5).

The rocket's own fields are the arguments of RocketPy's ``Rocket``; each
part's fields are the arguments of the ``Rocket.add_*`` method or of the
RocketPy class that builds it, with RocketPy's defaults. The parts are one
ordered list, told apart by ``kind``. Where RocketPy takes a Python function
(a controller, an effector, a parachute trigger), the spec holds its source
as ``code``; what each piece of code defines is in 14.4.
"""

from __future__ import annotations

import re
from collections import Counter
from typing import Annotated, Literal, Optional, Sequence, Union

from pydantic import (
    PositiveFloat,
    Discriminator,
    Field,
    StringConstraints,
    Tag,
    ValidationError,
    field_validator,
    model_validator,
)
from pydantic_core import InitErrorDetails, PydanticCustomError

from engine.builders.expressions import (
    OF_MACH,
    coefficient_lead,
    coefficient_problems,
    expression_problems,
)
from engine.specs.common import (
    Curve1D,
    Id,
    Inertia,
    MemoryValue,
    SourceFile,
    SpecModel,
    Table,
    Vector3,
    When,
    WhenNever,
    check_names,
    check_unique,
    code_name,
)

# What the messages about a drag expression start with.
DRAG_EXPRESSION = "The drag expression"

# A position along the rocket's axis, in m in the rocket's coordinate system,
# or a point (x, y, z) in it.
AxialOrPoint = Union[float, Vector3]

# RocketPy's ``active_during``: the motor phase a surface makes force in.
ActiveDuring = Literal["always", "power_on", "power_off"]

# (low, high), as RocketPy takes control and deflection limits.
Limits = tuple[float, float]


class _Part(SpecModel):
    """What every part has: an id that never changes, made by the app, and a
    name, which also gives the part's code name (``parts.<code name>``)."""

    id: Id
    name: str = Field(min_length=1)


def _check_limits(limits: Limits, what: str) -> None:
    if limits[0] > limits[1]:
        raise ValueError(f"The {what} must be (low, high) with low <= high.")


class _Controllable(SpecModel):
    """The controls a controller can set on a part, as RocketPy's
    ``Controllable`` takes them: their names, the value each starts every
    flight at (0 when left out) and the (low, high) each is kept within."""

    controls: list[str] = Field(default_factory=list)
    control_defaults: Optional[dict[str, float]] = None
    control_limits: Optional[dict[str, Limits]] = None

    @model_validator(mode="after")
    def _check_controls(self):
        check_names(self.controls, "control")
        for setting in ("control_defaults", "control_limits"):
            given = getattr(self, setting) or {}
            unknown = sorted(set(given) - set(self.controls))
            if unknown:
                raise ValueError(
                    f"The {setting.replace('_', ' ')} name '{unknown[0]}', "
                    "which is not one of the controls."
                )
        for control, limits in (self.control_limits or {}).items():
            _check_limits(limits, f"limits of the control '{control}'")
        return self


# Nose cone


class NosePart(_Part):
    """RocketPy's ``add_nose``. Its ``kind`` argument is ``shape`` here, since
    ``kind`` tells the parts apart."""

    kind: Literal["nose"] = "nose"
    # RocketPy reads the shape without case or spaces ("von Karman" is
    # "vonkarman"); the spec keeps that form.
    shape: Literal[
        "conical",
        "ogive",
        "tangent",
        "lvhaack",
        "vonkarman",
        "elliptical",
        "parabolic",
        "powerseries",
    ]
    length: float = Field(gt=0)
    # Position of the tip.
    position: float
    # None: the rocket's radius.
    base_radius: Optional[float] = Field(None, gt=0)
    bluffness: float = Field(0, ge=0, le=1)
    # The shape's exponent, for "powerseries" only.
    power: Optional[float] = Field(None, gt=0, le=1)

    @field_validator("shape", mode="before")
    @classmethod
    def _plain_shape(cls, value):
        if isinstance(value, str):
            return value.replace(" ", "").lower()
        return value

    @model_validator(mode="after")
    def _powerseries(self):
        if self.shape == "powerseries":
            if self.power is None:
                raise ValueError("A powerseries nose cone needs its power.")
            if self.bluffness != 0:
                raise ValueError(
                    "A powerseries nose cone cannot have a bluffness."
                )
        return self


# Fin sets


class Airfoil(SpecModel):
    """RocketPy's ``airfoil`` pair: the airfoil's lift coefficient against
    angle of attack, and the unit of that angle."""

    lift_coefficient: Curve1D
    unit: Literal["radians", "degrees"]


def _plural(what: str) -> str:
    return "radii" if what == "radius" else f"{what}s"


class _FinSet(_Part):
    """What the three fin sets share. A set of 3 fins or more is RocketPy's
    ``add_*_fins``, evenly spaced with one cant angle. RocketPy's sets refuse
    fewer: a set of 1 or 2 is built as that many single fins. So is any set
    that gives ``angular_positions`` or ``cant_angles``, which place and cant
    each fin on its own."""

    kind: Literal["fins"] = "fins"
    n: int = Field(ge=1)
    # Position of the root chord's leading edge.
    position: float
    # In degrees.
    cant_angle: float = 0.0
    # None: the rocket's radius.
    radius: Optional[float] = Field(None, gt=0)
    # None: flat plates.
    airfoil: Optional[Airfoil] = None
    # One entry per fin, in degrees, for fins built one by one: where each is
    # around the rocket (RocketPy's ``angular_position``). None: evenly
    # spaced from 0, [0] for one fin, [0, 180] for two.
    angular_positions: Optional[list[float]] = None
    # One entry per fin, in degrees, for fins built one by one. None: each
    # has ``cant_angle``.
    cant_angles: Optional[list[float]] = None
    # One entry per fin, in m, for fins built one by one: the body's radius
    # where each fin stands. None, or a None entry: ``radius``, and the
    # rocket's when that is None too.
    radii: Optional[list[Optional[PositiveFloat]]] = None

    @model_validator(mode="after")
    def _one_by_one(self):
        """``angular_positions`` and ``cant_angles`` have one entry per fin. The first wrong one is refused on
        its field."""
        for field, what in (
            ("angular_positions", "angular position"),
            ("cant_angles", "cant angle"),
            ("radii", "radius"),
        ):
            given = getattr(self, field)
            if given is None:
                continue
            if len(given) != self.n:
                fins = "1 fin" if self.n == 1 else f"{self.n} fins"
                message = (
                    f"The set has {fins}, so it needs {self.n} "
                    f"{what if self.n == 1 else _plural(what)}, one per fin; "
                    f"{len(given)} given."
                )
            else:
                continue
            raise ValidationError.from_exception_data(
                type(self).__name__,
                [
                    InitErrorDetails(
                        type=PydanticCustomError(
                            "value_error", "{error}", {"error": message}
                        ),
                        loc=(field,),
                        input=given,
                    )
                ],
            )
        return self

    @property
    def one_by_one(self) -> bool:
        """Whether the fins are built as single fins: 1 or 2 always are, and
        a set of 3 or more is when each fin's place or cant is given."""
        return (
            self.n <= 2
            or self.angular_positions is not None
            or self.cant_angles is not None
            or self.radii is not None
        )

    def fins_around(self) -> list[tuple[float, float]]:
        """(angular position, cant angle) of each fin of a set of 1 or 2, in
        degrees, the defaults filled in."""
        positions = self.angular_positions
        if positions is None:
            positions = [360 * i / self.n for i in range(self.n)]
        cants = self.cant_angles
        if cants is None:
            cants = [self.cant_angle] * self.n
        return list(zip(positions, cants))


class TrapezoidalFinsPart(_FinSet):
    """RocketPy's ``add_trapezoidal_fins``."""

    fins_kind: Literal["trapezoidal"] = "trapezoidal"
    root_chord: float = Field(gt=0)
    tip_chord: float = Field(ge=0)
    span: float = Field(gt=0)
    # At most one of the two; neither: the trailing edge is square to the
    # body.
    sweep_length: Optional[float] = None
    # In degrees.
    sweep_angle: Optional[float] = None

    @model_validator(mode="after")
    def _one_sweep(self):
        if self.sweep_length is not None and self.sweep_angle is not None:
            raise ValueError(
                "Give the sweep length or the sweep angle, not both."
            )
        return self


class EllipticalFinsPart(_FinSet):
    """RocketPy's ``add_elliptical_fins``."""

    fins_kind: Literal["elliptical"] = "elliptical"
    root_chord: float = Field(gt=0)
    span: float = Field(gt=0)


class FreeFormFinsPart(_FinSet):
    """RocketPy's ``add_free_form_fins``: the fin's outline as (x, y) points,
    from the root's leading edge at (0, 0), x towards the tail, y along the
    span; the last point joins the first."""

    fins_kind: Literal["free_form"] = "free_form"
    shape_points: Table = Field(min_length=3)


FinsPart = Annotated[
    Union[TrapezoidalFinsPart, EllipticalFinsPart, FreeFormFinsPart],
    Field(discriminator="fins_kind"),
]


# Tail and rail buttons


class TailPart(_Part):
    """RocketPy's ``add_tail``."""

    kind: Literal["tail"] = "tail"
    top_radius: float = Field(ge=0)
    bottom_radius: float = Field(ge=0)
    length: float = Field(gt=0)
    # Position of the tail's end nearest the nose.
    position: float
    # Reference radius. None: the rocket's radius.
    radius: Optional[float] = Field(None, gt=0)


class RailButtonsPart(_Part):
    """RocketPy's ``set_rail_buttons``."""

    kind: Literal["rail_buttons"] = "rail_buttons"
    upper_button_position: float
    lower_button_position: float
    # In degrees.
    angular_position: float = 45.0
    # None: the rocket's radius.
    radius: Optional[float] = Field(None, gt=0)


# Generic surface


# RocketPy's coefficient names, of either model. The generic model
# (``GenericSurface``) takes the body-frame forces cN, cY, cA, or the
# wind-frame cL, cQ, cD; the moments cm, cn, cl; and a rate derivative, a
# body-frame name followed by _p, _q or _r, such as cm_q. The linear model
# (``LinearGenericSurface``) takes derivatives: a force or moment name
# followed by _0, _alpha, _beta, _p, _q or _r, such as cN_alpha or cD_0.
CoefficientName = Annotated[
    str, StringConstraints(pattern=r"^c[NYALQDmnl](_(0|alpha|beta|p|q|r))?$")
]
_GENERIC_NAME = re.compile(r"^(c[NYALQDmnl]|c[NYAmnl]_[pqr])$")
_LINEAR_NAME = re.compile(r"^c[NYALQDmnl]_(0|alpha|beta|p|q|r)$")


def _check_model(coefficients: dict, linear: bool, axisymmetric: bool):
    """The coefficient names are those of the model chosen, and only the
    linear model is axisymmetric."""
    if axisymmetric and not linear:
        raise ValueError(
            "Only the linear model (LinearGenericSurface) can be "
            "axisymmetric: choose it, or leave axisymmetric out."
        )
    if linear:
        model, takes, other = (
            "the linear model (LinearGenericSurface)",
            "derivatives such as cN_alpha or cA_0",
            "the generic model",
        )
    else:
        model, takes, other = (
            "the generic model (GenericSurface)",
            "coefficients such as cN or cm_q",
            "the linear model",
        )
    pattern = _LINEAR_NAME if linear else _GENERIC_NAME
    wrong = sorted(name for name in coefficients if not pattern.match(name))
    if wrong:
        raise ValueError(
            f"{', '.join(wrong)}: {model} is chosen, which takes {takes}. "
            f"Rename them, or choose {other}."
        )


# RocketPy's names for how a table of points is read between them, and
# outside them.
Interpolation = Literal[
    "linear",
    "polynomial",
    "akima",
    "spline",
    "shepard",
    "rbf",
    "nearest",
    "slinear",
    "cubic",
    "quintic",
    "pchip",
]
Extrapolation = Literal["constant", "natural", "zero"]


class CoefficientTable(SpecModel):
    """A coefficient as data points, as RocketPy takes a list of points with
    the names of its variables: each row is the value of each variable, in
    the order of ``variables``, then the coefficient."""

    # Such as ["alpha", "mach"]: RocketPy's variable names (alpha, beta,
    # alpha_total, phi, mach, reynolds, pitch_rate, yaw_rate, roll_rate, the
    # angles also with _deg) and the surface's controls.
    variables: list[str] = Field(min_length=1)
    points: list[list[float]] = Field(min_length=1)
    source: Optional[SourceFile] = None
    # How the table is read between its points. None: linear. Which methods
    # suit a table follows its shape: one variable (linear, akima, spline,
    # polynomial), several on a regular grid (linear, nearest, slinear,
    # cubic, quintic, pchip), several scattered (linear, shepard, rbf).
    interpolation: Optional[Interpolation] = None
    # What the table gives outside its points. None: constant, the value at
    # the nearest end; natural keeps following the curve; zero gives 0.
    extrapolation: Optional[Extrapolation] = None

    @model_validator(mode="after")
    def _row_width(self):
        width = len(self.variables) + 1
        if any(len(row) != width for row in self.points):
            raise ValueError(
                f"Each row needs {width} values: one per variable, then the "
                "coefficient."
            )
        return self


class CoefficientExpression(SpecModel):
    """A coefficient written as an expression, such as ``0.4 + 0.1 *
    mach**2`` or ``2 * alpha if mach < 1 else 1.5 * alpha``, which
    ``engine.builders.expressions`` reads (never as code) and RocketPy takes
    as a function of the variables it uses. It may use RocketPy's names for
    a coefficient's variables (``alpha``, ``mach`` and the rest, see
    ``FLOW_VARIABLES`` there) and the surface's controls, so the surface it
    is a coefficient of checks it."""

    # 1 to 500 characters, the spaces around it not counted.
    expression: str


def _coefficient_form(value: object) -> Optional[str]:
    """Which form a coefficient is given in, from its shape: a number, an
    object with ``variables`` and ``points``, or one with ``expression``;
    None for anything else, which is refused with one plain message. Text
    is read as a number, as pydantic reads it."""
    if isinstance(value, CoefficientExpression):
        return "expression"
    if isinstance(value, CoefficientTable):
        return "table"
    if isinstance(value, (int, float, str)):
        return "number"
    if isinstance(value, dict):
        if "expression" in value:
            return "expression"
        if "variables" in value or "points" in value:
            return "table"
    return None


# A coefficient: a constant, a table, or an expression.
Coefficient = Annotated[
    Union[
        Annotated[float, Tag("number")],
        Annotated[CoefficientTable, Tag("table")],
        Annotated[CoefficientExpression, Tag("expression")],
    ],
    Discriminator(
        _coefficient_form,
        custom_error_type="coefficient_form",
        custom_error_message="Input should be a number, a table (with "
        "variables and points) or an expression (with expression).",
    ),
]


def _check_expressions(
    model, coefficients: dict, controls: Sequence[str]
) -> None:
    """Each coefficient given as an expression uses only what it may: the
    variables of a coefficient and ``controls``. The first problem found is
    raised on that coefficient, ``coefficients.<name>``."""
    for name, value in coefficients.items():
        if not isinstance(value, CoefficientExpression):
            continue
        problems = coefficient_problems(
            value.expression, controls, coefficient_lead(name)
        )
        if problems:
            raise ValidationError.from_exception_data(
                type(model).__name__,
                [
                    InitErrorDetails(
                        type=PydanticCustomError(
                            "value_error", "{error}", {"error": problems[0]}
                        ),
                        loc=("coefficients", name),
                        input=value.expression,
                    )
                ],
            )


class GenericSurfacePart(_Part, _Controllable):
    """RocketPy's ``GenericSurface``, or with ``linear`` its
    ``LinearGenericSurface``, added with ``add_surfaces``."""

    kind: Literal["generic_surface"] = "generic_surface"
    reference_area: float = Field(gt=0)
    reference_length: float = Field(gt=0)
    # The length of the Reynolds number the coefficients are given against.
    # None: the reference length.
    reynolds_length: Optional[float] = Field(None, gt=0)
    # Any coefficient left out is 0.
    coefficients: dict[CoefficientName, Coefficient]
    # True: the linear model, whose coefficients are derivatives.
    linear: bool = False
    # The linear model's: the yaw plane is filled in from the pitch plane.
    axisymmetric: bool = False
    # Where the forces act and the moments are taken about, from the
    # surface's position, z towards the nose.
    center_of_pressure: Vector3 = (0.0, 0.0, 0.0)
    # None: at the rocket's center of dry mass, as RocketPy places a surface
    # added without a position.
    position: Optional[AxialOrPoint] = None
    active_during: ActiveDuring = "always"
    active: bool = True

    @model_validator(mode="after")
    def _the_model(self):
        _check_model(self.coefficients, self.linear, self.axisymmetric)
        _check_expressions(self, self.coefficients, self.controls)
        return self


# Parachute


class TriggerApogee(SpecModel):
    kind: Literal["apogee"] = "apogee"


class TriggerHeight(SpecModel):
    """Opens on the way down, at this height above ground level, in m."""

    kind: Literal["height"] = "height"
    height: float = Field(gt=0)


class TriggerCode(SpecModel):
    """Python defining ``trigger(context)``, as RocketPy takes it."""

    kind: Literal["code"] = "code"
    code: str


Trigger = Annotated[
    Union[TriggerApogee, TriggerHeight, TriggerCode],
    Field(discriminator="kind"),
]


class ParachutePart(_Part):
    """RocketPy's ``add_parachute``."""

    kind: Literal["parachute"] = "parachute"
    cd_s: float = Field(gt=0)
    trigger: Trigger
    # In Hz.
    sampling_rate: float = Field(100, gt=0)
    # In s.
    lag: float = Field(0, ge=0)
    # Deprecated by RocketPy (removed in v1.16): (mean, standard deviation,
    # time correlation) of a noise on the pressure, in Pa.
    noise: tuple[float, float, float] = (0.0, 0.0, 0.0)
    # The inflated canopy. None: worked out from cd_s and drag_coefficient.
    radius: Optional[float] = Field(None, gt=0)
    # None: the radius.
    height: Optional[float] = Field(None, gt=0)
    porosity: float = Field(0.0432, ge=0, le=1)
    drag_coefficient: float = Field(1.4, gt=0)


# Air brakes and control fins


class DragCoefficientCurve(SpecModel):
    """The air brakes' drag coefficient as RocketPy takes a table of it: rows
    of (deployment level from 0 to 1, Mach number, drag coefficient)."""

    points: list[tuple[float, float, float]] = Field(min_length=1)
    source: Optional[SourceFile] = None


class AirBrakesPart(_Part):
    """RocketPy's ``AirBrakes``, added with ``add_surfaces``. A controller
    part sets their deployment level."""

    kind: Literal["air_brakes"] = "air_brakes"
    drag_coefficient_curve: DragCoefficientCurve
    # In m². None: the rocket's cross section, as ``add_air_brakes`` does.
    reference_area: Optional[float] = Field(None, gt=0)
    clamp: bool = True
    override_rocket_drag: bool = False
    initial_deployment_level: float = Field(0, ge=0, le=1)
    # None: at the rocket's center of dry mass.
    position: Optional[AxialOrPoint] = None
    active_during: ActiveDuring = "always"
    active: bool = True


class ControlFinsPart(_Part):
    """RocketPy's ``ControlFins``: turns the fins of the fin set whose id is
    ``fins``, one control per fin. Built from that set, in its place."""

    kind: Literal["control_fins"] = "control_fins"
    fins: Id
    # Fraction of the root chord, from its leading edge.
    hinge_position: float = Field(0.5, ge=0, le=1)
    # (low, high) deflection of each fin, in rad. None: no limits.
    deflection_limits: Optional[Limits] = None
    active_during: ActiveDuring = "always"
    active: bool = True

    @field_validator("deflection_limits")
    @classmethod
    def _ordered(cls, value):
        if value is not None:
            _check_limits(value, "deflection limits")
        return value


# Effectors


class ThrustEffectorPart(_Part, _Controllable):
    """RocketPy's ``ThrustEffector``, added with ``add_effector``. The code
    defines ``thrust_and_nozzle(thrust, nozzle, *controls, conditions)``. It
    acts on the motor's thrust at the nozzle, so it has no position."""

    kind: Literal["thrust_effector"] = "thrust_effector"
    code: str


class ForceEffectorPart(_Part, _Controllable):
    """RocketPy's ``ForceEffector``, added with ``add_effector``. The code
    defines ``force_and_moment(*controls, conditions)``."""

    kind: Literal["force_effector"] = "force_effector"
    code: str
    # None: at the center of dry mass. A number: along the rocket, placed
    # around it by ``angular_position`` (degrees) and ``radius`` (m). A
    # point: used as given.
    position: Optional[AxialOrPoint] = None
    angular_position: float = 0.0
    radius: float = Field(0.0, ge=0)

    @model_validator(mode="after")
    def _placed_along_the_rocket(self):
        placed = self.angular_position != 0 or self.radius != 0
        if placed and not isinstance(self.position, float):
            raise ValueError(
                "An angular position or a radius places the effector around "
                "a position along the rocket: give the position as a number."
            )
        return self


# Sensors

# One value for the three axes, or one per axis.
PerAxis = Union[float, Vector3]
# A float: the same range both ways; a pair: (lowest, highest), which is how
# RocketPy's code applies it (its docstring says "(positive, negative)").
# None: no limit (RocketPy's default, infinity).
MeasurementRange = Optional[Union[float, tuple[float, float]]]
# Three Euler angles in degrees, like every other angle of the specs and as
# RocketPy's code reads them (its docstring says rad), or a 3x3 rotation
# matrix from the sensor's frame to the rocket's.
Orientation = Union[Vector3, tuple[Vector3, Vector3, Vector3]]

# RocketPy's sensors compute the temperature effects from the operating
# temperature less 298.15 K, and document 298.15 as the default; the
# Barometer, Accelerometer and Gyroscope constructors default to 25, which
# would apply a bias of 273 K. The spec takes the documented 298.15.
_IDEAL_TEMPERATURE = 298.15


class BarometerSettings(SpecModel):
    """RocketPy's ``Barometer`` arguments, in Pa."""

    measurement_range: MeasurementRange = None
    resolution: float = Field(0, ge=0)
    noise_density: float = Field(0, ge=0)
    noise_variance: float = Field(1, ge=0)
    random_walk_density: float = Field(0, ge=0)
    random_walk_variance: float = Field(1, ge=0)
    constant_bias: float = 0
    # In K.
    operating_temperature: float = _IDEAL_TEMPERATURE
    temperature_bias: float = 0
    temperature_scale_factor: float = 0


class _InertialSettings(SpecModel):
    """What RocketPy's ``Accelerometer`` and ``Gyroscope`` share."""

    orientation: Orientation = (0.0, 0.0, 0.0)
    measurement_range: MeasurementRange = None
    resolution: float = Field(0, ge=0)
    noise_density: PerAxis = 0
    noise_variance: PerAxis = 1
    random_walk_density: PerAxis = 0
    random_walk_variance: PerAxis = 1
    constant_bias: PerAxis = 0
    # In K.
    operating_temperature: float = _IDEAL_TEMPERATURE
    temperature_bias: PerAxis = 0
    temperature_scale_factor: PerAxis = 0
    # In percent.
    cross_axis_sensitivity: float = 0


class AccelerometerSettings(_InertialSettings):
    """RocketPy's ``Accelerometer`` arguments, in m/s²."""

    consider_gravity: bool = False


class GyroscopeSettings(_InertialSettings):
    """RocketPy's ``Gyroscope`` arguments, in rad/s."""

    # In rad/s/g.
    acceleration_sensitivity: PerAxis = 0


class GnssSettings(SpecModel):
    """RocketPy's ``GnssReceiver`` arguments: standard deviations, in m."""

    position_accuracy: float = Field(0, ge=0)
    altitude_accuracy: float = Field(0, ge=0)


class _SensorPart(_Part):
    """A sensor, added with ``add_sensor`` at ``position``: a number along
    the rocket's axis, or a point (x, y, z)."""

    kind: Literal["sensor"] = "sensor"
    position: AxialOrPoint
    # In Hz.
    sampling_rate: float = Field(gt=0)


class BarometerPart(_SensorPart):
    sensor_kind: Literal["barometer"] = "barometer"
    settings: BarometerSettings = Field(default_factory=BarometerSettings)


class AccelerometerPart(_SensorPart):
    sensor_kind: Literal["accelerometer"] = "accelerometer"
    settings: AccelerometerSettings = Field(
        default_factory=AccelerometerSettings
    )


class GyroscopePart(_SensorPart):
    sensor_kind: Literal["gyroscope"] = "gyroscope"
    settings: GyroscopeSettings = Field(default_factory=GyroscopeSettings)


class GnssPart(_SensorPart):
    sensor_kind: Literal["gnss"] = "gnss"
    settings: GnssSettings = Field(default_factory=GnssSettings)


SensorPart = Annotated[
    Union[BarometerPart, AccelerometerPart, GyroscopePart, GnssPart],
    Field(discriminator="sensor_kind"),
]


# Controllers


class SampledControllerPart(_Part):
    """RocketPy's ``Controller``: runs at its sampling rate. The code defines
    ``controller(context)``."""

    kind: Literal["controller"] = "controller"
    controller_kind: Literal["sampled"] = "sampled"
    code: str
    # In Hz.
    sampling_rate: float = Field(gt=0)
    memory: dict[str, MemoryValue] = Field(default_factory=dict)
    outputs: list[str] = Field(default_factory=list)
    enabled: bool = True
    enable_on: When = Field(default_factory=WhenNever)
    disable_on: When = Field(default_factory=WhenNever)
    time_overshootable: bool = True

    @field_validator("outputs")
    @classmethod
    def _output_names(cls, value):
        check_names(value, "output")
        return value


class ContinuousControllerPart(_Part):
    """RocketPy's ``ContinuousController``: acts at every instant, inside the
    equations of motion. The code defines ``law(states, controls,
    conditions)`` and, with ``states``, ``state_derivative(states, controls,
    conditions)``. RocketPy gives it no memory, outputs, sampling rate or
    switching on and off."""

    kind: Literal["controller"] = "controller"
    controller_kind: Literal["continuous"] = "continuous"
    code: str
    states: list[str] = Field(default_factory=list)

    @field_validator("states")
    @classmethod
    def _state_names(cls, value):
        check_names(value, "state")
        return value


ControllerPart = Annotated[
    Union[SampledControllerPart, ContinuousControllerPart],
    Field(discriminator="controller_kind"),
]


def _part_kind(value: object) -> Optional[str]:
    """The ``kind`` of a part, as data or as a model."""
    if isinstance(value, dict):
        return value.get("kind")
    return getattr(value, "kind", None)


PART_KINDS = (
    "nose",
    "fins",
    "tail",
    "rail_buttons",
    "generic_surface",
    "parachute",
    "air_brakes",
    "control_fins",
    "thrust_effector",
    "force_effector",
    "sensor",
    "controller",
)

# A part, told apart by ``kind``. Fins, sensors and controllers are unions of
# their own, told apart by ``fins_kind``, ``sensor_kind`` and
# ``controller_kind``. This union reads ``kind`` through a function, not by
# the field's name as the others do: pydantic writes a union of unions told
# apart by a name into OpenAPI with schemas where OpenAPI allows only
# references, and FastAPI then refuses to build the API's schema. A missing
# or unknown kind gives an error with the context of pydantic's
# ``union_tag_invalid``.
Part = Annotated[
    Union[
        Annotated[NosePart, Tag("nose")],
        Annotated[FinsPart, Tag("fins")],
        Annotated[TailPart, Tag("tail")],
        Annotated[RailButtonsPart, Tag("rail_buttons")],
        Annotated[GenericSurfacePart, Tag("generic_surface")],
        Annotated[ParachutePart, Tag("parachute")],
        Annotated[AirBrakesPart, Tag("air_brakes")],
        Annotated[ControlFinsPart, Tag("control_fins")],
        Annotated[ThrustEffectorPart, Tag("thrust_effector")],
        Annotated[ForceEffectorPart, Tag("force_effector")],
        Annotated[SensorPart, Tag("sensor")],
        Annotated[ControllerPart, Tag("controller")],
    ],
    Discriminator(
        _part_kind,
        custom_error_type="part_kind",
        custom_error_message="The kind of a part must be one of "
        "{expected_tags}.",
        custom_error_context={
            "discriminator": "'kind'",
            "expected_tags": ", ".join(f"'{kind}'" for kind in PART_KINDS),
        },
    ),
]


# The rocket


class PartsAerodynamics(SpecModel):
    """The rocket's aerodynamics are those of its parts and drag curves."""

    kind: Literal["parts"] = "parts"


class CoefficientsAerodynamics(SpecModel):
    """A model of the whole rocket, RocketPy's ``add_full_body_aerodynamics``:
    a ``GenericSurface``, or with ``linear`` a ``LinearGenericSurface``, with
    these coefficients, referenced to the rocket's cross section and
    diameter."""

    kind: Literal["coefficients"] = "coefficients"
    # The file the model came from, when it came from one. Each coefficient
    # given as a table keeps its own.
    file: Optional[SourceFile] = None
    coefficients: dict[CoefficientName, Coefficient]
    # True: the linear model, whose coefficients are derivatives.
    linear: bool = False
    # The linear model's: the yaw plane is filled in from the pitch plane.
    axisymmetric: bool = False
    # True: the model replaces the parts' aerodynamics and the drag curves
    # (air brakes are kept). False: it is added to them.
    overwrite: bool = False
    # None: at the rocket's center of dry mass.
    position: Optional[float] = None
    # The length of the Reynolds number the coefficients are given against.
    # None: the rocket's diameter.
    reynolds_length: Optional[float] = Field(None, gt=0)

    @model_validator(mode="after")
    def _the_model(self):
        _check_model(self.coefficients, self.linear, self.axisymmetric)
        # The model of the whole rocket has no controls.
        _check_expressions(self, self.coefficients, ())
        return self


Aerodynamics = Annotated[
    Union[PartsAerodynamics, CoefficientsAerodynamics],
    Field(discriminator="kind"),
]


class Eccentricity(SpecModel):
    """RocketPy's ``add_cm_eccentricity``, ``add_cp_eccentricity`` and
    ``add_thrust_eccentricity``: (x, y) offsets in m. They are applied in
    that order, as a script would call them: moving the center of mass moves
    the other two the other way by the same amount, and each of those given
    with it then takes its own value."""

    cm: Optional[tuple[float, float]] = None
    cp: Optional[tuple[float, float]] = None
    thrust: Optional[tuple[float, float]] = None


class DragExpression(SpecModel):
    """A drag coefficient written as an expression of the Mach number ``M``,
    such as ``0.4 + 0.1 * M**2``, which ``engine.builders.expressions`` reads
    (never as code) and RocketPy takes as a function of the Mach number."""

    # 1 to 500 characters, the spaces around it not counted.
    expression: str

    @field_validator("expression")
    @classmethod
    def _an_expression(cls, value: str) -> str:
        problems = expression_problems(value, OF_MACH, DRAG_EXPRESSION)
        if problems:
            raise ValueError(problems[0])
        return value


# A drag coefficient against Mach number: points, or an expression of M.
Drag = Union[Curve1D, DragExpression]


class RocketSpec(SpecModel):
    """A rocket: RocketPy's ``Rocket``, its motor's position and its parts."""

    name: str = Field("Rocket", min_length=1)
    radius: float = Field(gt=0)
    # Without the motor, in kg.
    mass: float = Field(gt=0)
    center_of_mass_without_motor: float
    # Only used to give margins as a share of the length. None: measured
    # from the parts, as RocketPy does.
    length: Optional[float] = Field(None, gt=0)
    inertia: Inertia
    coordinate_system_orientation: Literal["tail_to_nose", "nose_to_tail"] = (
        "tail_to_nose"
    )
    motor_position: float
    # Drag coefficient against Mach number.
    power_off_drag: Drag
    power_on_drag: Drag
    aerodynamics: Aerodynamics = Field(default_factory=PartsAerodynamics)
    eccentricity: Optional[Eccentricity] = None
    parts: list[Part] = Field(default_factory=list)

    @model_validator(mode="after")
    def _check_parts(self):
        check_unique(
            [part.id for part in self.parts],
            "Two parts have the id '{}': each part needs its own.",
        )
        check_unique(
            [code_name(part.name) for part in self.parts],
            "Two parts have names that give the code name '{}': rename one.",
        )
        counts = Counter(part.kind for part in self.parts)
        if counts["nose"] > 1:
            raise ValueError("A rocket has at most one nose cone.")
        if counts["rail_buttons"] > 1:
            raise ValueError("A rocket has at most one set of rail buttons.")
        fin_sets = {part.id for part in self.parts if part.kind == "fins"}
        turned = [p.fins for p in self.parts if p.kind == "control_fins"]
        for fins in turned:
            if fins not in fin_sets:
                raise ValueError(
                    "Control fins turn a fin set of the rocket, and there is "
                    f"no fin set with the id '{fins}'."
                )
        check_unique(
            turned, "Two control fins turn the fin set '{}': keep one."
        )
        return self
