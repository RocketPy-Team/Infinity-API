"""A motor (``design/DECISIONS.md`` 13.4).

Field names are the arguments of RocketPy's ``SolidMotor``, ``HybridMotor``,
``LiquidMotor`` and ``GenericMotor``, with RocketPy's defaults. One model
holds the four kinds, told apart by ``motor_kind``; a field a kind does not
take is not an error, and is not passed to RocketPy for that kind. The
motor's name is the ``name`` of the project's saved entry, not part of the
spec.
"""

from __future__ import annotations

from typing import Annotated, Literal, Optional, Union

from pydantic import Field, ValidationError, field_validator, model_validator
from pydantic_core import InitErrorDetails, PydanticCustomError

from engine.builders.expressions import expression_problems
from engine.models.sub.tanks import MotorTank
from engine.specs.common import Inertia, SpecModel, Table


class ThrustFromFile(SpecModel):
    """The thrust points were read from a file (.eng, .rse or .csv)."""

    kind: Literal["file"] = "file"
    name: str = Field(min_length=1)


class ThrustFromThrustCurve(SpecModel):
    """The thrust points were downloaded from ThrustCurve.org: the motor's id
    there and its designation, such as "M1670"."""

    kind: Literal["thrustcurve"] = "thrustcurve"
    id: str = Field(min_length=1)
    designation: str = Field(min_length=1)


class ThrustFromConstant(SpecModel):
    """The thrust points are a constant thrust, in N, over the burn."""

    kind: Literal["constant"] = "constant"
    thrust: float = Field(gt=0)


class ThrustFromTyped(SpecModel):
    """The thrust points were typed in."""

    kind: Literal["typed"] = "typed"


class ThrustFromExpression(SpecModel):
    """The thrust is an expression of the time ``t`` in s, such as
    ``2000 * exp(-t / 3)``, which ``engine.builders.expressions`` reads
    (never as code). It is the source: the motor's ``thrust_source`` is not
    used, and its ``burn_time`` is needed."""

    kind: Literal["expression"] = "expression"
    # 1 to 500 characters, the spaces around it not counted.
    text: str

    @field_validator("text")
    @classmethod
    def _an_expression(cls, value: str) -> str:
        problems = expression_problems(value)
        if problems:
            raise ValueError(problems[0])
        return value


ThrustFrom = Annotated[
    Union[
        ThrustFromFile,
        ThrustFromThrustCurve,
        ThrustFromConstant,
        ThrustFromTyped,
        ThrustFromExpression,
    ],
    Field(discriminator="kind"),
]

# RocketPy's ``burn_time``: the burn out time in s (the burn starts at 0), or
# the (start, out) pair.
BurnTime = Union[Annotated[float, Field(gt=0)], tuple[float, float]]

MotorKind = Literal["SOLID", "HYBRID", "LIQUID", "GENERIC"]

_GRAINS = (
    "grain_number",
    "grain_density",
    "grain_outer_radius",
    "grain_initial_inner_radius",
    "grain_initial_height",
    "grain_separation",
    "grains_center_of_mass_position",
)
_DRY = ("dry_mass", "dry_inertia", "center_of_dry_mass_position")

# The fields each kind needs besides ``thrust_source`` and ``nozzle_radius``,
# which every kind needs: the arguments RocketPy's class for that kind takes
# without a default, and the tanks of a liquid and a hybrid motor, which
# RocketPy adds with ``add_tank`` and without which the motor has no
# propellant.
REQUIRED_BY_KIND: dict[str, tuple[str, ...]] = {
    "SOLID": _DRY + _GRAINS,
    "HYBRID": _DRY + _GRAINS + ("tanks",),
    "LIQUID": _DRY + ("tanks",),
    "GENERIC": (
        "burn_time",
        "chamber_radius",
        "chamber_height",
        "chamber_position",
        "propellant_initial_mass",
    ),
}


class MotorSpec(SpecModel):
    """A motor of any of RocketPy's four kinds."""

    motor_kind: MotorKind
    # The points that are flown: (time in s, thrust in N) rows, at least
    # one. With a thrust given as an expression, not used, and may be empty.
    thrust_source: Table
    # Where the points came from. Left out: they were typed in. An
    # expression is the thrust itself, in place of the points.
    thrust_from: ThrustFrom = Field(default_factory=ThrustFromTyped)
    # None: from the first to the last time of ``thrust_source``, as RocketPy
    # does. A GENERIC motor needs it, and so does a thrust given as an
    # expression.
    burn_time: Optional[BurnTime] = None
    # For a curve against time alone, RocketPy's ``Function`` takes these.
    interpolation_method: Literal[
        "linear", "spline", "akima", "polynomial", "previous"
    ] = "linear"
    # False, or (new burn out time in s, new total impulse in N s).
    reshape_thrust_curve: Union[Literal[False], tuple[float, float]] = False
    coordinate_system_orientation: Literal[
        "nozzle_to_combustion_chamber", "combustion_chamber_to_nozzle"
    ] = "nozzle_to_combustion_chamber"
    # Atmospheric pressure, in Pa, at which the thrust was measured.
    reference_pressure: Optional[float] = Field(None, gt=0)

    # Dry mass. None: RocketPy's default where the kind has one (GENERIC:
    # no dry mass, inertia zero, center of dry mass at the chamber).
    dry_mass: Optional[float] = Field(None, ge=0)
    dry_inertia: Optional[Inertia] = None
    center_of_dry_mass_position: Optional[float] = None

    # Nozzle.
    nozzle_radius: float = Field(gt=0)
    nozzle_position: float = 0.0
    # SOLID and HYBRID only.
    throat_radius: float = Field(0.01, gt=0)

    # Grains: SOLID and HYBRID.
    grain_number: Optional[int] = Field(None, ge=1)
    grain_density: Optional[float] = Field(None, gt=0)
    grain_outer_radius: Optional[float] = Field(None, gt=0)
    grain_initial_inner_radius: Optional[float] = Field(None, ge=0)
    grain_initial_height: Optional[float] = Field(None, gt=0)
    grain_separation: Optional[float] = Field(None, ge=0)
    grains_center_of_mass_position: Optional[float] = None
    # None: RocketPy's default for the kind (False for SOLID, True for
    # HYBRID).
    only_radial_burn: Optional[bool] = None

    # Propellant chamber: GENERIC.
    chamber_radius: Optional[float] = Field(None, gt=0)
    chamber_height: Optional[float] = Field(None, gt=0)
    chamber_position: Optional[float] = None
    propellant_initial_mass: Optional[float] = Field(None, gt=0)

    # Tanks: LIQUID and HYBRID, each with its position.
    tanks: Optional[list[MotorTank]] = None

    @field_validator("burn_time")
    @classmethod
    def _burn_time_pair(cls, value):
        if isinstance(value, tuple):
            start, out = value
            if not 0 <= start < out:
                raise ValueError(
                    "A burn time given as (start, out) needs 0 <= start < "
                    "out."
                )
        return value

    @model_validator(mode="after")
    def _thrust(self):
        """The points, unless the thrust is an expression, which needs a
        burn time. Each error is placed on its field."""
        errors: list[InitErrorDetails] = []
        expression = isinstance(self.thrust_from, ThrustFromExpression)
        if not expression and not self.thrust_source:
            # As ``Field(min_length=1)`` says it.
            errors.append(
                InitErrorDetails(
                    type="too_short",
                    loc=("thrust_source",),
                    input=self.thrust_source,
                    ctx={
                        "field_type": "List",
                        "min_length": 1,
                        "actual_length": 0,
                    },
                )
            )
        if expression and self.burn_time is None:
            message = (
                "A thrust given as an expression needs a burn time: RocketPy "
                "reads the expression over the burn, from its start to its "
                "end. Give the burn time."
            )
            errors.append(
                InitErrorDetails(
                    type=PydanticCustomError(
                        "missing", "{error}", {"error": message}
                    ),
                    loc=("burn_time",),
                    input=None,
                )
            )
        if errors:
            raise ValidationError.from_exception_data(
                type(self).__name__, errors
            )
        return self

    @model_validator(mode="after")
    def _required_for_kind(self):
        missing = [
            name
            for name in REQUIRED_BY_KIND[self.motor_kind]
            if getattr(self, name) in (None, [])
        ]
        if missing:
            raise ValueError(
                f"A {self.motor_kind} motor needs {', '.join(missing)}."
            )
        return self
