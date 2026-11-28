"""A tank of a liquid or a hybrid motor, as RocketPy's four tank classes
take it: its shape, the two fluids, and what it holds over time.

The fields follow RocketPy's arguments. A quantity RocketPy takes as a
value or as a function of time is a number, a table of (time in s, value)
rows read linearly between its rows, or a formula: an expression of the
time ``t`` in s, on the motor's clock (``engine.builders.expressions``
reads it, never as code). A density is a number, a table of (temperature,
pressure, density) rows, or a formula of the temperature ``T`` in K and the
pressure ``p`` in Pa.
"""

from enum import Enum
from typing import Dict, List, Optional, Tuple, Union

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    model_validator,
)
from pydantic_core import InitErrorDetails, PydanticCustomError

from engine.builders.expressions import (
    OF_STATE,
    OF_TIME,
    expression_problems,
)


class Formula(BaseModel):
    """A value given as an expression, such as ``0.5 * exp(-t / 2)`` for a
    quantity against time or ``1000 - 0.5 * (T - 273.15)`` for a density.
    The text is kept as written; it is 1 to 500 characters long, the spaces
    around it not counted, and is checked by the tank it is in, which knows
    which variables it may use."""

    model_config = ConfigDict(extra="forbid")

    expression: str


# A value that is constant, changes in time as (time in s, value) rows, or
# is a formula of ``t``.
Timed = Union[float, List[Tuple[float, float]], Formula]

# A density that is constant, in kg/m^3, depends on the fluid's state as
# (temperature in K, pressure in Pa, density in kg/m^3) rows, or is a
# formula of ``T`` and ``p``.
Density = Union[float, List[Tuple[float, float, float]], Formula]

# The fields of a tank that are ``Timed``.
TIMED_FIELDS = (
    "temperature",
    "pressure",
    "liquid_height",
    "liquid_mass",
    "gas_mass",
    "gas_mass_flow_rate_in",
    "gas_mass_flow_rate_out",
    "liquid_mass_flow_rate_in",
    "liquid_mass_flow_rate_out",
    "ullage",
)
FLUIDS = ("liquid", "gas")


def formula_name(field: str) -> str:
    """What the messages call the formula of ``field``, a timed field
    ("liquid_mass_flow_rate_out") or a fluid's density ("liquid.density")."""
    if field.endswith(".density"):
        return f"The expression of the {field.split('.')[0]}'s density"
    return f"The expression of the {field.replace('_', ' ')}"


class TankKinds(str, Enum):
    LEVEL: str = "LEVEL"
    MASS: str = "MASS"
    MASS_FLOW: str = "MASS_FLOW"
    ULLAGE: str = "ULLAGE"


class TankShapes(str, Enum):
    """RocketPy's ``CylindricalTank``, ``SphericalTank``, and a
    ``TankGeometry`` whose radius is a curve against height."""

    CYLINDER: str = "CYLINDER"
    SPHERE: str = "SPHERE"
    PROFILE: str = "PROFILE"


class TankFluids(BaseModel):
    name: str
    density: Density


class MotorTank(BaseModel):
    # The shape. With ``tank_shape`` it is one of RocketPy's own shapes,
    # from the fields under it. Without, it is ``geometry``: stretches
    # along the tank's axis, each ((start, end), radius), as RocketPy's
    # ``TankGeometry`` takes a dict of constant radii.
    geometry: Optional[List[Tuple[Tuple[float, float], float]]] = None
    tank_shape: Optional[TankShapes] = None
    # CYLINDER and SPHERE, m. Their zero is their middle.
    radius: Optional[float] = Field(None, gt=0)
    # CYLINDER, m: the whole height, caps included.
    height: Optional[float] = Field(None, gt=0)
    # CYLINDER: half spheres of the cylinder's radius at both ends.
    spherical_caps: bool = False
    # PROFILE: (height in m, radius in m) rows, read linearly between
    # them. The heights are the tank's own frame: its zero is theirs.
    profile: Optional[List[Tuple[float, float]]] = None

    gas: TankFluids
    liquid: TankFluids
    flux_time: Tuple[float, float]
    # Of the zero of the tank's frame, in the motor's coordinates, m.
    position: float
    # discretize is optional in RocketPy's Tank classes (defaults to 100).
    discretize: int = 100

    # The tank's state, for densities that depend on it. None: RocketPy's
    # defaults (273.15 K and 101325 Pa).
    temperature: Optional[Timed] = None
    pressure: Optional[Timed] = None

    # Level based tank parameters: the liquid's surface in the tank's
    # frame, m.
    liquid_height: Optional[Timed] = None

    # Mass based tank parameters, kg.
    liquid_mass: Optional[Timed] = None
    gas_mass: Optional[Timed] = None

    # Mass flow based tank parameters, kg/s and kg.
    gas_mass_flow_rate_in: Optional[Timed] = None
    gas_mass_flow_rate_out: Optional[Timed] = None
    liquid_mass_flow_rate_in: Optional[Timed] = None
    liquid_mass_flow_rate_out: Optional[Timed] = None
    initial_liquid_mass: Optional[float] = None
    initial_gas_mass: Optional[float] = None

    # Ullage based tank parameters: the volume of gas, m^3.
    ullage: Optional[Timed] = None

    # Optional parameters
    name: Optional[str] = None
    # Where a table came from, by the name of its field ("liquid_height",
    # "liquid.density", "profile"): the name of the file it was read from.
    # Only told back; the engine does not use it.
    tables_from: Dict[str, str] = Field(default_factory=dict)

    # Computed parameters
    tank_kind: TankKinds = TankKinds.MASS_FLOW

    @model_validator(mode="after")
    def _formulas(self):
        """Each formula an expression of what it may use: ``t`` for a
        quantity against time, ``T`` and ``p`` for a density. What is wrong
        is placed on the field itself (``liquid_mass_flow_rate_out``,
        ``liquid.density``), as a number of the wrong kind there is."""
        errors: list[InitErrorDetails] = []

        def check(value, loc: tuple, variables) -> None:
            if not isinstance(value, Formula):
                return
            field = ".".join(loc)
            problems = expression_problems(
                value.expression, variables, formula_name(field)
            )
            if problems:
                errors.append(
                    InitErrorDetails(
                        type=PydanticCustomError(
                            "value_error", "{error}", {"error": problems[0]}
                        ),
                        loc=loc,
                        input=value.expression,
                    )
                )

        for name in TIMED_FIELDS:
            check(getattr(self, name), (name,), OF_TIME)
        for fluid in FLUIDS:
            check(getattr(self, fluid).density, (fluid, "density"), OF_STATE)
        if errors:
            raise ValidationError.from_exception_data(
                type(self).__name__, errors
            )
        return self
