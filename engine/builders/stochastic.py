"""A flight case as RocketPy's stochastic objects, for a Monte Carlo study
(``design/DECISIONS.md`` 7.9, 7.10 and 13.8).

What a case lets a study vary is what RocketPy's stochastic classes take,
for the objects the case builds: ``StochasticEnvironment``, the motor's
(``StochasticSolidMotor``, ``StochasticGenericMotor``),
``StochasticRocket`` and the classes of its parts, and
``StochasticFlight``. They are made from the objects the case's builders
make, so a flight with nothing varied is the case's own flight.

RocketPy's classes are used as they are, with the few changes below, made
in subclasses here, so that a rocket they make flies as the case's does:

- a hybrid or a liquid motor, which has no stochastic class, is carried as
  it is (``StochasticRocket`` would refuse it);
- a solid motor keeps its ``only_radial_burn`` and ``reference_pressure``,
  and a generic motor its ``reference_pressure``, which RocketPy's
  ``create_object`` leaves out;
- a gravity drawn as a number is made the constant gravity RocketPy's flight
  can read (RocketPy sets the number itself, which a flight cannot call);
- parachutes keep their radius, height, porosity and drag coefficient,
  which ``StochasticRocket.create_object`` leaves out when it adds them
  again;
- the rocket's center of mass offset, which ``StochasticRocket`` has no
  argument for, and a radius given to the rail buttons are set again;
- in a rocket measured from its nose, the upper rail button is put above
  the lower one (RocketPy adds the distance between them to the lower
  button's position, which puts it below);
- air brakes that are not varied keep their own initial deployment (the
  default of ``StochasticAirBrakes`` draws it around 0).

Every stochastic object draws from a generator of its own. A study seeds
them all again before each flight from the study's seed and the flight's
index (:meth:`StochasticCase.reseed`), so a flight draws the same values
whichever process flies it and whatever flew before it. So are the other
generators a flight draws from: Python's ``random`` (one of a list),
numpy's global one (the sensors' noise) and each parachute's own (its
deprecated noise, which RocketPy seeds from the system).
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from typing import Literal, Optional

import numpy as np
from rocketpy import GenericMotor, SolidMotor
from rocketpy.stochastic import (
    StochasticAirBrakes,
    StochasticEllipticalFins,
    StochasticEnvironment,
    StochasticFlight,
    StochasticGenericMotor,
    StochasticNoseCone,
    StochasticParachute,
    StochasticRailButtons,
    StochasticRocket,
    StochasticSolidMotor,
    StochasticTail,
    StochasticTrapezoidalFins,
)
from rocketpy.stochastic.custom_sampler import CustomSampler
from rocketpy.stochastic.stochastic_motor_model import StochasticMotorModel

from engine.builders.code import CodeScope
from engine.results.study import (
    NotVaried,
    StudyObject,
    StudyParameter,
    StudyProblem,
)
from engine.specs.case import FlightCase
from engine.specs.common import BuildError, Stage, code_name
from engine.specs.study import CustomDraw, ListDraw, Study, Varied


@dataclass(frozen=True)
class Argument:
    """An argument of a stochastic class, as a study names it."""

    name: str
    label: str
    unit: Optional[str] = None
    # "number": a distribution, a list of numbers or a custom sampler;
    # "list": one of a list only.
    draws: Literal["number", "list"] = "number"
    # A factor the object's own value is multiplied by: its value is 1.
    factor: bool = False
    # RocketPy's name for it on the object and in the inputs file, when
    # the stochastic class renames it.
    key: Optional[str] = None

    @property
    def stored(self) -> str:
        return self.key or self.name


ENVIRONMENT_ARGUMENTS = (
    Argument("elevation", "Elevation", "m"),
    Argument("gravity", "Gravity", "m/s²"),
    Argument("latitude", "Latitude", "°"),
    Argument("longitude", "Longitude", "°"),
    Argument(
        "wind_velocity_x_factor", "Wind towards the east, factor", factor=True
    ),
    Argument(
        "wind_velocity_y_factor", "Wind towards the north, factor", factor=True
    ),
)

_BURN_AND_DRY = (
    Argument("total_impulse", "Total impulse", "N·s"),
    Argument("burn_start_time", "Burn start time", "s"),
    Argument("burn_out_time", "Burn out time", "s"),
    Argument("dry_mass", "Dry mass", "kg"),
    Argument("dry_inertia_11", "Dry inertia I11", "kg·m²", key="dry_I_11"),
    Argument("dry_inertia_22", "Dry inertia I22", "kg·m²", key="dry_I_22"),
    Argument("dry_inertia_33", "Dry inertia I33", "kg·m²", key="dry_I_33"),
    Argument("dry_inertia_12", "Dry inertia I12", "kg·m²", key="dry_I_12"),
    Argument("dry_inertia_13", "Dry inertia I13", "kg·m²", key="dry_I_13"),
    Argument("dry_inertia_23", "Dry inertia I23", "kg·m²", key="dry_I_23"),
)
# The motor's place in the rocket, which StochasticRocket.add_motor varies.
_MOTOR_POSITION = Argument("position", "Position in the rocket", "m")

SOLID_ARGUMENTS = (
    *_BURN_AND_DRY,
    Argument("nozzle_radius", "Nozzle radius", "m"),
    Argument("throat_radius", "Throat radius", "m"),
    Argument("grain_density", "Grain density", "kg/m³"),
    Argument("grain_outer_radius", "Grain outer radius", "m"),
    Argument("grain_initial_inner_radius", "Grain inner radius", "m"),
    Argument("grain_initial_height", "Grain height", "m"),
    Argument("grain_separation", "Grain separation", "m"),
    Argument(
        "grains_center_of_mass_position", "Grains' center of mass", "m"
    ),
    Argument("center_of_dry_mass_position", "Center of dry mass", "m"),
    Argument("nozzle_position", "Nozzle position", "m"),
    _MOTOR_POSITION,
)
GENERIC_ARGUMENTS = (
    *_BURN_AND_DRY,
    Argument("propellant_initial_mass", "Propellant mass", "kg"),
    Argument("chamber_radius", "Chamber radius", "m"),
    Argument("chamber_height", "Chamber height", "m"),
    Argument("chamber_position", "Chamber position", "m"),
    Argument("nozzle_radius", "Nozzle radius", "m"),
    Argument("nozzle_position", "Nozzle position", "m"),
    Argument("center_of_dry_mass_position", "Center of dry mass", "m"),
    _MOTOR_POSITION,
)
ROCKET_ARGUMENTS = (
    Argument("radius", "Radius", "m"),
    Argument("mass", "Mass without motor", "kg"),
    Argument("inertia_11", "Inertia I11", "kg·m²", key="I_11_without_motor"),
    Argument("inertia_22", "Inertia I22", "kg·m²", key="I_22_without_motor"),
    Argument("inertia_33", "Inertia I33", "kg·m²", key="I_33_without_motor"),
    Argument("inertia_12", "Inertia I12", "kg·m²", key="I_12_without_motor"),
    Argument("inertia_13", "Inertia I13", "kg·m²", key="I_13_without_motor"),
    Argument("inertia_23", "Inertia I23", "kg·m²", key="I_23_without_motor"),
    Argument(
        "center_of_mass_without_motor", "Center of mass without motor", "m"
    ),
    Argument(
        "power_off_drag_factor", "Drag factor, motor off", factor=True
    ),
    Argument(
        "power_on_drag_factor", "Drag factor, motor burning", factor=True
    ),
    Argument("cp_eccentricity_x", "Center of pressure offset, x", "m"),
    Argument("cp_eccentricity_y", "Center of pressure offset, y", "m"),
    Argument("thrust_eccentricity_x", "Thrust offset, x", "m"),
    Argument("thrust_eccentricity_y", "Thrust offset, y", "m"),
)
_POSITION = Argument("position", "Position", "m")
NOSE_ARGUMENTS = (
    Argument("length", "Length", "m"),
    Argument("base_radius", "Base radius", "m"),
    Argument("bluffness", "Bluffness"),
    Argument("rocket_radius", "Reference radius", "m"),
    _POSITION,
)
_NOSE_POWER = Argument("power", "Power")
TRAPEZOIDAL_ARGUMENTS = (
    Argument("root_chord", "Root chord", "m"),
    Argument("tip_chord", "Tip chord", "m"),
    Argument("span", "Span", "m"),
    Argument("sweep_length", "Sweep length", "m"),
    Argument("cant_angle", "Cant angle", "°"),
    Argument("rocket_radius", "Reference radius", "m"),
    _POSITION,
)
ELLIPTICAL_ARGUMENTS = (
    Argument("root_chord", "Root chord", "m"),
    Argument("span", "Span", "m"),
    Argument("cant_angle", "Cant angle", "°"),
    Argument("rocket_radius", "Reference radius", "m"),
    _POSITION,
)
TAIL_ARGUMENTS = (
    Argument("top_radius", "Top radius", "m"),
    Argument("bottom_radius", "Bottom radius", "m"),
    Argument("length", "Length", "m"),
    Argument("rocket_radius", "Reference radius", "m"),
    _POSITION,
)
RAIL_BUTTONS_ARGUMENTS = (
    Argument("buttons_distance", "Distance between the buttons", "m"),
    Argument("angular_position", "Angular position", "°"),
    Argument("lower_button_position", "Lower button position", "m"),
)
PARACHUTE_ARGUMENTS = (
    Argument("cd_s", "Drag area Cd·S", "m²"),
    Argument("sampling_rate", "Sampling rate", "Hz"),
    Argument("lag", "Lag", "s"),
    Argument("radius", "Radius", "m"),
    Argument("height", "Height", "m"),
    Argument("porosity", "Porosity"),
    Argument("drag_coefficient", "Drag coefficient of the canopy"),
)
# "apogee", or a height above ground in m: one of a list only.
_PARACHUTE_TRIGGER = Argument("trigger", "Trigger", "m", draws="list")
AIR_BRAKES_ARGUMENTS = (
    Argument(
        "drag_coefficient_curve_factor", "Drag curve factor", factor=True
    ),
    Argument("reference_area", "Reference area", "m²"),
    Argument("deployment_level", "Initial deployment level"),
)
FLIGHT_ARGUMENTS = (
    Argument("rail_length", "Rail length", "m"),
    Argument("inclination", "Inclination", "°"),
    Argument("heading", "Heading", "°"),
)

# What a part of a kind with no stochastic class in RocketPy is called.
_NO_CLASS = {
    "generic_surface": "a generic surface",
    "control_fins": "control fins",
    "thrust_effector": "a thrust effector",
    "force_effector": "a force effector",
    "sensor": "a sensor",
    "controller": "a controller",
}
_AS_DESIGNED = "it is flown as designed in every flight."


@dataclass
class StochasticObject:
    """An object of the case with a stochastic class, and where its draws
    are in an iteration of RocketPy's inputs file."""

    stage: Stage
    part: Optional[str]
    name: str
    kind: str
    rocketpy: str
    arguments: tuple[Argument, ...]
    where: tuple = ()

    def argument(self, name: str) -> Optional[Argument]:
        return next((a for a in self.arguments if a.name == name), None)


def stochastic_objects(
    case: FlightCase,
) -> tuple[list[StochasticObject], list[NotVaried]]:
    """The objects of ``case`` a study can vary, in the order environment,
    motor, rocket, the rocket's parts, flight, and what it cannot vary.
    This reads the case only: nothing is built."""
    objects = [
        StochasticObject(
            "environment",
            None,
            "Environment",
            "environment",
            "StochasticEnvironment",
            ENVIRONMENT_ARGUMENTS,
        )
    ]
    cannot: list[NotVaried] = []
    if case.environment.atmosphere.kind == "ensemble":
        cannot.append(
            NotVaried(
                stage="environment",
                name="Environment",
                argument="ensemble_member",
                reason=(
                    "The member of the ensemble cannot be varied: the engine "
                    "flies the member that was fetched, as a profile of its "
                    "own."
                ),
            )
        )

    motor_kind = case.motor.motor_kind
    motor_class = {
        "SOLID": ("StochasticSolidMotor", SOLID_ARGUMENTS),
        "GENERIC": ("StochasticGenericMotor", GENERIC_ARGUMENTS),
    }.get(motor_kind, ("StochasticRocket.add_motor", (_MOTOR_POSITION,)))
    objects.append(
        StochasticObject(
            "motor", None, "Motor", "motor", *motor_class, ("motors", 0)
        )
    )
    if motor_kind in ("HYBRID", "LIQUID"):
        cannot.append(
            NotVaried(
                stage="motor",
                name="Motor",
                reason=(
                    f"RocketPy has no stochastic class for a "
                    f"{motor_kind.lower()} motor: {_AS_DESIGNED} Only its "
                    "position in the rocket can be varied."
                ),
            )
        )
    else:
        cannot.append(
            NotVaried(
                stage="motor",
                name="Motor",
                argument="thrust_source",
                reason=(
                    "One of a list of thrust curves is not offered: the "
                    "project holds no list of curves to pick from. Vary the "
                    "total impulse and the burn times instead."
                ),
            )
        )

    rocket_name = case.rocket.name
    objects.append(
        StochasticObject(
            "rocket",
            None,
            rocket_name,
            "rocket",
            "StochasticRocket",
            ROCKET_ARGUMENTS,
        )
    )
    for argument in ("power_off_drag", "power_on_drag"):
        cannot.append(
            NotVaried(
                stage="rocket",
                name=rocket_name,
                argument=argument,
                reason=(
                    "One of a list of drag curves is not offered: the project "
                    "holds no list of curves to pick from. Vary the drag "
                    "factor instead."
                ),
            )
        )
    if case.rocket.eccentricity is not None and case.rocket.eccentricity.cm:
        cannot.append(
            NotVaried(
                stage="rocket",
                name=rocket_name,
                argument="cm_eccentricity",
                reason=(
                    "RocketPy's StochasticRocket has no center of mass "
                    f"offset: {_AS_DESIGNED}"
                ),
            )
        )
    if case.rocket.aerodynamics.kind == "coefficients":
        cannot.append(
            NotVaried(
                stage="rocket",
                name=rocket_name,
                argument="aerodynamics",
                reason=(
                    "RocketPy has no stochastic class for the whole rocket's "
                    f"coefficients: {_AS_DESIGNED}"
                ),
            )
        )

    counts = {"surface": 0, "rail": 0, "chute": 0, "brakes": 0}

    def place(group: str, where: str) -> tuple:
        index = counts[group]
        counts[group] += 1
        return (where, index)

    turned = {
        part.fins for part in case.rocket.parts if part.kind == "control_fins"
    }
    for part in case.rocket.parts:
        made = None
        if part.kind == "nose":
            arguments = NOSE_ARGUMENTS
            if part.shape == "powerseries":
                arguments = (*arguments[:-1], _NOSE_POWER, arguments[-1])
            made = ("StochasticNoseCone", arguments, "surface")
        elif part.kind == "fins":
            why = None
            if part.id in turned:
                why = (
                    "These fins are turned by control fins, and RocketPy's "
                    f"ControlFins has no stochastic class: {_AS_DESIGNED}"
                )
            elif part.fins_kind == "free_form":
                why = (
                    "RocketPy has no stochastic class for free form fins: "
                    f"{_AS_DESIGNED}"
                )
            elif part.one_by_one:
                why = (
                    "Fins set one by one are RocketPy's single fins, which "
                    f"have no stochastic class: {_AS_DESIGNED}"
                )
            if why is not None:
                cannot.append(
                    NotVaried(
                        stage="rocket",
                        part=part.id,
                        name=part.name,
                        reason=why,
                    )
                )
            elif part.fins_kind == "trapezoidal":
                made = (
                    "StochasticTrapezoidalFins",
                    TRAPEZOIDAL_ARGUMENTS,
                    "surface",
                )
            else:
                made = (
                    "StochasticEllipticalFins",
                    ELLIPTICAL_ARGUMENTS,
                    "surface",
                )
        elif part.kind == "tail":
            made = ("StochasticTail", TAIL_ARGUMENTS, "surface")
        elif part.kind == "rail_buttons":
            made = ("StochasticRailButtons", RAIL_BUTTONS_ARGUMENTS, "rail")
        elif part.kind == "parachute":
            arguments = PARACHUTE_ARGUMENTS
            if part.trigger.kind != "code":
                arguments = (*arguments, _PARACHUTE_TRIGGER)
            made = ("StochasticParachute", arguments, "chute")
        elif part.kind == "air_brakes":
            made = ("StochasticAirBrakes", AIR_BRAKES_ARGUMENTS, "brakes")
        else:
            what = _NO_CLASS.get(part.kind, part.kind.replace("_", " "))
            cannot.append(
                NotVaried(
                    stage="rocket",
                    part=part.id,
                    name=part.name,
                    reason=(
                        f"RocketPy has no stochastic class for {what}: "
                        f"{_AS_DESIGNED}"
                    ),
                )
            )
        if made is None:
            continue
        rocketpy_class, arguments, group = made
        where = {
            "surface": "aerodynamic_surfaces",
            "rail": "rail_buttons",
            "chute": "parachutes",
            "brakes": "air_brakes",
        }[group]
        objects.append(
            StochasticObject(
                "rocket",
                part.id,
                part.name,
                part.kind,
                rocketpy_class,
                arguments,
                place(group, where),
            )
        )

    objects.append(
        StochasticObject(
            "flight",
            None,
            "Flight configuration",
            "flight",
            "StochasticFlight",
            FLIGHT_ARGUMENTS,
        )
    )
    return objects, cannot


def find_object(
    objects: list[StochasticObject], stage: str, part: Optional[str]
) -> Optional[StochasticObject]:
    """The object of ``stage`` (and ``part``, for a rocket's part)."""
    return next(
        (o for o in objects if o.stage == stage and o.part == part), None
    )


# The case's own values, as RocketPy built them


def _number(value) -> Optional[float]:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _surface_position(rocket, obj) -> Optional[float]:
    """Where ``obj`` sits on ``rocket``, along its axis."""
    for component in (*rocket.aerodynamic_surfaces, *rocket.rail_buttons):
        if component.component is obj:
            return _number(component.position.z)
    return None


def built_part(built, part_id: str, case: FlightCase):
    """The RocketPy object the case's builders made for the part
    ``part_id``."""
    part = next(p for p in case.rocket.parts if p.id == part_id)
    return getattr(built.scope.parts, code_name(part.name))


def present_values(
    case: FlightCase, built, objects: list[StochasticObject]
) -> dict[tuple, object]:
    """The case's value of each argument of ``objects``, as RocketPy built
    it, by (stage, part, argument): what a draw without its own ``a`` is
    drawn around. A factor's value is 1."""
    values: dict[tuple, object] = {}
    environment, rocket = built.environment, built.rocket
    for obj in objects:
        target = None
        if obj.stage == "environment":
            target = environment
        elif obj.stage == "motor":
            target = rocket.motor
        elif obj.stage == "rocket" and obj.part is None:
            target = rocket
        elif obj.stage == "rocket":
            target = built_part(built, obj.part, case)
        for argument in obj.arguments:
            place = (obj.stage, obj.part, argument.name)
            if argument.factor:
                value = 1.0
            elif obj.stage == "flight":
                value = getattr(case.flight, argument.name)
            elif argument.name == "gravity":
                value = environment.gravity(environment.elevation)
            elif obj.stage == "motor" and argument.name == "position":
                value = rocket.motor_position
            elif argument.name in ("position", "lower_button_position"):
                value = _surface_position(rocket, target)
            elif argument.name == "trigger":
                value = target.trigger  # "apogee", a height, or code
            else:
                value = getattr(target, argument.stored, None)
            if isinstance(value, str):
                values[place] = value
            elif callable(value):
                values[place] = None
            else:
                values[place] = _number(value)
    return values


def catalogue(
    case: FlightCase, built=None
) -> tuple[list[StudyObject], list[NotVaried]]:
    """What a study of ``case`` can vary, with the case's values when it was
    ``built``, and what it cannot."""
    objects, cannot = stochastic_objects(case)
    values = present_values(case, built, objects) if built else {}
    listed = [
        StudyObject(
            stage=obj.stage,
            part=obj.part,
            name=obj.name,
            kind=obj.kind,
            rocketpy=obj.rocketpy,
            parameters=[
                StudyParameter(
                    argument=argument.name,
                    label=argument.label,
                    unit=argument.unit,
                    value=values.get((obj.stage, obj.part, argument.name)),
                    draws=argument.draws,
                    factor=argument.factor,
                )
                for argument in obj.arguments
            ],
        )
        for obj in objects
    ]
    return listed, cannot


def varied_problems(case: FlightCase, study: Study) -> list[StudyProblem]:
    """What is wrong with what ``study`` varies, against ``case``'s
    objects: nothing is built."""
    objects, _ = stochastic_objects(case)
    problems: list[StudyProblem] = []
    seen_ids: set[str] = set()
    seen: set[tuple] = set()
    for varied in study.varied:

        def bad(message: str, where: Optional[str] = None):
            problems.append(
                StudyProblem(varied=varied.id, field=where, message=message)
            )

        if varied.id in seen_ids:
            bad("Two varied parameters have this id.", "id")
            continue
        seen_ids.add(varied.id)
        of = varied.of
        obj = find_object(objects, of.stage, of.part)
        if obj is None:
            if of.part is not None:
                bad(
                    "The rocket has no part with this id that RocketPy can "
                    "vary.",
                    "of.part",
                )
            else:
                bad(f"There is nothing to vary of the {of.stage}.", "of")
            continue
        argument = obj.argument(of.argument)
        if argument is None:
            bad(
                f"{obj.name} has no argument '{of.argument}' RocketPy can "
                "vary.",
                "of.argument",
            )
            continue
        place = (of.stage, of.part, of.argument)
        if place in seen:
            bad(f"{argument.label} of {obj.name} is varied twice.", "of")
            continue
        seen.add(place)
        draw = varied.draw
        if argument.draws == "list" and not isinstance(draw, ListDraw):
            bad(f"{argument.label} can only be one of a list.", "draw.kind")
        elif isinstance(draw, ListDraw) and argument.name != "trigger":
            if any(isinstance(value, str) for value in draw.values):
                bad(f"{argument.label} is drawn from numbers.", "draw.values")
        elif isinstance(draw, ListDraw):
            if any(
                isinstance(value, str) and value != "apogee"
                for value in draw.values
            ):
                bad(
                    'A trigger is "apogee" or a height in m.', "draw.values"
                )
    return problems


# RocketPy's classes, made to fly the case's rocket


class _Environment(StochasticEnvironment):
    def create_object(self):
        environment = super().create_object()
        if not callable(environment.gravity):
            # A gravity drawn as a number, made the constant gravity a
            # flight reads, as the environment's builder sets one.
            environment.gravity = environment.set_gravity_model(
                float(environment.gravity)
            )
        return environment


class _SolidMotor(StochasticSolidMotor):
    def create_object(self):
        """RocketPy's, with the motor's ``only_radial_burn`` and
        ``reference_pressure``."""
        drawn = next(self.dict_generator())
        burn = (drawn["burn_start_time"], drawn["burn_out_time"])
        return SolidMotor(
            thrust_source=drawn["thrust_source"],
            dry_mass=drawn["dry_mass"],
            dry_inertia=tuple(drawn[f"dry_I_{axes}"] for axes in _AXES),
            nozzle_radius=drawn["nozzle_radius"],
            grain_number=drawn["grain_number"],
            grain_density=drawn["grain_density"],
            grain_outer_radius=drawn["grain_outer_radius"],
            grain_initial_inner_radius=drawn["grain_initial_inner_radius"],
            grain_initial_height=drawn["grain_initial_height"],
            grain_separation=drawn["grain_separation"],
            grains_center_of_mass_position=drawn[
                "grains_center_of_mass_position"
            ],
            center_of_dry_mass_position=drawn["center_of_dry_mass_position"],
            nozzle_position=drawn["nozzle_position"],
            burn_time=burn,
            throat_radius=drawn["throat_radius"],
            reshape_thrust_curve=(burn, drawn["total_impulse"]),
            coordinate_system_orientation=drawn[
                "coordinate_system_orientation"
            ],
            interpolation_method=drawn["interpolate"],
            reference_pressure=self.obj.reference_pressure,
            only_radial_burn=self.obj.only_radial_burn,
        )


class _GenericMotor(StochasticGenericMotor):
    def create_object(self):
        """RocketPy's, with the motor's ``reference_pressure``."""
        drawn = next(self.dict_generator())
        burn = (drawn["burn_start_time"], drawn["burn_out_time"])
        return GenericMotor(
            thrust_source=drawn["thrust_source"],
            burn_time=burn,
            propellant_initial_mass=drawn["propellant_initial_mass"],
            dry_mass=drawn["dry_mass"],
            dry_inertia=tuple(drawn[f"dry_I_{axes}"] for axes in _AXES),
            chamber_radius=drawn["chamber_radius"],
            chamber_height=drawn["chamber_height"],
            chamber_position=drawn["chamber_position"],
            nozzle_radius=drawn["nozzle_radius"],
            nozzle_position=drawn["nozzle_position"],
            center_of_dry_mass_position=drawn["center_of_dry_mass_position"],
            reshape_thrust_curve=(burn, drawn["total_impulse"]),
            coordinate_system_orientation=drawn[
                "coordinate_system_orientation"
            ],
            interpolation_method=drawn["interpolate"],
            reference_pressure=self.obj.reference_pressure,
        )


_AXES = ("11", "22", "33", "12", "13", "23")


class _FixedMotor(StochasticMotorModel):
    """A motor RocketPy has no stochastic class for, carried as it is."""

    def create_object(self):
        next(self.dict_generator())
        return self.obj


class _RocketExtras:
    """What the engine sets again on each rocket made. An object, not a
    tuple or a list, which RocketPy would take for something to draw."""

    def __init__(self, cm_eccentricity, rail_buttons_radius):
        self.cm_eccentricity = cm_eccentricity
        self.rail_buttons_radius = rail_buttons_radius
        self.parachutes: list = []
        # Seeds the parachutes' own generators of their (deprecated) noise,
        # which RocketPy seeds from the system.
        self.noise_seed: Optional[int] = None


class _Rocket(StochasticRocket):
    def __init__(
        self, rocket, *, cm_eccentricity, rail_buttons_radius, **arguments
    ):
        self._extras = _RocketExtras(cm_eccentricity, rail_buttons_radius)
        super().__init__(rocket, **arguments)

    def _create_parachute(self, stochastic_parachute):
        parachute = super()._create_parachute(stochastic_parachute)
        self._extras.parachutes.append(parachute)
        return parachute

    def _create_rail_buttons(self, component_stochastic_rail_buttons):
        buttons, lower, upper = super()._create_rail_buttons(
            component_stochastic_rail_buttons
        )
        if self.obj._csys == -1:
            # RocketPy puts the upper button above the lower one by adding
            # their distance, which is right only when positions grow towards
            # the nose: in a rocket measured from its nose, it is below.
            upper = lower - buttons.buttons_distance
            self.last_rnd_dict["rail_buttons"][-1][
                "upper_button_position"
            ] = upper
        return buttons, lower, upper

    def create_object(self):
        extras = self._extras
        extras.parachutes = []
        rocket = super().create_object()
        drawn = self.last_rnd_dict
        # RocketPy adds each parachute again from its name, drag, trigger,
        # sampling rate, lag and noise only: the ones it made are flown.
        rocket.parachutes = list(extras.parachutes)
        noise = np.random.default_rng(extras.noise_seed)
        for parachute in rocket.parachutes:
            parachute._rng = np.random.default_rng(noise.integers(2**63))
            parachute._last_noise = parachute._rng.normal(
                parachute.noise_bias, parachute.noise_deviation
            )
        if extras.cm_eccentricity is not None:
            # In the order the case's builder sets them: the center of mass
            # offset, which moves the other two, then their own.
            rocket.add_cm_eccentricity(*extras.cm_eccentricity)
            for which in ("cp_eccentricity", "thrust_eccentricity"):
                if f"{which}_x" in drawn:
                    getattr(rocket, f"add_{which}")(
                        drawn[f"{which}_x"], drawn[f"{which}_y"]
                    )
        if extras.rail_buttons_radius is not None and drawn["rail_buttons"]:
            buttons = drawn["rail_buttons"][-1]
            rocket.set_rail_buttons(
                upper_button_position=buttons["upper_button_position"],
                lower_button_position=buttons["lower_button_position"],
                angular_position=buttons["angular_position"],
                radius=extras.rail_buttons_radius,
            )
        return rocket


class _NominalFlight:
    """What ``StochasticFlight`` reads of the flight it varies."""

    def __init__(self, spec):
        self.rail_length = spec.rail_length
        self.inclination = spec.inclination
        self.heading = spec.heading
        self.time_overshoot = spec.time_overshoot


class _Flight(StochasticFlight):
    def create_object(self):
        """The drawn rail length, inclination and heading, drawn once. The
        engine flies them with the rest of the case's flight settings and
        its events (RocketPy's ``create_object`` would leave those out, and
        draws the three again for the rail length)."""
        return next(self.dict_generator())


class _CodeSampler(CustomSampler):
    """A custom sampler written in Python: ``sample`` and ``reset_seed``."""

    def __init__(self, functions):
        self._sample = functions["sample"]
        self._reset_seed = functions["reset_seed"]

    def sample(self, n_samples=1):
        return list(self._sample(n_samples))

    def reset_seed(self, seed=None):
        self._reset_seed(seed)


class StudyError(Exception):
    """A study that cannot be made: carries its problems."""

    def __init__(self, problems: list[StudyProblem]):
        self.problems = list(problems)
        super().__init__("; ".join(p.message for p in self.problems))


@dataclass
class StochasticCase:
    """The stochastic objects of a case, as ``MonteCarlo`` takes them, and
    what a study needs to read their draws."""

    environment: StochasticEnvironment
    rocket: StochasticRocket
    flight: StochasticFlight
    # Every stochastic object, in a fixed order, each reseeded on its own.
    models: list = field(default_factory=list)
    samplers: list = field(default_factory=list)
    # By the id of a varied parameter: where its draw is in an iteration of
    # RocketPy's inputs file.
    paths: dict[str, tuple] = field(default_factory=dict)

    def reseed(self, seed: int, index: int) -> None:
        """Seed every generator again for the flight ``index`` of the study
        seeded ``seed``. Each stochastic object gets its own stream; so do
        Python's ``random`` (RocketPy picks one of a list with it), numpy's
        global one (the sensors' noise), the parachutes' noise and each
        custom sampler."""
        sequence = np.random.SeedSequence(seed, spawn_key=(index,))
        children = sequence.spawn(len(self.models) + len(self.samplers) + 3)
        for model, child in zip(self.models, children):
            # The draws are bound methods of the generator RocketPy made for
            # the object, so it is seeded where it is.
            generator = model._StochasticModel__random_number_generator
            generator.bit_generator.state = np.random.PCG64(child).state
            model.last_rnd_dict = {}
        rest = children[len(self.models) :]
        for sampler, child in zip(self.samplers, rest):
            sampler.reset_seed(int(child.generate_state(1)[0]))
        random.seed(int(rest[-3].generate_state(1)[0]))
        np.random.seed(int(rest[-2].generate_state(1)[0]))
        self.rocket._extras.noise_seed = int(rest[-1].generate_state(1)[0])

    def inputs(self) -> dict:
        """The draws of the last flight, as ``MonteCarlo`` writes them."""
        return dict(
            item
            for drawn in (
                self.environment.last_rnd_dict,
                self.rocket.last_rnd_dict,
                self.flight.last_rnd_dict,
            )
            for item in drawn.items()
        )


def drawn_value(inputs: dict, path: tuple):
    """What an iteration of the inputs file drew at ``path``: a number, a
    word, or None."""
    value = inputs
    for step in path:
        try:
            value = value[step]
        except (KeyError, IndexError, TypeError):
            return None
    if isinstance(value, str):
        return value
    if isinstance(value, bool):
        return float(value)
    return _number(value) if isinstance(value, (int, float)) else None


def build_stochastic(
    case: FlightCase, study: Study, built
) -> StochasticCase:
    """RocketPy's stochastic objects for ``case``, made from the objects its
    builders made (``built``, never flown), varied as ``study`` says.

    Raises :class:`StudyError` for a draw that cannot be made: a draw
    around the case's value where the case has none, or a custom sampler
    whose code does not load.
    """
    objects, _ = stochastic_objects(case)
    values = present_values(case, built, objects)
    by_place = {
        (v.of.stage, v.of.part, v.of.argument): v for v in study.varied
    }
    problems: list[StudyProblem] = []
    samplers: list = []
    scope = CodeScope() if any(
        isinstance(v.draw, CustomDraw) for v in study.varied
    ) else None

    def given(obj: StochasticObject, name: str, otherwise=None):
        """RocketPy's form of the draw of argument ``name``, or
        ``otherwise`` when it is not varied."""
        varied: Optional[Varied] = by_place.get((obj.stage, obj.part, name))
        if varied is None:
            return otherwise
        draw = varied.draw
        argument = obj.argument(name)
        if isinstance(draw, ListDraw):
            return list(draw.values)
        if isinstance(draw, CustomDraw):
            try:
                functions = scope.functions(
                    draw.code,
                    {"sample": True, "reset_seed": True},
                    stage=obj.stage,
                    part=obj.part,
                    label=f"The sampler of {argument.label.lower()}",
                )
            except BuildError as error:
                problems.extend(
                    StudyProblem(
                        varied=varied.id, field="draw.code", message=p.message
                    )
                    for p in error.problems
                )
                return otherwise
            sampler = _CodeSampler(functions)
            samplers.append(sampler)
            return sampler
        a = draw.a
        if a is None:
            a = values.get((obj.stage, obj.part, name))
            if not isinstance(a, float):
                problems.append(
                    StudyProblem(
                        varied=varied.id,
                        field="draw.a",
                        message=(
                            f"{obj.name} has no number of its own for "
                            f"{argument.label.lower()}: give the first "
                            "number of the draw."
                        ),
                    )
                )
                return otherwise
        if draw.kind == "binomial":
            a = int(a)
        return (a, draw.b, draw.kind)

    def kwargs(obj, *, defaults=None) -> dict:
        defaults = defaults or {}
        return {
            argument.name: given(
                obj, argument.name, defaults.get(argument.name)
            )
            for argument in obj.arguments
            if argument.name not in ("position", "lower_button_position")
        }

    def position(obj, name="position"):
        return given(obj, name, [values[(obj.stage, obj.part, name)]])

    environment_obj = objects[0]
    environment = _Environment(
        built.environment,
        **kwargs(
            environment_obj,
            defaults={
                "wind_velocity_x_factor": (1, 0),
                "wind_velocity_y_factor": (1, 0),
            },
        ),
    )

    rocket_spec = case.rocket
    eccentricity = rocket_spec.eccentricity
    rail_radius = None
    for part in rocket_spec.parts:
        if part.kind == "rail_buttons":
            rail_radius = part.radius
    rocket_obj = find_object(objects, "rocket", None)
    rocket_kwargs = kwargs(
        rocket_obj,
        defaults={
            "power_off_drag_factor": (1, 0),
            "power_on_drag_factor": (1, 0),
        },
    )
    offsets = {
        name: rocket_kwargs.pop(name)
        for name in list(rocket_kwargs)
        if "eccentricity" in name
    }
    rocket = _Rocket(
        built.rocket,
        cm_eccentricity=eccentricity.cm if eccentricity else None,
        rail_buttons_radius=rail_radius,
        **rocket_kwargs,
    )

    motor_obj = find_object(objects, "motor", None)
    motor_kind = case.motor.motor_kind
    if motor_kind == "SOLID":
        motor = _SolidMotor(built.rocket.motor, **kwargs(motor_obj))
    elif motor_kind == "GENERIC":
        motor = _GenericMotor(built.rocket.motor, **kwargs(motor_obj))
    else:
        motor = _FixedMotor(built.rocket.motor)
    rocket.add_motor(motor, position(motor_obj))
    models = [environment, rocket, motor]

    brakes_varied = any(
        v.of.part is not None
        and find_object(objects, "rocket", v.of.part) is not None
        and find_object(objects, "rocket", v.of.part).kind == "air_brakes"
        for v in study.varied
    )
    for obj in objects:
        if obj.stage != "rocket" or obj.part is None:
            continue
        made = built_part(built, obj.part, case)
        if obj.kind == "nose":
            surface = StochasticNoseCone(made, **kwargs(obj))
            rocket.add_nose(surface, position(obj))
        elif obj.rocketpy == "StochasticTrapezoidalFins":
            surface = StochasticTrapezoidalFins(made, **kwargs(obj))
            rocket.add_trapezoidal_fins(surface, position(obj))
        elif obj.kind == "fins":
            surface = StochasticEllipticalFins(made, **kwargs(obj))
            rocket.add_elliptical_fins(surface, position(obj))
        elif obj.kind == "tail":
            surface = StochasticTail(made, **kwargs(obj))
            rocket.add_tail(surface, position(obj))
        elif obj.kind == "rail_buttons":
            surface = StochasticRailButtons(made, **kwargs(obj))
            rocket.set_rail_buttons(
                surface, position(obj, "lower_button_position")
            )
        elif obj.kind == "parachute":
            surface = StochasticParachute(made, **kwargs(obj))
            rocket.add_parachute(surface)
        elif obj.kind == "air_brakes" and brakes_varied:
            surface = StochasticAirBrakes(
                made,
                **kwargs(
                    obj,
                    defaults={
                        "drag_coefficient_curve_factor": (1, 0),
                        "deployment_level": [
                            values[(obj.stage, obj.part, "deployment_level")]
                        ],
                    },
                ),
            )
            rocket.add_air_brakes(surface, None)
        else:
            continue
        models.append(surface)

    # The offsets of the center of pressure and of the thrust: set when the
    # case has them or a study varies them, each pair as RocketPy takes it.
    for which in ("cp", "thrust"):
        has = eccentricity is not None and getattr(eccentricity, which)
        x, y = offsets[f"{which}_eccentricity_x"], offsets[
            f"{which}_eccentricity_y"
        ]
        if has or x is not None or y is not None:
            here = [
                values[("rocket", None, f"{which}_eccentricity_{axis}")]
                for axis in ("x", "y")
            ]
            getattr(rocket, f"add_{which}_eccentricity")(
                x if x is not None else [here[0]],
                y if y is not None else [here[1]],
            )

    flight = _Flight(_NominalFlight(case.flight), **kwargs(objects[-1]))
    models.append(flight)
    if problems:
        raise StudyError(problems)

    paths = {}
    for varied in study.varied:
        obj = find_object(objects, varied.of.stage, varied.of.part)
        argument = obj.argument(varied.of.argument)
        path = (*obj.where, argument.stored)
        if obj.where[:1] == ("aerodynamic_surfaces",) and (
            argument.name == "position"
        ):
            path = (*path, 2)  # RocketPy writes it as the vector (0, 0, z)
        paths[varied.id] = path
    return StochasticCase(
        environment=environment,
        rocket=rocket,
        flight=flight,
        models=models,
        samplers=samplers,
        paths=paths,
    )
