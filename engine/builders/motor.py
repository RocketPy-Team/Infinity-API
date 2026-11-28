"""The motor spec into RocketPy's ``SolidMotor``, ``HybridMotor``,
``LiquidMotor`` or ``GenericMotor``, with its tanks.

The spec is one flat model for the four kinds: each kind's class is given the
arguments it takes and no others, and an argument left as ``None`` is not
given, so RocketPy's default stands. ``thrust_from`` only says where the
thrust points came from and is not used here, unless it is an expression of
time: then the expression is the thrust, handed to RocketPy as a function.

What RocketPy does with a function as ``thrust_source``, as read in its
source and checked by running it: it needs ``burn_time``, and calls the
function with one float at a time, at 50 evenly spaced times from burn start
to burn out (both included), once, as the motor is built. Those 50 points are
the thrust curve from then on: read between them by ``interpolation_method``
(any of the spec's), zero outside the burn, reshaped by
``reshape_thrust_curve`` as a curve of points would be. ``reference_pressure``
is kept as given and does not touch the curve.
"""

from __future__ import annotations

from contextlib import contextmanager
from typing import Optional

import numpy as np

from engine.builders.expressions import (
    ThrustExpression,
    sample,
    thrust_function,
)
from engine.builders.tanks import (  # noqa: F401 - TANK_ARGUMENTS_BY_KIND
    TANK_ARGUMENTS_BY_KIND,
    rocketpy_tank,
    tank_geometry,
    tank_label,
    tank_problems,
)
from engine.models.sub.tanks import MotorTank
from engine.specs.common import BuildError, Problem, problem
from engine.specs.motor import MotorSpec, ThrustFromExpression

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
# How many times RocketPy reads a thrust given as a function over the burn
# (``Motor.__init__``: ``set_discrete(*burn_time, 50, ...)``).
ROCKETPY_THRUST_SAMPLES = 50
# How many more times, evenly spaced over the burn, the engine reads a
# thrust expression before handing it to RocketPy.
EXPRESSION_CHECKS = 200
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


def build_motor(spec: MotorSpec):
    """RocketPy's motor of the spec's kind, with its tanks for a liquid or a
    hybrid motor.

    Raises :class:`engine.specs.common.BuildError` when RocketPy refuses a
    value, or for a thrust curve it cannot use.
    """
    from rocketpy import GenericMotor, HybridMotor, LiquidMotor, SolidMotor

    thrust = None
    if isinstance(spec.thrust_from, ThrustFromExpression):
        thrust, refused = _expression_problem(spec)
    else:
        refused = _thrust_curve_problem(spec)
    refused = refused or _reshape_problem(spec) or _grain_problem(spec)
    if refused is not None:
        raise BuildError([refused])
    if spec.motor_kind in ("LIQUID", "HYBRID"):
        problems = [
            found
            for index, tank in enumerate(spec.tanks)
            for found in tank_problems(tank, index)
        ]
        if problems:
            raise BuildError(problems)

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
    if thrust is not None:
        arguments["thrust_source"] = thrust
    with _placed(None):
        motor = motor_class(**arguments)

    if spec.motor_kind in ("LIQUID", "HYBRID"):
        tanks = [_tank(tank, index) for index, tank in enumerate(spec.tanks)]
        for index, (tank, built) in enumerate(zip(spec.tanks, tanks)):
            with _placed("tanks", tank_label(index)):
                motor.add_tank(built, tank.position)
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
        return None
    if spec.burn_time is not None:
        start, out = burn_interval(spec)
        if out <= first or start >= last:
            return problem(
                "motor",
                f"The burn, from {start:g} s to {out:g} s, misses the thrust "
                f"curve, which runs from {first:g} s to {last:g} s.",
                field="burn_time",
            )
    return None


def _reshape_problem(spec: MotorSpec) -> Optional[Problem]:
    """A reshape RocketPy divides by zero on: one that lasts no time."""
    if (
        spec.reshape_thrust_curve is not False
        and spec.reshape_thrust_curve[0] <= 0
    ):
        return problem(
            "motor",
            "The burn out time of the reshaped thrust curve must be "
            "greater than zero.",
            field="reshape_thrust_curve",
        )
    return None


def burn_interval(spec: MotorSpec) -> tuple[float, float]:
    """The spec's burn as (start, out) in s; it must have a burn time."""
    if isinstance(spec.burn_time, tuple):
        start, out = spec.burn_time
        return float(start), float(out)
    return 0.0, float(spec.burn_time)


def expression_check_times(spec: MotorSpec) -> np.ndarray:
    """The times a thrust expression is read at before it is handed to
    RocketPy, in order: ``EXPRESSION_CHECKS`` evenly spaced over the burn,
    and the ``ROCKETPY_THRUST_SAMPLES`` RocketPy reads it at."""
    start, out = burn_interval(spec)
    return np.unique(
        np.concatenate(
            [
                np.linspace(start, out, EXPRESSION_CHECKS),
                rocketpy_thrust_times(spec),
            ]
        )
    )


def rocketpy_thrust_times(spec: MotorSpec) -> np.ndarray:
    """The times RocketPy reads a thrust given as a function at."""
    return np.linspace(*burn_interval(spec), ROCKETPY_THRUST_SAMPLES)


def _expression_problem(
    spec: MotorSpec,
) -> tuple[Optional[ThrustExpression], Optional[Problem]]:
    """The spec's thrust expression as the function RocketPy takes, or
    why it cannot be flown: a time over the burn at which it has no finite
    value, or no thrust at any of the times RocketPy reads it at. A
    negative thrust is not refused (``motor_warnings`` says it)."""
    text = spec.thrust_from.text

    def refused(message: str):
        return None, problem("motor", message, field="thrust_from.text")

    try:
        thrust = thrust_function(text)
        sample(thrust, expression_check_times(spec))
        read = sample(thrust, rocketpy_thrust_times(spec))
    except ValueError as error:
        # An ``ExpressionValueError`` (a time with no value), or a text the
        # spec let through and the evaluator does not take.
        return refused(str(error))
    if all(value == 0 for _, value in read):
        start, out = burn_interval(spec)
        return refused(
            "The thrust expression is zero at each of the "
            f"{ROCKETPY_THRUST_SAMPLES} times RocketPy reads it at, from "
            f"{start:g} s to {out:g} s, so the motor gives no impulse. "
            "RocketPy then works out an exhaust velocity of zero and a mass "
            "flow of zero, and the flight would see no propellant leave "
            "the motor. Give a thrust above zero during the burn."
        )
    return thrust, None


def _grain_problem(spec: MotorSpec) -> Optional[Problem]:
    """A grain RocketPy cannot burn and the spec lets through. One whose
    bore is as wide as the grain or wider holds no propellant, or a
    negative mass of it: RocketPy builds the motor all the same, with a
    negative propellant mass and exhaust velocity. One that burns only
    radially from no bore at all has no burning surface, and RocketPy's
    integration of its burn never ends (a hybrid burns only radially
    unless told otherwise)."""
    if spec.motor_kind not in ("SOLID", "HYBRID"):
        return None
    inner = spec.grain_initial_inner_radius
    outer = spec.grain_outer_radius
    if inner >= outer:
        return problem(
            "motor",
            f"The grains' inner radius ({inner:g} m) is not smaller than "
            f"their outer radius ({outer:g} m), so they hold no propellant: "
            "make the bore narrower than the grain.",
            field="grain_initial_inner_radius",
        )
    radial = spec.only_radial_burn
    if radial is None:
        radial = spec.motor_kind == "HYBRID"
    if radial and spec.grain_initial_inner_radius == 0:
        return problem(
            "motor",
            "A grain that burns only radially needs an inner radius greater "
            "than zero: give it a bore, or let it burn on its ends too.",
            field="grain_initial_inner_radius",
        )
    return None


def _tank(tank: MotorTank, index: int):
    """RocketPy's tank for ``tank``, at ``index`` of the motor's tanks,
    which :func:`tank_problems` passed."""
    label = tank_label(index)
    try:
        with _placed("tanks", label):
            return rocketpy_tank(tank)
    except BuildError as error:
        cause = str(error.__cause__)
        if cause.startswith("Input Function image"):
            # RocketPy checks the liquid and the gas each against the
            # tank's volume, but not together: too much of both fails on
            # looking up the gas's level, in words about its own functions.
            volume = tank_geometry(tank).total_volume
            message, field = (
                "the liquid and the gas together take more room than the "
                f"tank holds ({volume:.4g} m^3) at some time: make the tank "
                "larger, or put less in it.",
                None,
            )
        elif cause.startswith("Function is not bijective"):
            # The tank's volume against height does not grow everywhere,
            # so RocketPy finds no level for a volume.
            if tank.tank_shape is None:
                message, field = (
                    "RocketPy's curve through the radius of its stretches "
                    "swings so far where the radius jumps that its volume "
                    "does not grow with height, and no liquid level can be "
                    "found: make short stretches longer, or the jumps "
                    "between stretches smaller.",
                    "geometry",
                )
            else:
                message, field = (
                    "in RocketPy's reading of its shape its volume does not "
                    "grow with height, so no liquid level can be found.",
                    "tank_shape",
                )
        else:
            raise
        raise BuildError(
            [
                problem(
                    "motor",
                    f"{label}: {message}",
                    field=f"tanks.{index}.{field}" if field else "tanks",
                )
            ]
        ) from error.__cause__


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
