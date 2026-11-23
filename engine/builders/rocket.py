"""The rocket spec into RocketPy's ``Rocket`` (``design/DECISIONS.md`` 13.5).

The rocket is built, its motor added at ``motor_position``, then each part in
the order of the list, then the eccentricities and the whole-rocket
aerodynamics. Every part built is registered in ``scope.parts`` under its code
name, where the user's code finds it during the flight.

Control fins turn a fin set: that set is built as one of RocketPy's individual
fins, which ``ControlFins`` copies around the rocket, and the control fins are
added in place of the set, which RocketPy would otherwise count twice. The
names of both parts lead to the ``ControlFins``.

What RocketPy refuses becomes a problem on the part it was building (none for
the rocket itself), on the field its message names when it names one. Every
part is tried, so the problems of all of them come back at once.
"""

from __future__ import annotations

import contextlib
import copy
import math
import re
from collections.abc import Iterator
from typing import Optional

from rocketpy import (
    Accelerometer,
    AirBrakes,
    Barometer,
    ContinuousController,
    ControlFins,
    Controller,
    EllipticalFin,
    ForceEffector,
    FreeFormFin,
    GenericSurface,
    GnssReceiver,
    Gyroscope,
    Rocket,
    ThrustEffector,
    TrapezoidalFin,
)

from engine.builders.code import CodeScope, when_argument
from engine.specs.common import BuildError, Problem, code_name, problem
from engine.specs.rocket import (
    AirBrakesPart,
    Airfoil,
    CoefficientTable,
    ContinuousControllerPart,
    ControlFinsPart,
    ForceEffectorPart,
    GenericSurfacePart,
    NosePart,
    ParachutePart,
    RailButtonsPart,
    RocketSpec,
    SampledControllerPart,
    TailPart,
    ThrustEffectorPart,
)

# The fields that tell a spec apart rather than describe it: a refusal is
# never placed on them.
_IDENTITY = {
    "id",
    "name",
    "kind",
    "fins_kind",
    "sensor_kind",
    "controller_kind",
}

# Code quoted in RocketPy's messages, such as `law(states, controls,
# conditions)`, whose words are not the field the message is about.
_QUOTED = re.compile(r"`[^`]*`")

# A fin set by its kind, and the single fin of that kind.
_ADD_FIN_SET = {
    "trapezoidal": Rocket.add_trapezoidal_fins,
    "elliptical": Rocket.add_elliptical_fins,
    "free_form": Rocket.add_free_form_fins,
}
_FIN_CLASS = {
    "trapezoidal": TrapezoidalFin,
    "elliptical": EllipticalFin,
    "free_form": FreeFormFin,
}

_SENSOR_CLASSES = {
    "barometer": Barometer,
    "accelerometer": Accelerometer,
    "gyroscope": Gyroscope,
    "gnss": GnssReceiver,
}


def build_rocket(spec: RocketSpec, motor, scope: CodeScope) -> Rocket:
    """RocketPy's ``Rocket`` for ``spec``, with ``motor`` (a RocketPy motor)
    at ``spec.motor_position``, every part, and each part registered in
    ``scope.parts`` by its code name.

    Raises :class:`engine.specs.common.BuildError` with the problems found:
    those of the rocket itself at once, those of the parts after every part
    was tried.
    """
    power_off_drag = _rows(spec.power_off_drag.points)
    power_on_drag = _rows(spec.power_on_drag.points)
    # RocketPy names a drag curve "Drag Coefficient with Power Off"
    words = _words(
        spec, power_off_drag=("power off",), power_on_drag=("power on",)
    )
    with _refusal(spec.name, None, words):
        rocket = Rocket(
            radius=spec.radius,
            mass=spec.mass,
            inertia=spec.inertia,
            power_off_drag=power_off_drag,
            power_on_drag=power_on_drag,
            center_of_mass_without_motor=spec.center_of_mass_without_motor,
            coordinate_system_orientation=spec.coordinate_system_orientation,
            length=spec.length,
        )
        rocket.add_motor(motor, spec.motor_position)

    fin_sets = {part.id: part for part in spec.parts if part.kind == "fins"}
    turned = {part.fins for part in spec.parts if part.kind == "control_fins"}
    problems: list[Problem] = []
    for part in spec.parts:
        if part.id in turned:
            continue  # built by the control fins that turn it
        try:
            built = _part(part, rocket, scope, fin_sets)
        except BuildError as error:
            problems.extend(error.problems)
            continue
        names = [part.name]
        if part.kind == "control_fins":
            names.append(fin_sets[part.fins].name)
        for name in names:
            scope.parts._add(  # pylint: disable=protected-access
                code_name(name), built
            )

    for step in (_eccentricity, _aerodynamics):
        try:
            step(spec, rocket)
        except BuildError as error:
            problems.extend(error.problems)
    if problems:
        raise BuildError(problems)
    return rocket


def _part(part, rocket: Rocket, scope: CodeScope, fin_sets: dict):
    """Add ``part`` to ``rocket`` and return the RocketPy object it became."""
    match part.kind:
        case "nose":
            return _nose(part, rocket)
        case "fins":
            return _fins(part, rocket)
        case "tail":
            return _tail(part, rocket)
        case "rail_buttons":
            return _rail_buttons(part, rocket)
        case "generic_surface":
            return _generic_surface(part, rocket)
        case "parachute":
            return _parachute(part, rocket, scope)
        case "air_brakes":
            return _air_brakes(part, rocket)
        case "control_fins":
            return _control_fins(part, fin_sets[part.fins], rocket)
        case "thrust_effector":
            return _thrust_effector(part, rocket, scope)
        case "force_effector":
            return _force_effector(part, rocket, scope)
        case "sensor":
            return _sensor(part, rocket)
        case "controller" if part.controller_kind == "sampled":
            return _sampled_controller(part, rocket, scope)
        case "controller":
            return _continuous_controller(part, rocket, scope)
    raise ValueError(f"A part of kind '{part.kind}' cannot be built.")


# Aerodynamic parts


def _nose(part: NosePart, rocket: Rocket):
    with _part_refusal(part):
        return rocket.add_nose(
            length=part.length,
            kind=part.shape,
            position=part.position,
            bluffness=part.bluffness,
            power=part.power,
            name=part.name,
            base_radius=part.base_radius,
        )


def _fins(part, rocket: Rocket):
    shape = _fin_shape(part)
    airfoil = _airfoil(part.airfoil)
    with _part_refusal(part):
        return _ADD_FIN_SET[part.fins_kind](
            rocket,
            n=part.n,
            position=part.position,
            cant_angle=part.cant_angle,
            radius=part.radius,
            airfoil=airfoil,
            name=part.name,
            **shape,
        )


def _tail(part: TailPart, rocket: Rocket):
    with _part_refusal(part):
        return rocket.add_tail(
            top_radius=part.top_radius,
            bottom_radius=part.bottom_radius,
            length=part.length,
            position=part.position,
            radius=part.radius,
            name=part.name,
        )


def _rail_buttons(part: RailButtonsPart, rocket: Rocket):
    with _part_refusal(part):
        return rocket.set_rail_buttons(
            upper_button_position=part.upper_button_position,
            lower_button_position=part.lower_button_position,
            angular_position=part.angular_position,
            radius=part.radius,
        )


def _generic_surface(part: GenericSurfacePart, rocket: Rocket):
    coefficients = _coefficients(part.coefficients)
    controls = _controls(part)
    with _part_refusal(part, coefficients=tuple(part.coefficients)):
        surface = GenericSurface(
            reference_area=part.reference_area,
            reference_length=part.reference_length,
            coefficients=coefficients,
            center_of_pressure=part.center_of_pressure,
            name=part.name,
            active_during=part.active_during,
            active=part.active,
            **controls,
        )
        rocket.add_surfaces(surface, part.position)
    return surface


def _air_brakes(part: AirBrakesPart, rocket: Rocket):
    area = rocket.area if part.reference_area is None else part.reference_area
    curve = _rows(part.drag_coefficient_curve.points)
    with _part_refusal(part):
        air_brakes = AirBrakes(
            drag_coefficient_curve=curve,
            reference_area=area,
            clamp=part.clamp,
            override_rocket_drag=part.override_rocket_drag,
            initial_deployment_level=part.initial_deployment_level,
            name=part.name,
            active_during=part.active_during,
            active=part.active,
        )
        rocket.add_surfaces(air_brakes, part.position)
    return air_brakes


def _control_fins(part: ControlFinsPart, fins, rocket: Rocket):
    """``ControlFins`` from the fin set ``fins``: one fin of that set at the
    angular position 0, copied ``n`` times around the rocket. The set's cant
    angle is the deflection each fin starts every flight at. A fin RocketPy
    refuses is a problem of the fin set; the rest, of the control fins."""
    radius = rocket.radius if fins.radius is None else fins.radius
    shape = _fin_shape(fins)
    airfoil = _airfoil(fins.airfoil)
    with _part_refusal(fins):
        fin = _FIN_CLASS[fins.fins_kind](
            angular_position=0,
            rocket_radius=radius,
            cant_angle=fins.cant_angle,
            airfoil=airfoil,
            name=fins.name,
            **shape,
        )
    with _part_refusal(part):
        control_fins = ControlFins(
            fin,
            n=fins.n,
            hinge_position=part.hinge_position,
            deflection_limits=part.deflection_limits,
            name=part.name,
            active_during=part.active_during,
            active=part.active,
        )
        rocket.add_surfaces(control_fins, fins.position)
    return control_fins


# Parachutes, effectors, sensors and controllers


def _parachute(part: ParachutePart, rocket: Rocket, scope: CodeScope):
    extra = {}
    match part.trigger.kind:
        case "code":
            trigger = _functions(
                part, part.trigger.code, scope, {"trigger": True}
            )["trigger"]
            extra["code"] = ("trigger function",)
        case "height":
            trigger = part.trigger.height
        case _:
            trigger = "apogee"
    with _part_refusal(part, **extra):
        return rocket.add_parachute(
            name=part.name,
            cd_s=part.cd_s,
            trigger=trigger,
            sampling_rate=part.sampling_rate,
            lag=part.lag,
            noise=part.noise,
            radius=part.radius,
            height=part.height,
            porosity=part.porosity,
            drag_coefficient=part.drag_coefficient,
        )


def _thrust_effector(
    part: ThrustEffectorPart, rocket: Rocket, scope: CodeScope
):
    wanted = {"thrust_and_nozzle": True}
    function = _functions(part, part.code, scope, wanted)["thrust_and_nozzle"]
    controls = _controls(part)
    with _part_refusal(part, code=tuple(wanted)):
        effector = ThrustEffector(
            thrust_and_nozzle=function, name=part.name, **controls
        )
        rocket.add_effector(effector)
    return effector


def _force_effector(part: ForceEffectorPart, rocket: Rocket, scope: CodeScope):
    wanted = {"force_and_moment": True}
    function = _functions(part, part.code, scope, wanted)["force_and_moment"]
    controls = _controls(part)
    with _part_refusal(part, code=tuple(wanted)):
        effector = ForceEffector(
            force_and_moment=function, name=part.name, **controls
        )
        rocket.add_effector(
            effector,
            position=part.position,
            angular_position=part.angular_position,
            radius=part.radius,
        )
    return effector


def _sensor(part, rocket: Rocket):
    settings = part.settings.model_dump()
    if "measurement_range" in settings:
        settings["measurement_range"] = _measurement_range(
            part.settings.measurement_range
        )
    if "orientation" in settings:
        settings["orientation"] = _orientation(part.settings.orientation)
    with _part_refusal(part, settings=tuple(settings)):
        sensor = _SENSOR_CLASSES[part.sensor_kind](
            sampling_rate=part.sampling_rate, name=part.name, **settings
        )
        rocket.add_sensor(sensor, part.position)
    return sensor


def _sampled_controller(
    part: SampledControllerPart, rocket: Rocket, scope: CodeScope
):
    function = _functions(part, part.code, scope, {"controller": True})[
        "controller"
    ]
    enable_on = _when(part, "enable_on", scope)
    disable_on = _when(part, "disable_on", scope)
    # A flight writes in the memory it starts from: not in the spec's
    memory = copy.deepcopy(part.memory)
    with _part_refusal(part, code=("controller function",)):
        controller = Controller(
            controller_function=function,
            sampling_rate=part.sampling_rate,
            memory=memory,
            outputs=list(part.outputs) or None,
            name=part.name,
            enabled=part.enabled,
            enable_on=enable_on,
            disable_on=disable_on,
            time_overshootable=part.time_overshootable,
        )
        rocket.add_controller(controller)
    return controller


def _continuous_controller(
    part: ContinuousControllerPart, rocket: Rocket, scope: CodeScope
):
    """RocketPy's ``ContinuousController``: a law is needed unless the
    controller has states (it then only integrates them, an observer), and
    the derivative of the states is needed with states. ``state_derivative``
    is passed when defined without states too, so RocketPy says so."""
    wanted = {"law": not part.states, "state_derivative": bool(part.states)}
    functions = _functions(part, part.code, scope, wanted)
    with _part_refusal(part, code=tuple(wanted)):
        controller = ContinuousController(
            law=functions["law"],
            states=tuple(part.states) or None,
            state_derivative=functions["state_derivative"],
            name=part.name,
        )
        rocket.add_controller(controller)
    return controller


def _functions(
    part, code: str, scope: CodeScope, wanted: dict[str, bool]
) -> dict:
    """The functions ``code``, written for ``part``, defines."""
    return scope.functions(
        code, wanted, stage="rocket", part=part.id, label=part.name
    )


def _when(part: SampledControllerPart, which: str, scope: CodeScope):
    """A controller's ``enable_on`` or ``disable_on`` as RocketPy takes it."""
    return when_argument(
        getattr(part, which),
        scope,
        stage="rocket",
        part=part.id,
        label=f"{part.name}, {which.replace('_', ' ')}",
        field=which,
    )


# The whole rocket, after its parts


def _eccentricity(spec: RocketSpec, rocket: Rocket) -> None:
    eccentricity = spec.eccentricity
    if eccentricity is None:
        return
    with _refusal(spec.name, None, {}, field="eccentricity"):
        if eccentricity.cm is not None:
            rocket.add_cm_eccentricity(*eccentricity.cm)
        if eccentricity.cp is not None:
            rocket.add_cp_eccentricity(*eccentricity.cp)
        if eccentricity.thrust is not None:
            rocket.add_thrust_eccentricity(*eccentricity.thrust)


def _aerodynamics(spec: RocketSpec, rocket: Rocket) -> None:
    """A model of the whole rocket, referenced to its cross section and
    diameter, as ``add_full_body_aerodynamics`` asks."""
    aerodynamics = spec.aerodynamics
    if aerodynamics.kind != "coefficients":
        return
    coefficients = _coefficients(aerodynamics.coefficients)
    with _refusal(spec.name, None, {}, field="aerodynamics"):
        surface = GenericSurface(
            reference_area=rocket.area,
            reference_length=2 * rocket.radius,
            coefficients=coefficients,
            name="Full body aerodynamics",
        )
        rocket.add_full_body_aerodynamics(
            surface,
            position=aerodynamics.position,
            overwrite=aerodynamics.overwrite,
        )


# Spec values as RocketPy takes them


def _rows(points) -> list[list[float]]:
    return [list(point) for point in points]


def _fin_shape(fins) -> dict:
    """The arguments of a fin set's shape, which its single fin takes too."""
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
    return {"shape_points": _rows(fins.shape_points)}


def _airfoil(airfoil: Optional[Airfoil]):
    """RocketPy's ``airfoil`` pair, or ``None`` for flat plates."""
    if airfoil is None:
        return None
    return (_rows(airfoil.lift_coefficient.points), airfoil.unit)


def _coefficients(coefficients: dict) -> dict:
    """A constant as it is; a table as RocketPy's pair of its points and the
    names of their variables."""
    return {
        name: (
            (_rows(value.points), list(value.variables))
            if isinstance(value, CoefficientTable)
            else value
        )
        for name, value in coefficients.items()
    }


def _controls(part) -> dict:
    return {
        "controls": tuple(part.controls),
        "control_defaults": part.control_defaults,
        "control_limits": part.control_limits,
    }


def _measurement_range(value):
    """The spec's range as RocketPy takes it: nothing in the spec is no limit,
    RocketPy's infinity."""
    return math.inf if value is None else value


def _orientation(value):
    """The spec's orientation, which is already as RocketPy's sensors read
    it: Euler angles in degrees, or a rotation matrix."""
    return value


# Refusals


def _words(spec, **extra: tuple[str, ...]) -> dict[str, tuple[str, ...]]:
    """The fields of ``spec`` and the words RocketPy may name each with in its
    messages: the field's name, and the ``extra`` words given for it."""
    words = {
        field: (field,)
        for field in type(spec).model_fields
        if field not in _IDENTITY
    }
    for field, more in extra.items():
        words[field] = words.get(field, ()) + tuple(more)
    return words


def _part_refusal(part, **extra: tuple[str, ...]):
    """:func:`_refusal` for a part. ``extra`` gives more words for a field:
    ``code=("controller function",)``, the words of a sensor's settings."""
    return _refusal(part.name, part.id, _words(part, **extra))


@contextlib.contextmanager
def _refusal(
    name: str,
    part: Optional[str],
    words: dict[str, tuple[str, ...]],
    *,
    field: Optional[str] = None,
) -> Iterator[None]:
    """Turn what RocketPy raises in the block into a :class:`BuildError` with
    one problem on ``part`` (the id of a part, ``None`` for the rocket),
    named ``name`` in its message. The problem is on ``field`` if given,
    else on the field of ``words`` the message names, if it names one.

    The blocks hold RocketPy's calls, with arguments made before them, so
    what is raised there is a refusal of what the spec gave RocketPy."""
    try:
        yield
    except BuildError:
        raise
    except Exception as error:  # noqa: BLE001 - see the docstring
        text = _first_line(error)
        if field is None:
            field = _field_named(text, name, words)
        raise BuildError(
            [
                problem(
                    "rocket",
                    _message(name, error, text),
                    part=part,
                    field=field,
                )
            ]
        ) from error


def _message(name: str, error: Exception, text: str) -> str:
    """One sentence for a person. RocketPy writes its ``ValueError`` and
    ``TypeError`` for people; anything else is named by its type."""
    if isinstance(error, (ValueError, TypeError)) and text:
        return f"{name}: {text}"
    detail = (
        f"{type(error).__name__}: {text}" if text else type(error).__name__
    )
    return f"RocketPy could not build {name} ({detail}): check its values."


def _first_line(error: BaseException) -> str:
    lines = str(error).strip().splitlines()
    return lines[0].strip() if lines else ""


def _field_named(
    message: str, name: str, words: dict[str, tuple[str, ...]]
) -> Optional[str]:
    """The field whose words ``message`` uses, each word written with its
    underscores or with spaces, or ``None`` when it uses none, or the words of
    two fields equally. The longest word found wins: "trigger function" names
    the code, not the trigger. The part's name, as RocketPy quotes it, and the
    code RocketPy quotes say nothing of the field, and are left out."""
    text = _QUOTED.sub(" ", message)
    for quoted in (f"'{name}'", f'"{name}"'):
        text = text.replace(quoted, " ")
    text = text.lower()
    found: dict[str, int] = {}
    for field, phrases in words.items():
        for phrase in phrases:
            for written in (phrase, phrase.replace("_", " ")):
                pattern = rf"(?<!\w){re.escape(written.lower())}(?!\w)"
                if re.search(pattern, text):
                    found[field] = max(found.get(field, 0), len(written))
    if not found:
        return None
    longest = max(found.values())
    fields = [field for field, length in found.items() if length == longest]
    return fields[0] if len(fields) == 1 else None
