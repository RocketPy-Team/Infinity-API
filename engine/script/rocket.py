"""The rocket spec as the code that builds the ``Rocket``
``engine.builders.rocket`` builds: the rocket, its motor at its position,
each part in the order of the list, then the eccentricities and the model
of the whole rocket.

When the case carries the user's code, each part is kept in ``parts`` by
its code name, as the code finds it during the flight; the code itself is
pasted where the part that runs it is built.
"""

from __future__ import annotations

from typing import Optional

from engine.builders.expressions import (
    OF_MACH,
    coefficient_function,
    coefficient_lead,
    coefficient_variables,
)
from engine.script.code import Piece, pasted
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
from engine.specs.common import BuildError, code_name, problem
from engine.specs.rocket import (
    CoefficientExpression,
    CoefficientTable,
    DragExpression,
    RocketSpec,
)

_ADD_FIN_SET = {
    "trapezoidal": "add_trapezoidal_fins",
    "elliptical": "add_elliptical_fins",
    "free_form": "add_free_form_fins",
}
_FIN_CLASS = {
    "trapezoidal": "TrapezoidalFin",
    "elliptical": "EllipticalFin",
    "free_form": "FreeFormFin",
}
_SENSOR_CLASSES = {
    "barometer": "Barometer",
    "accelerometer": "Accelerometer",
    "gyroscope": "Gyroscope",
    "gnss": "GnssReceiver",
}


# ---- the user's code ----


def rocket_pieces(spec: RocketSpec) -> list[Piece]:
    """The pieces of code of the rocket's parts, in the order they are
    pasted: for each part in order, a controller's conditions before its
    own code."""
    pieces: list[Piece] = []
    for part in spec.parts:
        found = _part_pieces(part)
        pieces.extend(found.values())
    return pieces


def _part_pieces(part) -> dict[str, Piece]:
    """A part's pieces of code by what they are: "code", "enable_on",
    "disable_on"."""

    def piece(code: str, wanted: dict, field="code", label=None) -> Piece:
        return Piece(
            "rocket", part.id, field, label or part.name, code, wanted
        )

    found: dict[str, Piece] = {}
    match part.kind:
        case "parachute" if part.trigger.kind == "code":
            found["code"] = piece(part.trigger.code, {"trigger": True})
        case "thrust_effector":
            found["code"] = piece(part.code, {"thrust_and_nozzle": True})
        case "force_effector":
            found["code"] = piece(part.code, {"force_and_moment": True})
        case "controller" if part.controller_kind == "sampled":
            for which in ("enable_on", "disable_on"):
                when = getattr(part, which)
                if when.kind == "code":
                    found[which] = piece(
                        when.code,
                        {"condition": True},
                        which,
                        f"{part.name}, {which.replace('_', ' ')}",
                    )
            found["code"] = piece(part.code, {"controller": True})
        case "controller":
            found["code"] = piece(
                part.code,
                {
                    "law": not part.states,
                    "state_derivative": bool(part.states),
                },
            )
    return found


# ---- the rocket ----


class _Writer:
    def __init__(self, spec: RocketSpec, cell: Cell, with_code: bool):
        self.spec = spec
        self.cell = cell
        self.with_code = with_code
        self.fin_sets = {p.id: p for p in spec.parts if p.kind == "fins"}

    def use(self, *names: str) -> None:
        self.cell.imports.add("rocketpy", *names)

    def add(self, *statements: str) -> None:
        self.cell.add(*statements)

    def expression(self, name: str, text: str, variables) -> Raw:
        function = self.cell.names.fresh(name)
        source, uses = expression_function(function, text, variables)
        if uses:
            self.cell.imports.module("math")
        self.cell.define(source)
        return Raw(function)

    def call(self, function: str, values: dict, **options) -> Call:
        """A call of ``function`` (a RocketPy class, or a method of
        ``rocket``) with the keyword arguments of ``values``, those equal
        to RocketPy's defaults left out."""
        import rocketpy

        if function.startswith("rocket."):
            target = getattr(rocketpy.Rocket, function.split(".", 1)[1])
        else:
            target = getattr(rocketpy, function)
        call = Call(
            function,
            options.get("positional", []),
            keywords(target, values, keep=options.get("keep", ())),
        )
        if uses_math(call):
            self.cell.imports.module("math")
        return call

    # The names a built part goes by: in ``parts`` with the user's code,
    # else a variable of its own when one is needed.

    def bound(self, part, value, *more_names: str) -> tuple[str, str]:
        """``value`` bound to the part's names: the statement, and how
        later code reaches it."""
        if self.with_code:
            keys = [code_name(part.name), *more_names]
            plain = [k for k in keys if k.isidentifier() and not _kw(k)]
            odd = [k for k in keys if k not in plain]
            if not odd:
                targets = " = ".join(f"parts.{k}" for k in plain)
                return statement(value, targets), f"parts.{plain[0]}"
            variable = self.cell.names.fresh(code_name(part.name))
            lines = [statement(value, variable)]
            lines += [f"parts.{k} = {variable}" for k in plain]
            lines += [f'setattr(parts, "{k}", {variable})' for k in odd]
            return "\n".join(lines), variable
        variable = self.cell.names.fresh(code_name(part.name))
        return statement(value, variable), variable

    def kept(self, part, value) -> str:
        """``value``, a call that adds the part, kept in ``parts`` with
        the user's code, else made alone."""
        if self.with_code:
            return self.bound(part, value)[0]
        return statement(value)

    def write(self) -> None:
        spec = self.spec
        self.use("Rocket")
        values = {
            "radius": spec.radius,
            "mass": spec.mass,
            "inertia": tuple(spec.inertia),
            "power_off_drag": self.drag(spec.power_off_drag, "power_off"),
            "power_on_drag": self.drag(spec.power_on_drag, "power_on"),
            "center_of_mass_without_motor": (
                spec.center_of_mass_without_motor
            ),
            "coordinate_system_orientation": (
                spec.coordinate_system_orientation
            ),
            "length": spec.length,
        }
        rocket = self.call(
            "Rocket",
            values,
            keep=given(spec, "coordinate_system_orientation"),
        )
        self.add(
            statement(rocket, "rocket"),
            statement(
                Call(
                    "rocket.add_motor",
                    [Raw("motor")],
                    [("position", spec.motor_position)],
                )
            ),
        )
        if self.with_code:
            self.cell.imports.add("types", "SimpleNamespace")
            self.add("parts = SimpleNamespace()")

        turned = {p.fins for p in spec.parts if p.kind == "control_fins"}
        for part in spec.parts:
            if part.id in turned:
                continue  # built by the control fins that turn it
            self.part(part)
        self.eccentricity()
        self.aerodynamics()

    def drag(self, drag, which: str):
        if isinstance(drag, DragExpression):
            return self.expression(f"{which}_drag", drag.expression, OF_MACH)
        return rows(drag.points)

    def part(self, part) -> None:
        match part.kind:
            case "nose":
                self.nose(part)
            case "fins":
                self.fins(part)
            case "tail":
                self.tail(part)
            case "rail_buttons":
                self.rail_buttons(part)
            case "generic_surface":
                self.generic_surface(part)
            case "parachute":
                self.parachute(part)
            case "air_brakes":
                self.air_brakes(part)
            case "control_fins":
                self.control_fins(part, self.fin_sets[part.fins])
            case "thrust_effector":
                self.thrust_effector(part)
            case "force_effector":
                self.force_effector(part)
            case "sensor":
                self.sensor(part)
            case "controller" if part.controller_kind == "sampled":
                self.sampled_controller(part)
            case "controller":
                self.continuous_controller(part)

    # Aerodynamic parts

    def nose(self, part) -> None:
        values = {
            "length": part.length,
            "kind": part.shape,
            "position": part.position,
            "bluffness": part.bluffness,
            "power": part.power,
            "name": part.name,
            "base_radius": part.base_radius,
        }
        self.add(
            self.kept(
                part,
                self.call(
                    "rocket.add_nose", values, keep=given(part, shape="kind")
                ),
            )
        )

    def fins(self, part) -> None:
        if part.one_by_one:
            fins = tuple(self.single_fins(part))
            statement_, reached = self.bound(part, fins)
            self.add(
                statement_,
                statement(
                    Call(
                        "rocket.add_surfaces",
                        [Raw(f"list({reached})")],
                        [("positions", part.position)],
                    )
                ),
            )
            return
        values = {
            "n": part.n,
            "position": part.position,
            "cant_angle": part.cant_angle,
            "radius": part.radius,
            "airfoil": _airfoil(part.airfoil),
            "name": part.name,
            **_fin_shape(part),
        }
        method = f"rocket.{_ADD_FIN_SET[part.fins_kind]}"
        self.add(self.kept(part, self.call(method, values, keep=given(part))))

    def single_fins(self, fins) -> list[Call]:
        """The single fins of a set built one by one, each at its angular
        position with its cant angle."""
        name = _FIN_CLASS[fins.fins_kind]
        self.use(name)
        radius = Raw("rocket.radius") if fins.radius is None else fins.radius
        around = fins.fins_around()
        kept = given(
            fins,
            angular_positions="angular_position",
            cant_angles="cant_angle",
            radius="rocket_radius",
            radii="rocket_radius",
        )
        built = []
        for i, (angular_position, cant_angle) in enumerate(around):
            values = {
                "angular_position": angular_position,
                "rocket_radius": (
                    fins.radii[i]
                    if fins.radii and fins.radii[i] is not None
                    else radius
                ),
                "cant_angle": cant_angle,
                "airfoil": _airfoil(fins.airfoil),
                "name": (
                    fins.name if len(around) == 1 else f"{fins.name} {i + 1}"
                ),
                **_fin_shape(fins),
            }
            built.append(self.call(name, values, keep=kept))
        return built

    def tail(self, part) -> None:
        values = {
            "top_radius": part.top_radius,
            "bottom_radius": part.bottom_radius,
            "length": part.length,
            "position": part.position,
            "radius": part.radius,
            "name": part.name,
        }
        self.add(
            self.kept(
                part, self.call("rocket.add_tail", values, keep=given(part))
            )
        )

    def rail_buttons(self, part) -> None:
        values = {
            "upper_button_position": part.upper_button_position,
            "lower_button_position": part.lower_button_position,
            "angular_position": part.angular_position,
            "radius": part.radius,
        }
        call = self.call("rocket.set_rail_buttons", values, keep=given(part))
        self.add(self.kept(part, call))

    def generic_surface(self, part) -> None:
        variable = code_name(part.name)
        coefficients = self.coefficients(
            part.coefficients, part.controls, variable, part.id
        )
        name = "LinearGenericSurface" if part.linear else "GenericSurface"
        self.use(name)
        values = {
            "reference_area": part.reference_area,
            "reference_length": part.reference_length,
            "coefficients": coefficients,
            **_table_settings(part.coefficients),
            "reynolds_length": part.reynolds_length,
            "center_of_pressure": tuple(part.center_of_pressure),
            "name": part.name,
            "active_during": part.active_during,
            "active": part.active,
            **_controls(part),
        }
        if part.linear:
            values["axisymmetric"] = part.axisymmetric
        call = self.call(name, values, keep=given(part))
        made, reached = self.bound(part, call)
        self.add(made, self.added(reached, part.position))

    def added(self, reached: str, position) -> str:
        return statement(
            Call(
                "rocket.add_surfaces",
                [Raw(reached)],
                [("positions", _position(position))],
            )
        )

    def coefficients(
        self, coefficients: dict, controls, variable: str, part
    ) -> dict:
        """A constant as it is; a table as RocketPy's pair of its points
        and the names of their variables; an expression as the function
        of the variables it uses, or its number when it uses none."""
        written = {}
        for name, value in coefficients.items():
            if isinstance(value, CoefficientTable):
                written[name] = (rows(value.points), list(value.variables))
            elif isinstance(value, CoefficientExpression):
                written[name] = self.coefficient(
                    value.expression, controls, name, variable, part
                )
            else:
                written[name] = value
        return written

    def coefficient(self, text, controls, name, variable, part):
        lead = coefficient_lead(name)
        used = coefficient_variables(text, controls)
        if used:
            return self.expression(f"{variable}_{name}", text, used)
        try:
            return coefficient_function(text, controls, lead).value()
        except ValueError as error:
            field = "coefficients" if part else "aerodynamics.coefficients"
            raise BuildError(
                [
                    problem(
                        "rocket",
                        str(error),
                        part=part,
                        field=f"{field}.{name}",
                    )
                ]
            ) from error

    def air_brakes(self, part) -> None:
        self.use("AirBrakes")
        values = {
            "drag_coefficient_curve": rows(part.drag_coefficient_curve.points),
            "reference_area": (
                Raw("rocket.area")
                if part.reference_area is None
                else part.reference_area
            ),
            "clamp": part.clamp,
            "override_rocket_drag": part.override_rocket_drag,
            "initial_deployment_level": part.initial_deployment_level,
            "name": part.name,
            "active_during": part.active_during,
            "active": part.active,
        }
        made, reached = self.bound(
            part, self.call("AirBrakes", values, keep=given(part))
        )
        self.add(made, self.added(reached, part.position))

    def control_fins(self, part, fins) -> None:
        """``ControlFins`` from the fin set ``fins``, added at the set's
        position."""
        self.use("ControlFins")
        lines = []
        if fins.one_by_one:
            turned, n = list(self.single_fins(fins)), None
        else:
            name = _FIN_CLASS[fins.fins_kind]
            self.use(name)
            values = {
                "angular_position": 0,
                "rocket_radius": (
                    Raw("rocket.radius")
                    if fins.radius is None
                    else fins.radius
                ),
                "cant_angle": fins.cant_angle,
                "airfoil": _airfoil(fins.airfoil),
                "name": fins.name,
                **_fin_shape(fins),
            }
            fin = self.cell.names.fresh(f"{code_name(fins.name)}_fin")
            kept = given(fins, radius="rocket_radius")
            call = self.call(name, values, keep=kept)
            lines.append(statement(call, fin))
            turned, n = Raw(fin), fins.n
        values = {
            "n": n,
            "hinge_position": part.hinge_position,
            "deflection_limits": (
                None
                if part.deflection_limits is None
                else tuple(part.deflection_limits)
            ),
            "name": part.name,
            "active_during": part.active_during,
            "active": part.active,
        }
        call = self.call(
            "ControlFins", values, positional=[turned], keep=given(part)
        )
        made, reached = self.bound(part, call, code_name(fins.name))
        lines.append(made)
        lines.append(self.added(reached, fins.position))
        self.add(*lines)

    # Parachutes, effectors, sensors and controllers

    def paste(self, piece: Piece) -> None:
        self.cell.define(comment(piece.label) + "\n" + pasted(piece))

    def parachute(self, part) -> None:
        match part.trigger.kind:
            case "code":
                self.paste(_part_pieces(part)["code"])
                trigger = Raw("trigger")
            case "height":
                trigger = part.trigger.height
            case _:
                trigger = "apogee"
        values = {
            "name": part.name,
            "cd_s": part.cd_s,
            "trigger": trigger,
            "sampling_rate": part.sampling_rate,
            "lag": part.lag,
            "noise": tuple(part.noise),
            "radius": part.radius,
            "height": part.height,
            "porosity": part.porosity,
            "drag_coefficient": part.drag_coefficient,
        }
        call = self.call("rocket.add_parachute", values, keep=given(part))
        self.add(self.kept(part, call))

    def thrust_effector(self, part) -> None:
        self.use("ThrustEffector")
        self.paste(_part_pieces(part)["code"])
        values = {
            "thrust_and_nozzle": Raw("thrust_and_nozzle"),
            "name": part.name,
            **_controls(part),
        }
        made, reached = self.bound(
            part, self.call("ThrustEffector", values, keep=given(part))
        )
        self.add(
            made,
            statement(Call("rocket.add_effector", [Raw(reached)], [])),
        )

    def force_effector(self, part) -> None:
        self.use("ForceEffector")
        self.paste(_part_pieces(part)["code"])
        values = {
            "force_and_moment": Raw("force_and_moment"),
            "name": part.name,
            **_controls(part),
        }
        made, reached = self.bound(
            part, self.call("ForceEffector", values, keep=given(part))
        )
        placed = {
            "position": _position(part.position),
            "angular_position": part.angular_position,
            "radius": part.radius,
        }
        self.add(
            made,
            statement(
                self.call(
                    "rocket.add_effector",
                    placed,
                    positional=[Raw(reached)],
                    keep=given(part),
                )
            ),
        )

    def sensor(self, part) -> None:
        name = _SENSOR_CLASSES[part.sensor_kind]
        self.use(name)
        settings = {
            key: _tuples(getattr(part.settings, key))
            for key in type(part.settings).model_fields
        }
        if "measurement_range" in settings:
            if settings["measurement_range"] is None:
                settings["measurement_range"] = float("inf")
        values = {
            "sampling_rate": part.sampling_rate,
            "name": part.name,
            **settings,
        }
        kept = given(part) + given(part.settings)
        call = self.call(name, values, keep=kept)
        made, reached = self.bound(part, call)
        self.add(
            made,
            statement(
                Call(
                    "rocket.add_sensor",
                    [Raw(reached)],
                    [("position", _position(part.position))],
                )
            ),
        )

    def sampled_controller(self, part) -> None:
        self.use("Controller")
        pieces = _part_pieces(part)
        whens = {}
        for which in ("enable_on", "disable_on"):
            when = getattr(part, which)
            if when.kind == "code":
                self.paste(pieces[which])
                alias = self.cell.names.fresh(
                    f"{code_name(part.name)}_{which}"
                )
                self.add(f"{alias} = condition")
                whens[which] = Raw(alias)
            else:
                whens[which] = _when(when)
        self.paste(pieces["code"])
        values = {
            "controller_function": Raw("controller"),
            "sampling_rate": part.sampling_rate,
            "memory": dict(part.memory),
            "outputs": list(part.outputs) or None,
            "name": part.name,
            "enabled": part.enabled,
            "enable_on": whens["enable_on"],
            "disable_on": whens["disable_on"],
            "time_overshootable": part.time_overshootable,
        }
        made, reached = self.bound(
            part, self.call("Controller", values, keep=given(part))
        )
        self.add(
            made,
            statement(Call("rocket.add_controller", [Raw(reached)], [])),
        )

    def continuous_controller(self, part) -> None:
        self.use("ContinuousController")
        piece = _part_pieces(part)["code"]
        self.paste(piece)
        values = {
            "law": Raw("law") if piece.has("law") else None,
            "states": tuple(part.states) or None,
            "state_derivative": (
                Raw("state_derivative")
                if piece.has("state_derivative")
                else None
            ),
            "name": part.name,
        }
        made, reached = self.bound(
            part, self.call("ContinuousController", values, keep=given(part))
        )
        self.add(
            made,
            statement(Call("rocket.add_controller", [Raw(reached)], [])),
        )

    # The whole rocket, after its parts

    def eccentricity(self) -> None:
        eccentricity = self.spec.eccentricity
        if eccentricity is None:
            return
        lines = []
        for which in ("cm", "cp", "thrust"):
            offset = getattr(eccentricity, which)
            if offset is not None:
                x, y = offset
                lines.append(
                    statement(
                        Call(
                            f"rocket.add_{which}_eccentricity",
                            [],
                            [("x", x), ("y", y)],
                        )
                    )
                )
        if lines:
            self.add(*lines)

    def aerodynamics(self) -> None:
        """A model of the whole rocket, referenced to its cross section
        and diameter."""
        aerodynamics = self.spec.aerodynamics
        if aerodynamics.kind != "coefficients":
            return
        variable = self.cell.names.fresh("full_body_aerodynamics")
        coefficients = self.coefficients(
            aerodynamics.coefficients, (), "full_body", None
        )
        name = (
            "LinearGenericSurface" if aerodynamics.linear else "GenericSurface"
        )
        self.use(name)
        values = {
            "reference_area": Raw("rocket.area"),
            "reference_length": Raw("2 * rocket.radius"),
            "coefficients": coefficients,
            **_table_settings(aerodynamics.coefficients),
            "reynolds_length": aerodynamics.reynolds_length,
            "name": "Full body aerodynamics",
        }
        if aerodynamics.linear:
            values["axisymmetric"] = aerodynamics.axisymmetric
        kept = given(aerodynamics)
        added = {
            "position": aerodynamics.position,
            "overwrite": aerodynamics.overwrite,
        }
        self.add(
            statement(self.call(name, values, keep=kept), variable),
            statement(
                self.call(
                    "rocket.add_full_body_aerodynamics",
                    added,
                    keep=kept,
                    positional=[Raw(variable)],
                )
            ),
        )


def write_rocket(spec: RocketSpec, cell: Cell, with_code: bool) -> None:
    """Add to ``cell`` the code of ``spec``'s rocket, as ``rocket``, with
    the motor ``motor`` at its position. With ``with_code``, each part is
    kept in ``parts`` by its code name."""
    _Writer(spec, cell, with_code).write()


# ---- spec values as RocketPy takes them ----


def _kw(name: str) -> bool:
    import keyword

    return keyword.iskeyword(name)


def _position(position):
    if isinstance(position, (list, tuple)):
        return tuple(position)
    return position


def _tuples(value):
    """A setting as the spec holds it: a point or a matrix as tuples."""
    if isinstance(value, (list, tuple)):
        return tuple(_tuples(item) for item in value)
    return value


def _when(when):
    """A ``When`` not given as code, as RocketPy takes it."""
    if when.kind == "never":
        return None
    if when.kind == "time":
        return when.time
    return when.kind


def _fin_shape(fins) -> dict:
    match fins.fins_kind:
        case "trapezoidal":
            return {
                "root_chord": fins.root_chord,
                "tip_chord": fins.tip_chord,
                "span": fins.span,
                "sweep_length": fins.sweep_length,
                "sweep_angle": fins.sweep_angle,
            }
        case "elliptical":
            return {"root_chord": fins.root_chord, "span": fins.span}
    return {"shape_points": rows(fins.shape_points)}


def _airfoil(airfoil) -> Optional[tuple]:
    if airfoil is None:
        return None
    return (rows(airfoil.lift_coefficient.points), airfoil.unit)


def _table_settings(coefficients: dict) -> dict:
    """How each table is read between its points and outside them, by
    coefficient name, only for those that say."""
    settings = {}
    for option in ("interpolation", "extrapolation"):
        by_name = {
            name: getattr(value, option)
            for name, value in coefficients.items()
            if isinstance(value, CoefficientTable)
            and getattr(value, option) is not None
        }
        if by_name:
            settings[option] = by_name
    return settings


def _controls(part) -> dict:
    limits = part.control_limits
    return {
        "controls": tuple(part.controls),
        "control_defaults": part.control_defaults,
        "control_limits": (
            None
            if limits is None
            else {name: tuple(pair) for name, pair in limits.items()}
        ),
    }
