"""The motor spec as the code that builds the motor
``engine.builders.motor`` builds, with its tanks
(``engine.builders.tanks``).

A thrust, a tank's quantity or a fluid's density given as an expression
is written as the Python function the expression computes; a profile's
radius as the function the engine hands RocketPy, read linearly between
the rows.
"""

from __future__ import annotations

from engine.builders.expressions import OF_STATE, OF_TIME
from engine.builders.motor import ARGUMENTS_BY_KIND
from engine.builders.tanks import (
    TANK_ARGUMENTS_BY_KIND,
    _joined,
)
from engine.models.sub.tanks import Formula, MotorTank, TankShapes
from engine.script.environment import rows
from engine.script.expressions import expression_function
from engine.script.writer import (
    Call,
    Cell,
    Raw,
    comment,
    given,
    keywords,
    statement,
    uses_math,
)
from engine.specs.common import code_name
from engine.specs.motor import (
    MotorSpec,
    ThrustFromExpression,
    ThrustFromFile,
    ThrustFromThrustCurve,
)

_CLASSES = {
    "SOLID": "SolidMotor",
    "HYBRID": "HybridMotor",
    "LIQUID": "LiquidMotor",
    "GENERIC": "GenericMotor",
}
_TANK_CLASSES = {
    "LEVEL": "LevelBasedTank",
    "MASS": "MassBasedTank",
    "MASS_FLOW": "MassFlowRateBasedTank",
    "ULLAGE": "UllageBasedTank",
}


def write_motor(spec: MotorSpec, cell: Cell) -> None:
    """Add to ``cell`` the code of ``spec``'s motor, as ``motor``, and of
    its tanks."""
    import rocketpy

    name = _CLASSES[spec.motor_kind]
    cell.imports.add("rocketpy", name)
    values = {
        argument: getattr(spec, argument)
        for argument in ARGUMENTS_BY_KIND[spec.motor_kind]
        if getattr(spec, argument) is not None
    }
    said = None
    if isinstance(spec.thrust_from, ThrustFromExpression):
        thrust = cell.names.fresh("thrust")
        _function(cell, thrust, spec.thrust_from.text, OF_TIME)
        values["thrust_source"] = Raw(thrust)
    else:
        values["thrust_source"] = rows(spec.thrust_source)
        said = _thrust_said(spec)
    call = Call(
        name,
        [],
        keywords(
            getattr(rocketpy, name),
            values,
            keep=given(spec, "coordinate_system_orientation"),
        ),
    )
    if uses_math(call):
        cell.imports.module("math")
    written = statement(call, "motor")
    if said:
        cell.add(comment(said), written)
    else:
        cell.add(written)

    if spec.motor_kind in ("LIQUID", "HYBRID"):
        for index, tank in enumerate(spec.tanks):
            _tank(tank, index, cell)


def _thrust_said(spec: MotorSpec):
    source = spec.thrust_from
    if isinstance(source, ThrustFromFile):
        return (
            f"Thrust curve read from {source.name}: (time in s, thrust in N)"
        )
    if isinstance(source, ThrustFromThrustCurve):
        return (
            f"The {source.designation} thrust curve from ThrustCurve.org: "
            "(time in s, thrust in N)"
        )
    return None


def _function(cell: Cell, name: str, text: str, variables) -> None:
    source, uses = expression_function(name, text, variables)
    if uses:
        cell.imports.module("math")
    cell.define(source)


def _tank(tank: MotorTank, index: int, cell: Cell) -> None:
    """A tank, as the variable named after it, added to ``motor`` at its
    position."""
    import rocketpy

    base = code_name(tank.name) if tank.name else f"tank_{index + 1}"
    variable = cell.names.fresh(base)
    name = _TANK_CLASSES[tank.tank_kind.value]
    cell.imports.add("rocketpy", name, "Fluid")

    def timed(field: str):
        value = getattr(tank, field)
        if isinstance(value, Formula):
            function = cell.names.fresh(f"{variable}_{field}")
            _function(cell, function, value.expression, OF_TIME)
            return Raw(function)
        return rows(value)

    def fluid(which: str) -> Call:
        given = getattr(tank, which)
        density = given.density
        if isinstance(density, Formula):
            function = cell.names.fresh(f"{variable}_{which}_density")
            _function(cell, function, density.expression, OF_STATE)
            density = Raw(function)
        else:
            density = rows(density)
        return Call("Fluid", [], [("name", given.name), ("density", density)])

    values = {
        "name": tank.name,
        "geometry": _geometry(tank, variable, cell),
        "flux_time": tuple(tank.flux_time),
        "gas": fluid("gas"),
        "liquid": fluid("liquid"),
        "discretize": tank.discretize,
    }
    for field in TANK_ARGUMENTS_BY_KIND[tank.tank_kind]:
        values[field] = timed(field)
    for field in ("temperature", "pressure"):
        if getattr(tank, field) is not None:
            values[field] = timed(field)
    call = Call(
        name, [], keywords(getattr(rocketpy, name), values, given(tank))
    )
    if uses_math(call):
        cell.imports.module("math")
    cell.add(
        statement(call, variable),
        statement(
            Call(
                "motor.add_tank",
                [Raw(variable)],
                [("position", tank.position)],
            )
        ),
    )


def _geometry(tank: MotorTank, variable: str, cell: Cell) -> Call:
    """The tank's shape as the RocketPy geometry the engine gives it."""
    import rocketpy

    shape = tank.tank_shape
    if shape is TankShapes.CYLINDER:
        cell.imports.add("rocketpy", "CylindricalTank")
        values = {
            "radius": tank.radius,
            "height": tank.height,
            "spherical_caps": tank.spherical_caps,
        }
        return Call(
            "CylindricalTank",
            [],
            keywords(rocketpy.CylindricalTank, values, given(tank)),
        )
    if shape is TankShapes.SPHERE:
        cell.imports.add("rocketpy", "SphericalTank")
        return Call("SphericalTank", [], [("radius", tank.radius)])
    cell.imports.add("rocketpy", "TankGeometry")
    if shape is TankShapes.PROFILE:
        heights = [float(h) for h, _ in tank.profile]
        radii = [float(r) for _, r in tank.profile]
        heights_name = cell.names.fresh(f"{variable}_heights")
        radii_name = cell.names.fresh(f"{variable}_radii")
        radius_name = cell.names.fresh(f"{variable}_radius")
        cell.imports.module("numpy")
        cell.add(
            comment(
                f"The radius of {tank.name or 'the tank'} in m against the "
                "height in m, read linearly between the rows"
            ),
            statement(heights, heights_name),
            statement(radii, radii_name),
        )
        cell.define(
            f"def {radius_name}(h):\n"
            f"    return np.interp(h, {heights_name}, {radii_name})"
        )
        stretches = {(heights[0], heights[-1]): Raw(radius_name)}
    else:
        stretches = dict(_joined(tank.geometry))
    return Call("TankGeometry", [], [("geometry_dict", stretches)])
