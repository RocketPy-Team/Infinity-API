"""A tank of a liquid or a hybrid motor (``MotorTank``) into RocketPy's tank
of its kind, and what is wrong or worth saying about it before and after.

Both the stateless builder (``engine.builders.motor``) and the older motor
service (``engine.services.motor``) build tanks here. The checks refuse what
RocketPy would build into nonsense, fail on with an error a person cannot
read, or never finish; the warnings say what RocketPy does with a value that
does not stop the build (a table that does not cover the flux time, a
density table read at default conditions).

What RocketPy does, as read in its source and checked by running it:

- A table of time is a ``Function`` read linearly between its rows, then
  sampled at ``discretize`` evenly spaced times over ``flux_time``. Rows
  outside the flux time are not used. Before its first and after its last
  row, a level, a mass, an ullage, a temperature or a pressure holds its
  first or last value; a mass flow rate is zero.
- A density table is a ``Function`` of temperature and pressure. Rows that
  hold every temperature at every pressure (a grid) are read linearly on the
  grid and continued linearly outside it. Other rows are read linearly
  inside the triangles they form (no value outside them but within their
  range), and outside their range by a radial basis function. It needs at
  least three rows, not all on one line. Without a temperature or a
  pressure the tank is at 273.15 K and 101325 Pa.
- A formula of time (an expression of ``t``) is handed to RocketPy as a
  function, which it calls with one number at a time, at ``discretize``
  evenly spaced times over ``flux_time`` (both ends included), once, as the
  tank is built: those samples are the quantity from then on, read linearly
  between them and holding the first and last outside the flux time. A
  temperature or a pressure read so is then read between its samples by a
  cubic spline, as a table of them is.
- A density formula (an expression of ``T`` and ``p``) is handed to
  RocketPy's ``Fluid`` as a function of two numbers. The tank calls it once
  for each of the ``discretize`` times over the flux time, with the tank's
  temperature and pressure there, one pair of numbers at a time, and reads
  the density between those times linearly.
- Every shape's radius is sampled at 100 evenly spaced heights per stretch
  and read between them by a cubic spline, across the stretches: where the
  radius jumps from one stretch to the next the spline overshoots, and the
  volume is off (by 0.2 to 1 percent for one jump, by far more for a short
  stretch between two jumps).
"""

from __future__ import annotations

import contextlib
import io
import math
from dataclasses import dataclass
from typing import Callable, Optional

import numpy as np

from engine.builders.expressions import (
    OF_STATE,
    OF_TIME,
    ExpressionValueError,
    expression_function,
    used_variables,
)
from engine.models.sub.tanks import (  # noqa: F401 - TIMED_FIELDS
    TIMED_FIELDS,
    Formula,
    MotorTank,
    TankKinds,
    TankShapes,
    formula_name,
)
from engine.specs.common import Problem, problem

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

# The timed fields RocketPy reads as zero outside their table; the others
# hold their first and last values.
FLOW_FIELDS = (
    "gas_mass_flow_rate_in",
    "gas_mass_flow_rate_out",
    "liquid_mass_flow_rate_in",
    "liquid_mass_flow_rate_out",
)

# RocketPy's tank state when none is given (``scipy.constants.zero_Celsius``
# and ``atm``, as ``Tank.temperature`` and ``Tank.pressure`` take them).
DEFAULT_TEMPERATURE = 273.15
DEFAULT_PRESSURE = 101325.0

# The heights RocketPy samples each stretch of a tank's radius at
# (``PiecewiseFunction``'s ``datapoints``).
RADIUS_SAMPLES = 100

# More samples in time than this take long to build and add nothing.
MAX_DISCRETIZE = 10000

# How many times, evenly spaced over the flux time, a formula is read
# before the build, besides the ``discretize`` times RocketPy reads it at.
FORMULA_CHECKS = 200

# Stretch ends closer than this, in m, are the same height.
_JOINED = 1e-9

_SHAPE_NOUNS = {
    TankShapes.CYLINDER: "cylinder",
    TankShapes.SPHERE: "sphere",
    TankShapes.PROFILE: "profile",
}


def tank_label(index: int) -> str:
    """How problems name the tank at ``index`` (0 based)."""
    return f"Tank {index + 1}"


# ---- building ----


def rocketpy_tank(tank: MotorTank):
    """RocketPy's tank for ``tank``. Assumes :func:`tank_problems` found
    nothing; RocketPy's own refusals (a tank overfilled, say) are raised as
    it raises them, mostly as ``ValueError``."""
    from rocketpy import (
        LevelBasedTank,
        MassBasedTank,
        MassFlowRateBasedTank,
        UllageBasedTank,
    )

    tank_class = {
        TankKinds.LEVEL: LevelBasedTank,
        TankKinds.MASS: MassBasedTank,
        TankKinds.MASS_FLOW: MassFlowRateBasedTank,
        TankKinds.ULLAGE: UllageBasedTank,
    }[tank.tank_kind]
    names = TANK_ARGUMENTS_BY_KIND[tank.tank_kind]
    state = {
        name: timed_source(getattr(tank, name), name)
        for name in ("temperature", "pressure")
        if getattr(tank, name) is not None
    }
    return tank_class(
        name=tank.name,
        geometry=tank_geometry(tank),
        flux_time=tank.flux_time,
        gas=rocketpy_fluid(tank.gas.name, tank.gas.density, "gas"),
        liquid=rocketpy_fluid(tank.liquid.name, tank.liquid.density, "liquid"),
        discretize=tank.discretize,
        **{name: timed_source(getattr(tank, name), name) for name in names},
        **state,
    )


def timed_source(value, name: str):
    """A timed field's value as RocketPy takes it: a number or a table as
    it is, a formula as the function of time its expression computes."""
    if isinstance(value, Formula):
        return expression_function(
            value.expression, OF_TIME, formula_name(name)
        )
    return value


def density_source(density, fluid: str):
    """A density as RocketPy's ``Fluid`` takes it: a number or a table as
    it is, a formula as the function of the temperature and the pressure,
    ``f(T, p)``, its expression computes. ``fluid`` is "liquid" or "gas"."""
    if isinstance(density, Formula):
        return expression_function(
            density.expression, OF_STATE, formula_name(f"{fluid}.density")
        )
    return density


def rocketpy_fluid(name: str, density, fluid: str = "liquid"):
    """RocketPy's ``Fluid``, named ``name``, the tank's ``fluid`` ("liquid"
    or "gas"): the spec's own would fail on the first density looked
    up."""
    from rocketpy import Fluid

    return Fluid(name=name, density=density_source(density, fluid))


def tank_geometry(tank: MotorTank):
    """RocketPy's geometry for the tank's shape: ``CylindricalTank``,
    ``SphericalTank``, or a ``TankGeometry`` from the profile or from the
    stretches of ``geometry``."""
    from rocketpy import CylindricalTank, SphericalTank, TankGeometry

    shape = tank.tank_shape
    if shape is TankShapes.CYLINDER:
        # RocketPy prints a note on stdout when it adds caps.
        with contextlib.redirect_stdout(io.StringIO()):
            return CylindricalTank(
                tank.radius, tank.height, spherical_caps=tank.spherical_caps
            )
    if shape is TankShapes.SPHERE:
        return SphericalTank(tank.radius)
    if shape is TankShapes.PROFILE:
        heights = np.array([h for h, _ in tank.profile], dtype=float)
        radii = np.array([r for _, r in tank.profile], dtype=float)
        # A callable: RocketPy reads a ``Function`` of points given as a
        # stretch's radius by a cubic spline, not linearly, whatever its
        # own interpolation.
        return TankGeometry(
            geometry_dict={
                (float(heights[0]), float(heights[-1])): _linear(
                    heights, radii
                )
            }
        )
    return TankGeometry(geometry_dict=dict(_joined(tank.geometry)))


def _linear(heights: np.ndarray, radii: np.ndarray) -> Callable:
    def radius(h):
        return np.interp(h, heights, radii)

    return radius


def _joined(geometry) -> list:
    """The stretches in order, each starting exactly where the one before
    ends when they are within ``_JOINED``."""
    stretches = sorted(
        ((float(s), float(e)), float(r)) for (s, e), r in geometry
    )
    joined = []
    for (start, end), radius in stretches:
        if joined and abs(start - joined[-1][0][1]) <= _JOINED:
            start = joined[-1][0][1]
        joined.append(((start, end), radius))
    return joined


def profile_volume(profile) -> float:
    """The volume the rows of a profile describe, read linearly between
    them (a stack of truncated cones), m^3."""
    return sum(
        math.pi * (h1 - h0) / 3 * (r0 * r0 + r0 * r1 + r1 * r1)
        for (h0, r0), (h1, r1) in zip(profile, profile[1:])
    )


# ---- what is refused ----


def tank_problems(tank: MotorTank, index: int) -> list[Problem]:
    """Errors for what keeps ``tank`` (at ``index`` of the motor's tanks)
    from being built: each on its field, ``tanks.<index>.<field>``, or on
    ``tanks`` when it is about no single field. Empty when RocketPy can be
    given it."""
    label = tank_label(index)
    found: list[Problem] = []

    def refuse(message: str, field: Optional[str] = None) -> None:
        found.append(
            problem(
                "motor",
                f"{label}: {message}",
                field=f"tanks.{index}.{field}" if field else "tanks",
            )
        )

    _shape_problems(tank, refuse)
    names = TANK_ARGUMENTS_BY_KIND[tank.tank_kind]
    missing = [name for name in names if getattr(tank, name) is None]
    if missing:
        refuse(f"a {tank.tank_kind.value} tank needs {', '.join(missing)}.")

    start, end = (float(t) for t in tank.flux_time)
    flux = math.isfinite(start) and math.isfinite(end) and end > start
    if not flux:
        refuse(
            f"its flux time must end after it starts (it runs from "
            f"{start:g} s to {end:g} s).",
            "flux_time",
        )
    discretize = 2 <= tank.discretize <= MAX_DISCRETIZE
    if not discretize:
        refuse(
            f"discretize must be from 2 to {MAX_DISCRETIZE} (it is "
            f"{tank.discretize}): it is how many times RocketPy samples the "
            "tank's tables over its flux time.",
            "discretize",
        )
    # A formula is read over the flux time, which must be one to read it
    # over.
    times = formula_times(tank) if flux and discretize else None
    for name in ("temperature", "pressure") + names:
        _timed_problems(name, getattr(tank, name), refuse, tank, times)
    for fluid in ("liquid", "gas"):
        _density_problems(fluid, getattr(tank, fluid).density, refuse)

    if not found:
        for fluid in ("liquid", "gas"):
            if isinstance(getattr(tank, fluid).density, Formula):
                _density_formula_problems(tank, fluid, refuse)
                continue
            path = density_path(tank, fluid)
            if path is not None:
                _path_problems(fluid, path, refuse)
    return found


def formula_times(tank: MotorTank) -> np.ndarray:
    """The times a formula of ``tank`` is read at before the build, in
    order: ``FORMULA_CHECKS`` evenly spaced over the flux time, and the
    ``discretize`` RocketPy reads it at."""
    start, end = (float(t) for t in tank.flux_time)
    return np.unique(
        np.concatenate(
            [
                np.linspace(start, end, FORMULA_CHECKS),
                np.linspace(start, end, tank.discretize),
            ]
        )
    )


def _flux_words(tank: MotorTank) -> str:
    start, end = (float(t) for t in tank.flux_time)
    return f"over the tank's flux time, from {start:g} s to {end:g} s"


def _default_state_words(tank: MotorTank) -> str:
    """What RocketPy takes for the state the tank does not give, as a
    sentence (empty when it gives both)."""
    said = [
        f"no {name}, so RocketPy takes {default:g} {unit}"
        for name, default, unit in (
            ("temperature", DEFAULT_TEMPERATURE, "K"),
            ("pressure", DEFAULT_PRESSURE, "Pa"),
        )
        if getattr(tank, name) is None
    ]
    return f" The tank gives {' and '.join(said)}." if said else ""


def _lowered(sentence: str) -> str:
    """A sentence that starts with "The" put after a tank's label."""
    return sentence[0].lower() + sentence[1:]


def _shape_problems(tank: MotorTank, refuse) -> None:
    shape = tank.tank_shape
    if shape is None:
        if tank.geometry is None:
            refuse(
                "give it a shape: a cylinder, a sphere, or a profile of "
                "heights and radii.",
                "tank_shape",
            )
        else:
            _geometry_problems(tank.geometry, refuse)
        return
    noun = _SHAPE_NOUNS[shape]
    if shape in (TankShapes.CYLINDER, TankShapes.SPHERE):
        if tank.radius is None:
            refuse(f"a {noun} needs its radius.", "radius")
    if shape is TankShapes.CYLINDER:
        if tank.height is None:
            refuse("a cylinder needs its height.", "height")
        elif (
            tank.spherical_caps
            and tank.radius is not None
            and not tank.height > 2 * tank.radius
        ):
            refuse(
                f"a cylinder with spherical caps must be taller than twice "
                f"its radius ({2 * tank.radius:g} m), each cap being as "
                f"high as the radius; it is {tank.height:g} m high. Make it "
                "taller, or make it a sphere.",
                "height",
            )
    if shape is TankShapes.PROFILE:
        _profile_problems(tank.profile or [], refuse)


def _profile_problems(rows, refuse) -> None:
    def say(message: str) -> None:
        refuse(message, "profile")

    if len(rows) < 2:
        say("a profile needs at least two rows of height and radius.")
        return
    for number, (height, radius) in enumerate(rows, start=1):
        if not (math.isfinite(height) and math.isfinite(radius)):
            say(f"row {number} of its profile is not two finite numbers.")
            return
    for number in range(2, len(rows) + 1):
        before, height = rows[number - 2][0], rows[number - 1][0]
        if height <= before:
            say(
                f"the heights of its profile must grow from row to row: row "
                f"{number} ({height:g} m) comes after {before:g} m."
            )
            return
    for number, (height, radius) in enumerate(rows, start=1):
        if radius < 0:
            say(
                f"row {number} of its profile has a negative radius "
                f"({radius:g} m)."
            )
            return
    if all(radius == 0 for _, radius in rows):
        say(
            "its profile has no width anywhere: give its rows a radius "
            "greater than zero."
        )
        return
    for number in range(2, len(rows) + 1):
        (h0, r0), (h1, r1) = rows[number - 2], rows[number - 1]
        if r0 == 0 and r1 == 0:
            say(
                f"rows {number - 1} and {number} of its profile both have a "
                f"radius of zero, so the tank has no width from {h0:g} m to "
                f"{h1:g} m and RocketPy cannot find a liquid level there: "
                "give one of them a radius."
            )
            return


def _geometry_problems(geometry, refuse) -> None:
    def say(message: str) -> None:
        refuse(message, "geometry")

    if not geometry:
        say("its geometry needs at least one stretch.")
        return
    ranges = [(float(s), float(e)) for (s, e), _ in geometry]
    for number, ((start, end), radius) in enumerate(geometry, start=1):
        if not all(math.isfinite(v) for v in (start, end, radius)):
            say(f"stretch {number} of its geometry is not finite numbers.")
            return
        if ranges.count((float(start), float(end))) > 1:
            # On the tank, as it always was.
            refuse(
                "each (start, end) range of its geometry must be given "
                f"once: ({start:g}, {end:g}) is a duplicate geometry range."
            )
            return
        if not end > start:
            say(
                f"stretch {number} of its geometry must end after it starts "
                f"(it runs from {start:g} m to {end:g} m)."
            )
            return
        if radius < 0:
            say(
                f"stretch {number} of its geometry has a negative radius "
                f"({radius:g} m)."
            )
            return
        if radius == 0:
            say(
                f"stretch {number} of its geometry has a radius of zero, so "
                f"the tank has no width from {start:g} m to {end:g} m and "
                "RocketPy cannot find a liquid level there: give it a "
                "radius."
            )
            return
    stretches = sorted(ranges)
    for (s0, e0), (s1, e1) in zip(stretches, stretches[1:]):
        if s1 < e0 - _JOINED:
            say(
                f"stretches of its geometry overlap from {s1:g} m to "
                f"{min(e0, e1):g} m: each height belongs to one stretch."
            )
            return
        if s1 > e0 + _JOINED:
            say(
                f"its geometry has a gap from {e0:g} m to {s1:g} m, which "
                "RocketPy would fill with a radius of its own: start each "
                "stretch where the one before ends."
            )
            return


def _timed_problems(
    name: str,
    value,
    refuse,
    tank: MotorTank,
    times: Optional[np.ndarray],
) -> None:
    """What is wrong with the timed field ``name``. A formula is read at
    ``times``, unless they are None (a flux time or a discretize that is
    refused, and nothing to read it over)."""
    if value is None:
        return
    words = name.replace("_", " ")
    if isinstance(value, Formula):
        if times is None:
            return
        try:
            function = timed_source(value, name)
            for time in times:
                function.value(float(time))
        except ValueError as error:
            # An ``ExpressionValueError`` (a time with no value), or a text
            # the spec let through and the evaluator does not take.
            said = str(error).rstrip(".")
            refuse(
                f"{_lowered(said)}. Change it so that it has a value "
                f"{_flux_words(tank)}.",
                name,
            )
        return
    if isinstance(value, (int, float)):
        if not math.isfinite(value):
            refuse(f"its {words} must be a finite number.", name)
        return
    if len(value) < 2:
        refuse(
            f"the table of its {words} needs at least two rows of time and "
            "value.",
            name,
        )
        return
    for number, row in enumerate(value, start=1):
        if not all(math.isfinite(v) for v in row):
            refuse(
                f"row {number} of the table of its {words} is not two "
                "finite numbers.",
                name,
            )
            return
    for number in range(2, len(value) + 1):
        before, time = value[number - 2][0], value[number - 1][0]
        if time <= before:
            refuse(
                f"the times of the table of its {words} must grow from row "
                f"to row: row {number} ({time:g} s) comes after {before:g} "
                "s.",
                name,
            )
            return


def _density_problems(fluid: str, density, refuse) -> None:
    field = f"{fluid}.density"
    if isinstance(density, Formula):
        # Read at the tank's state by ``_density_formula_problems``, once
        # the tank's own checks pass; the spec has checked its text.
        return
    if isinstance(density, (int, float)):
        if not (math.isfinite(density) and density > 0):
            refuse(
                f"the {fluid}'s density must be greater than zero (it is "
                f"{density:g} kg/m^3).",
                field,
            )
        return
    rows = density
    if len(rows) < 3:
        refuse(
            f"the {fluid}'s density table needs at least three rows of "
            "temperature, pressure and density, not all on one line of "
            "temperature and pressure.",
            field,
        )
        return
    for number, row in enumerate(rows, start=1):
        if not all(math.isfinite(v) for v in row):
            refuse(
                f"row {number} of the {fluid}'s density table is not three "
                "finite numbers.",
                field,
            )
            return
        if row[2] <= 0:
            refuse(
                f"row {number} of the {fluid}'s density table has a density "
                f"of {row[2]:g} kg/m^3: a density must be greater than "
                "zero.",
                field,
            )
            return
    seen: dict[tuple[float, float], int] = {}
    for number, (temperature, pressure, _) in enumerate(rows, start=1):
        key = (float(temperature), float(pressure))
        if key in seen:
            refuse(
                f"rows {seen[key]} and {number} of the {fluid}'s density "
                f"table are both at {temperature:g} K and {pressure:g} Pa: "
                "give each temperature and pressure once.",
                field,
            )
            return
        seen[key] = number
    if _on_one_line(np.array([(t, p) for t, p, _ in rows], dtype=float)):
        refuse(
            f"the rows of the {fluid}'s density table all lie on one line "
            "of temperature and pressure, so RocketPy cannot read a density "
            "between them. For a density against temperature alone, give "
            "the same rows again at a second pressure.",
            field,
        )


def _on_one_line(points: np.ndarray) -> bool:
    """Whether 2-D points lie on one line, each axis scaled to its range."""
    span = points.max(axis=0) - points.min(axis=0)
    if (span == 0).any():
        return True
    scaled = (points - points.min(axis=0)) / span
    centred = scaled - scaled.mean(axis=0)
    singular = np.linalg.svd(centred, compute_uv=False)
    return bool(singular[-1] <= 1e-9 * singular[0])


def tank_state(tank: MotorTank, times: np.ndarray):
    """The tank's temperature and pressure at ``times``, as its fields
    give them (RocketPy's defaults when it gives none): each a number, a
    table read linearly and held outside its rows, or a formula. At the
    ``discretize`` times over the flux time they are what RocketPy reads a
    density at. Raises ``ValueError`` where a formula has no value."""
    from rocketpy import Function

    def state(value, default, name):
        function = Function(
            default if value is None else timed_source(value, name),
            interpolation="linear",
            extrapolation="constant",
        )
        return np.asarray(function.get_value(times), dtype=float)

    return (
        state(tank.temperature, DEFAULT_TEMPERATURE, "temperature"),
        state(tank.pressure, DEFAULT_PRESSURE, "pressure"),
    )


def _density_formula_problems(tank: MotorTank, fluid: str, refuse) -> None:
    """A density formula read at the tank's temperature and pressure over
    its flux time: refused where it has no value, or a value that is not
    above zero."""
    field = f"{fluid}.density"
    times = formula_times(tank)
    try:
        temperatures, pressures = tank_state(tank, times)
        density = density_source(getattr(tank, fluid).density, fluid)
    except ValueError as error:
        # Said on the temperature or the pressure already, or a text the
        # spec let through and the evaluator does not take.
        refuse(f"{_lowered(str(error).rstrip('.'))}.", field)
        return
    for time, temperature, pressure in zip(times, temperatures, pressures):
        where = (
            f"at {temperature:g} K and {pressure:g} Pa, the tank's "
            f"temperature and pressure at {time:g} s"
        )
        try:
            value = density.value(float(temperature), float(pressure))
        except ExpressionValueError as error:
            refuse(
                f"{_lowered(density.name)} has no value {where}: "
                f"{error.reason}. Change it so that it has a value at the "
                f"tank's temperature and pressure {_flux_words(tank)}."
                f"{_default_state_words(tank)}",
                field,
            )
            return
        if not value > 0:
            refuse(
                f"{_lowered(density.name)} gives {value:g} kg/m^3 {where}: "
                "a density must be greater than zero. Change it so that it "
                "is above zero at the tank's temperature and pressure "
                f"{_flux_words(tank)}.{_default_state_words(tank)}",
                field,
            )
            return


@dataclass
class DensityPath:
    """A fluid's density as RocketPy computes it for a tank: at each of
    its times, the tank's temperature and pressure and the density there."""

    times: np.ndarray
    temperatures: np.ndarray
    pressures: np.ndarray
    densities: np.ndarray
    # The table's range: (lowest, highest) temperature and pressure.
    temperature_range: tuple[float, float]
    pressure_range: tuple[float, float]
    # Why RocketPy could not compute it, if it could not.
    failure: Optional[str] = None


def density_path(tank: MotorTank, fluid: str) -> Optional[DensityPath]:
    """The density of ``fluid`` ("liquid" or "gas") of ``tank`` as RocketPy
    computes it, when that fluid's density is a table; None when it is a
    number or a formula (which has no table's range, and is read by
    ``_density_formula_problems``). Assumes the tank's own checks passed.

    It is worked out as RocketPy's ``Tank`` does: the temperature and the
    pressure as ``Function``s sampled over the flux time, given to
    ``Fluid.get_time_variable_density``."""
    from rocketpy import Function

    density = getattr(tank, fluid).density
    if isinstance(density, (int, float, Formula)):
        return None
    rows = np.array(density, dtype=float)
    path = DensityPath(
        times=np.array([]),
        temperatures=np.array([]),
        pressures=np.array([]),
        densities=np.array([]),
        temperature_range=(float(rows[:, 0].min()), float(rows[:, 0].max())),
        pressure_range=(float(rows[:, 1].min()), float(rows[:, 1].max())),
    )

    def state(value, default):
        function = Function(
            default if value is None else value,
            interpolation="linear",
            extrapolation="constant",
        )
        return function.set_discrete(*tank.flux_time, tank.discretize)

    try:
        temperature = state(
            timed_source(tank.temperature, "temperature"),
            DEFAULT_TEMPERATURE,
        )
        pressure = state(
            timed_source(tank.pressure, "pressure"), DEFAULT_PRESSURE
        )
        fluid_ = rocketpy_fluid(fluid, density, fluid)
        with np.errstate(all="ignore"):
            over_time = fluid_.get_time_variable_density(temperature, pressure)
            times = np.asarray(over_time.x_array, dtype=float)
            path.times = times
            path.temperatures = np.asarray(
                temperature.get_value(times), dtype=float
            )
            path.pressures = np.asarray(pressure.get_value(times), dtype=float)
            path.densities = np.asarray(over_time.y_array, dtype=float)
    except Exception as error:  # noqa: BLE001 - said as a problem
        path.failure = " ".join(str(error).split()) or type(error).__name__
    return path


def _path_problems(fluid: str, path: DensityPath, refuse) -> None:
    field = f"{fluid}.density"
    if path.failure is not None:
        refuse(
            f"RocketPy cannot read the {fluid}'s density table "
            f"({path.failure.rstrip('.')}).",
            field,
        )
        return
    densities = path.densities
    bad = np.flatnonzero(~np.isfinite(densities))
    if bad.size:
        k = bad[0]
        refuse(
            f"the {fluid}'s density table gives no density at "
            f"{path.temperatures[k]:g} K and {path.pressures[k]:g} Pa, "
            f"where the tank is at {path.times[k]:g} s: RocketPy reads rows "
            "that are not a full grid only inside the triangles they form. "
            "Add rows around that temperature and pressure, or give every "
            "temperature at every pressure.",
            field,
        )
        return
    low = np.flatnonzero(densities <= 0)
    if low.size:
        k = low[0]
        refuse(
            f"the {fluid}'s density table extrapolates to "
            f"{densities[k]:g} kg/m^3 at {path.temperatures[k]:g} K and "
            f"{path.pressures[k]:g} Pa, where the tank is at "
            f"{path.times[k]:g} s: extend the table to cover the tank's "
            "temperature and pressure.",
            field,
        )


# ---- what is said ----


def tank_warnings(tank: MotorTank, index: int, built=None) -> list[Problem]:
    """Warnings about ``tank`` (at ``index``), which RocketPy builds but not
    as a person may expect, each on its field. ``built`` is RocketPy's tank
    built from it, for what can only be seen there."""
    label = tank_label(index)
    found: list[Problem] = []

    def warn(message: str, field: str) -> None:
        found.append(
            problem(
                "motor",
                f"{label}: {message}",
                field=f"tanks.{index}.{field}",
                severity="warning",
            )
        )

    start, end = (float(t) for t in tank.flux_time)
    names = ("temperature", "pressure") + TANK_ARGUMENTS_BY_KIND[
        tank.tank_kind
    ]
    for name in names:
        value = getattr(tank, name)
        # A formula has a value over the whole flux time: only a table can
        # leave part of it uncovered.
        if isinstance(value, list) and len(value) >= 2:
            message = _coverage(name, value, start, end)
            if message:
                warn(message, name)

    tables = [
        fluid
        for fluid in ("liquid", "gas")
        if isinstance(getattr(tank, fluid).density, list)
    ]
    formulas = [
        fluid
        for fluid in ("liquid", "gas")
        if isinstance(getattr(tank, fluid).density, Formula)
    ]
    for name, variable, default, unit in (
        ("temperature", "T", DEFAULT_TEMPERATURE, "K"),
        ("pressure", "p", DEFAULT_PRESSURE, "Pa"),
    ):
        if getattr(tank, name) is not None:
            continue
        if tables:
            whose = " and the ".join(tables)
            warn(
                f"the density of the {whose} is a table of temperature "
                f"and pressure, but the tank gives no {name}: RocketPy "
                f"reads it at {default:g} {unit}.",
                name,
            )
        # A formula that does not use the tank's state needs none.
        using = [
            fluid
            for fluid in formulas
            if variable
            in used_variables(
                getattr(tank, fluid).density.expression, OF_STATE
            )
        ]
        if using:
            whose = " and the ".join(using)
            warn(
                f"the density of the {whose} is an expression of the "
                f"{name} ({variable}), but the tank gives no {name}: "
                f"RocketPy reads it at {default:g} {unit}.",
                name,
            )
    for fluid in tables:
        path = density_path(tank, fluid)
        if path is None or path.failure is not None or not path.times.size:
            continue
        message = _outside(fluid, path)
        if message:
            warn(message, f"{fluid}.density")

    if built is not None and tank.tank_shape is TankShapes.PROFILE:
        message = _profile_volume(tank, built)
        if message:
            warn(message, "profile")
    if built is not None and tank.tank_shape is None and tank.geometry:
        message = _geometry_volume(tank, built)
        if message:
            warn(message, "geometry")
    return found


def _coverage(name: str, rows, start: float, end: float) -> Optional[str]:
    """What RocketPy does with a table of time that does not cover the flux
    time, or goes past it."""
    first, last = float(rows[0][0]), float(rows[-1][0])
    said = []
    if name in FLOW_FIELDS:
        sides = []
        if first > start:
            sides.append(f"before {first:g} s")
        if last < end:
            sides.append(f"after {last:g} s")
        if sides:
            said.append(f"RocketPy takes no flow {' and '.join(sides)}")
    elif first > start and last < end:
        said.append(
            f"RocketPy holds its first value before {first:g} s and its "
            f"last after {last:g} s"
        )
    elif first > start:
        said.append(f"RocketPy holds its first value before {first:g} s")
    elif last < end:
        said.append(f"RocketPy holds its last value after {last:g} s")
    unused = []
    if first < start:
        unused.append(f"before {start:g} s")
    if last > end:
        unused.append(f"after {end:g} s")
    if unused:
        said.append(f"its rows {' and '.join(unused)} are not used")
    if not said:
        return None
    return (
        f"the table of its {name.replace('_', ' ')} runs from {first:g} s "
        f"to {last:g} s, and its flux time from {start:g} s to {end:g} s: "
        + ", and ".join(said)
        + "."
    )


def _outside(fluid: str, path: DensityPath) -> Optional[str]:
    """The tank's state leaving the range of the fluid's density table."""
    (t_low, t_high), (p_low, p_high) = (
        path.temperature_range,
        path.pressure_range,
    )
    outside = (
        (path.temperatures < t_low)
        | (path.temperatures > t_high)
        | (path.pressures < p_low)
        | (path.pressures > p_high)
    )
    found = np.flatnonzero(outside)
    if not found.size:
        return None
    k = found[0]
    return (
        f"the tank's temperature and pressure leave the {fluid}'s density "
        f"table, which covers {t_low:g} K to {t_high:g} K and {p_low:g} Pa "
        f"to {p_high:g} Pa: at {path.times[k]:g} s the tank is at "
        f"{path.temperatures[k]:g} K and {path.pressures[k]:g} Pa, where "
        f"RocketPy extrapolates a density of {path.densities[k]:g} kg/m^3. "
        "Extend the table to cover the tank's temperature and pressure."
    )


def _off(built, described: float) -> Optional[tuple[float, float]]:
    """RocketPy's volume of the tank and how far off ``described`` it is,
    when that is more than one percent."""
    try:
        computed = float(built.geometry.total_volume)
    except Exception:  # noqa: BLE001 - nothing to compare
        return None
    if not (math.isfinite(computed) and described > 0):
        return None
    off = computed / described - 1
    return (computed, off) if abs(off) > 0.01 else None


def _geometry_volume(tank: MotorTank, built) -> Optional[str]:
    """RocketPy's volume of a geometry of stretches against theirs."""
    described = sum(
        math.pi * radius * radius * (end - start)
        for (start, end), radius in tank.geometry
    )
    found = _off(built, described)
    if found is None:
        return None
    computed, off = found
    return (
        f"RocketPy reads its radius by a smooth curve through "
        f"{RADIUS_SAMPLES} points a stretch, which overshoots where the "
        "radius jumps from one stretch to the next, so the tank it computes "
        f"holds {computed:.4g} m^3 where the stretches describe "
        f"{described:.4g} m^3 ({off:+.1%}). Make short stretches longer, or "
        "the jumps between stretches smaller."
    )


def _profile_volume(tank: MotorTank, built) -> Optional[str]:
    """RocketPy's volume of a profile against the volume of its rows."""
    described = profile_volume(tank.profile)
    found = _off(built, described)
    if found is None:
        return None
    computed, off = found
    span = tank.profile[-1][0] - tank.profile[0][0]
    step = span / (RADIUS_SAMPLES - 1)
    return (
        f"RocketPy reads the profile at {RADIUS_SAMPLES} evenly spaced "
        f"heights, {step:.3g} m apart, so the tank it computes holds "
        f"{computed:.4g} m^3 where the rows describe {described:.4g} m^3 "
        f"({off:+.1%}): a detail shorter than that spacing is lost. Smooth "
        "the profile, or make its details longer."
    )
