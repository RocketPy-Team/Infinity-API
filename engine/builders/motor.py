"""The motor spec into RocketPy's ``SolidMotor``, ``HybridMotor``,
``LiquidMotor`` or ``GenericMotor``, with its tanks.

The spec is one flat model for the four kinds: each kind's class is given the
arguments it takes and no others, and an argument left as ``None`` is not
given, so RocketPy's default stands. ``thrust_from`` only says where the
thrust points came from and is not used here.
"""

from __future__ import annotations

from contextlib import contextmanager
from typing import Optional

from engine.models.sub.tanks import MotorTank, TankKinds
from engine.specs.common import BuildError, Problem, problem
from engine.specs.motor import MotorSpec

# The arguments every kind takes.
_MOTOR = (
    "thrust_source",
    "burn_time",
    "reshape_thrust_curve",
    "interpolation_method",
    "coordinate_system_orientation",
    "reference_pressure",
    "dry_mass",
    "dry_inertia",
    "center_of_dry_mass_position",
    "nozzle_radius",
    "nozzle_position",
)
_GRAINS = (
    "grain_number",
    "grain_density",
    "grain_outer_radius",
    "grain_initial_inner_radius",
    "grain_initial_height",
    "grain_separation",
    "grains_center_of_mass_position",
    "throat_radius",
    "only_radial_burn",
)

# The spec's fields each kind's RocketPy class takes, by their names there.
ARGUMENTS_BY_KIND: dict[str, tuple[str, ...]] = {
    "SOLID": _MOTOR + _GRAINS,
    "HYBRID": _MOTOR + _GRAINS,
    "LIQUID": _MOTOR,
    "GENERIC": _MOTOR
    + (
        "chamber_radius",
        "chamber_height",
        "chamber_position",
        "propellant_initial_mass",
    ),
}

# The fields each kind of tank takes besides those all tanks take. RocketPy
# has no default for any of them.
TANK_ARGUMENTS_BY_KIND: dict[TankKinds, tuple[str, ...]] = {
    TankKinds.LEVEL: ("liquid_height",),
    TankKinds.MASS: ("liquid_mass", "gas_mass"),
    TankKinds.MASS_FLOW: (
        "initial_liquid_mass",
        "initial_gas_mass",
        "liquid_mass_flow_rate_in",
        "gas_mass_flow_rate_in",
        "liquid_mass_flow_rate_out",
        "gas_mass_flow_rate_out",
    ),
    TankKinds.ULLAGE: ("ullage",),
}


def build_motor(spec: MotorSpec):
    """RocketPy's motor of the spec's kind, with its tanks for a liquid or a
    hybrid motor.

    Raises :class:`engine.specs.common.BuildError` when RocketPy refuses a
    value, or for a thrust curve it cannot use.
    """
    from rocketpy import GenericMotor, HybridMotor, LiquidMotor, SolidMotor

    refused = _thrust_curve_problem(spec)
    if refused is not None:
        raise BuildError([refused])

    motor_class = {
        "SOLID": SolidMotor,
        "HYBRID": HybridMotor,
        "LIQUID": LiquidMotor,
        "GENERIC": GenericMotor,
    }[spec.motor_kind]
    arguments = {
        name: getattr(spec, name)
        for name in ARGUMENTS_BY_KIND[spec.motor_kind]
        if getattr(spec, name) is not None
    }
    with _placed(None):
        motor = motor_class(**arguments)

    if spec.motor_kind in ("LIQUID", "HYBRID"):
        for index, tank in enumerate(spec.tanks):
            label = f"Tank {index + 1}"
            rocketpy_tank = _tank(tank, label)
            with _placed("tanks", label):
                motor.add_tank(rocketpy_tank, tank.position)
    return motor


def _thrust_curve_problem(spec: MotorSpec) -> Optional[Problem]:
    """What RocketPy cannot build from the thrust curve and the burn time,
    and the spec lets through. RocketPy divides by zero on a curve or a
    reshape that lasts no time. A burn that misses the curve gives a motor
    with no thrust, and a solid or hybrid one never finishes building."""
    times = [time for time, _ in spec.thrust_source]
    first, last = min(times), max(times)
    if first == last:
        return problem(
            "motor",
            "The thrust curve needs points at two different times at least.",
            field="thrust_source",
        )
    if spec.reshape_thrust_curve is not False:
        # The reshaped curve sets the burn: ``burn_time`` is not used.
        if spec.reshape_thrust_curve[0] <= 0:
            return problem(
                "motor",
                "The burn out time of the reshaped thrust curve must be "
                "greater than zero.",
                field="reshape_thrust_curve",
            )
        return None
    if spec.burn_time is not None:
        start, out = (
            spec.burn_time
            if isinstance(spec.burn_time, tuple)
            else (0.0, spec.burn_time)
        )
        if out <= first or start >= last:
            return problem(
                "motor",
                f"The burn, from {start:g} s to {out:g} s, misses the thrust "
                f"curve, which runs from {first:g} s to {last:g} s.",
                field="burn_time",
            )
    return None


def _tank(tank: MotorTank, label: str):
    """RocketPy's tank for ``tank``, as ``engine.services.motor`` builds it.
    ``label`` names the tank in problems."""
    from rocketpy import (
        Fluid,
        LevelBasedTank,
        MassBasedTank,
        MassFlowRateBasedTank,
        TankGeometry,
        UllageBasedTank,
    )

    def refuse(message: str):
        raise BuildError(
            [problem("motor", f"{label}: {message}", field="tanks")]
        )

    # A dict would silently keep only the last of two equal ranges.
    geometry = dict(tank.geometry)
    if len(geometry) != len(tank.geometry):
        refuse("each (start, end) range of its geometry must be given once.")
    names = TANK_ARGUMENTS_BY_KIND[tank.tank_kind]
    missing = [name for name in names if getattr(tank, name) is None]
    if missing:
        refuse(f"a {tank.tank_kind.value} tank needs {', '.join(missing)}.")

    tank_class = {
        TankKinds.LEVEL: LevelBasedTank,
        TankKinds.MASS: MassBasedTank,
        TankKinds.MASS_FLOW: MassFlowRateBasedTank,
        TankKinds.ULLAGE: UllageBasedTank,
    }[tank.tank_kind]
    with _placed("tanks", label):
        return tank_class(
            name=tank.name,
            geometry=TankGeometry(geometry_dict=geometry),
            flux_time=tank.flux_time,
            # RocketPy needs its own Fluid, not the spec's.
            gas=Fluid(name=tank.gas.name, density=tank.gas.density),
            liquid=Fluid(name=tank.liquid.name, density=tank.liquid.density),
            discretize=tank.discretize,
            **{name: getattr(tank, name) for name in names},
        )


@contextmanager
def _placed(field: Optional[str], label: Optional[str] = None):
    """A ``ValueError``, which is how RocketPy refuses a value, raised as a
    problem on ``field`` of the motor, its message led by ``label``. Any
    other error is not a value refused, and is left as it is."""
    try:
        yield
    except ValueError as error:
        message = _sentence(error)
        if label:
            message = f"{label}: {message}"
        raise BuildError([problem("motor", message, field=field)]) from error


def _sentence(error: BaseException) -> str:
    """RocketPy's message on one line, ending with a full stop."""
    text = " ".join(str(error).split()) or type(error).__name__
    return text if text.endswith((".", "!", "?")) else f"{text}."
