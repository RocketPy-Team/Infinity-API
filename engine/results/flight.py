"""What the Flight page asks of the engine, and what it gets back: what a
flight configuration comes to on the pad, before any flight is solved. That
is the rail, the rocket at launch, the rail exit and the rail phase against
time and against the travel, the exit speed against the rail's length, the
wind at the pad and along and across the rail up the atmosphere, and the
rocket's outline on the rail.

The environment, the motor and the rocket are built as a flight builds them
(``engine.builders``). RocketPy's own ``Flight`` then flies the rail phase
alone, with the flight's solver settings, and is stopped as soon as the
rocket is off the rail: the rail exit is the one the whole flight has. The
flight's events are not built, and the rocket's parachutes are taken off
the rocket before it flies: neither acts on the rail, and neither can make
this slow or fail. The rocket's controllers, sensors and effectors fly as
they would in the flight.

Without an environment the rocket is put on a pad at sea level in the
standard atmosphere, with standard gravity (the gravity the rocket profile's
thrust to weight divides by), and the answer says so.

Units are SI (m, kg, s, N, m/s, m/s^2); angles are in degrees, margins in
calibres.
"""

from __future__ import annotations

import math
import time
import warnings
from typing import Literal, Optional

import numpy as np
from pydantic import BaseModel, Field

from engine.results.motor import Samples, _value
from engine.results.rocket import STANDARD_GRAVITY, _built, _lifts
from engine.specs.common import BuildError, Problem, SpecModel, problem
from engine.specs.environment import EnvironmentSpec
from engine.specs.flight import FlightSpec, StartFromState
from engine.specs.motor import MotorSpec
from engine.specs.rocket import RocketSpec
from engine.views.interface import ApiBaseView

# The pad a flight is profiled on when no environment is given: sea level,
# the standard atmosphere, standard gravity.
ASSUMED_ENVIRONMENT = EnvironmentSpec(elevation=0.0, gravity=STANDARD_GRAVITY)

# How many times the rail phase is sampled at for the curves.
CURVE_POINTS = 200

# A rule of thumb: below this speed off the rail, m/s, the air may not flow
# fast enough over the fins to keep the rocket straight.
RAIL_EXIT_VELOCITY = 15.0

# The rail phase is flown until the first solver step past this long after
# burnout (or after the start, if later), in s of the flight, and never past
# the flight's ``max_time``. On the rail RocketPy keeps a rocket moving at
# the speed it has once the thrust is gone, so one that moves at all leaves
# in the end.
RAIL_TIME_AFTER_BURN_OUT = 30.0

# The most time RocketPy is given to fly the rail phase, in s of the clock.
RAIL_WALL_TIME = 2.0

# How many travels the speed on the rail is given at.
TRAVEL_POINTS = 100

# The exit speed against the rail's length: how many lengths, the first this
# far, in m, past the distance from the nozzle exit to the upper rail button,
# the longest twice the flight's rail length and at least this long, in m.
RAIL_LENGTHS = 25
JUST_OVER = 0.01
LONGEST_RAIL = 10.0
# The rail the speed against the travel is read from is this much longer, in
# m, than the longest one, so that its rail exit is past the longest.
LONG_RAIL_MARGIN = 0.1

# The relative wind is given at this many heights, from the pad up to this
# far above it, in m, or to the environment's ``max_expected_height``.
WIND_POINTS = 60
WIND_HEIGHT = 12000.0


# ---- the request ----


class FlightProfileRequest(SpecModel):
    """A flight configuration to show on the pad, with the rocket and the
    motor it flies. Without ``environment``, a pad at sea level in the
    standard atmosphere with standard gravity."""

    environment: Optional[EnvironmentSpec] = None
    motor: MotorSpec
    rocket: RocketSpec
    flight: FlightSpec


# ---- the profile ----


class RailGeometry(BaseModel):
    """The rail and the rocket on it."""

    # m, and degrees from the ground and from north towards east, as given.
    length: float
    inclination: float
    heading: float
    # False for a rocket without rail buttons: RocketPy then has the whole
    # rail to travel before the rocket is off it.
    has_rail_buttons: bool
    # m. How far the rocket travels along the rail before its upper rail
    # button leaves it (RocketPy's ``Flight.effective_1rl``): the rail
    # length less the distance from the nozzle exit to the upper button,
    # the nozzle exit being at the foot of the rail. The rocket is off the
    # rail there. Negative for a rail shorter than that distance.
    upper_button_travel: float
    # The same for the lower button (RocketPy's ``Flight.effective_2rl``).
    lower_button_travel: float
    # m, along the axis; None without rail buttons.
    nozzle_to_upper_button: Optional[float]
    nozzle_to_lower_button: Optional[float]
    # Degrees, from 0 to 360. The roll RocketPy gives the rocket on the rail
    # so that its rail buttons face the rail (from their angular position);
    # 0 without rail buttons. None for a start from a given state, whose
    # own attitude RocketPy takes.
    initial_roll: Optional[float]


class LaunchFigures(BaseModel):
    """The rocket at ignition (the motor's burn start time), on the pad. A
    figure is None when RocketPy gives no finite value for it. Thrusts are
    the motor's, plus the pressure thrust at the pad for a motor given a
    reference pressure, as the rail's equations take them."""

    # kg, the rocket with its motor and propellant (RocketPy's
    # ``total_mass``).
    mass: Optional[float]
    # m/s^2, at the pad's elevation as the environment gives it.
    gravity: Optional[float]
    # N: the mass times that gravity, and its share along the rail (what the
    # thrust must pass before the rocket moves).
    weight: Optional[float]
    weight_along_rail: Optional[float]
    # N. A thrust curve often starts at 0 N, so the average and the largest
    # thrust are given too.
    thrust_at_ignition: Optional[float]
    average_thrust: Optional[float]
    max_thrust: Optional[float]
    # The average thrust over the weight.
    thrust_to_weight: Optional[float]
    # Calibres, at Mach 0 (RocketPy's ``static_margin``). None when nothing
    # on the rocket makes lift.
    static_margin: Optional[float]


class RailExit(BaseModel):
    """The rocket the moment its upper rail button leaves the rail."""

    # s of the flight (RocketPy's ``out_of_rail_time``).
    time: float
    # m/s, its speed (RocketPy's ``out_of_rail_velocity``).
    velocity: float
    # m/s^2, along the rail, as the rail's equations give it there.
    acceleration: float
    # N, as in ``LaunchFigures``.
    thrust: float
    # Calibres. At Mach 0 (RocketPy's ``static_margin``) and at the Mach
    # number of the rail exit (RocketPy's ``out_of_rail_stability_margin``).
    # None when nothing on the rocket makes lift.
    static_margin: Optional[float]
    stability_margin: Optional[float]
    # m from the launch point, where RocketPy finds the exit: the rail's
    # ``upper_button_travel``, to within the few mm RocketPy's search for
    # the moment of the exit leaves.
    travel: float
    # m/s. The wind at the height of the rail's top (the pad's elevation
    # plus the rail's length times the sine of its inclination), along the
    # rail's heading on the ground: positive for a tailwind, which blows the
    # way the rail leans. And across that heading: positive for a wind from
    # the left of it, looking along it, which blows to the right. Both 0
    # without an environment.
    wind_along: float
    wind_across: float
    # Degrees, between the rocket's axis and the air flowing past it at the
    # rail exit: the wind at the height of the exit less the rocket's
    # velocity. It is RocketPy's ``Flight.angle_of_attack`` at the exit
    # time, worked out with RocketPy's own formula on the exit's row alone,
    # from the flight's state there (RocketPy's own works it out at every
    # row, which takes longer than the rail phase). None when it is not
    # finite.
    angle_of_attack: Optional[float]


class RailCurves(BaseModel):
    """The rail phase against ``time``: up to 200 times in s, evenly spaced
    from the start of the flight to the rail exit, every list as long as
    ``time``. Between RocketPy's own steps the state is interpolated with
    their derivatives (cubic Hermite); the last sample is the rail exit."""

    time: list[float]
    # m from the launch point.
    travel: list[float]
    # m/s.
    velocity: list[float]
    # m/s^2, along the rail, as the rail's equations give it. None where
    # RocketPy gives no finite value.
    acceleration: Samples
    # N, as in ``LaunchFigures``.
    thrust: Samples


class PadWind(BaseModel):
    """The wind at the pad: the environment's at the site's elevation, its
    wind gust included."""

    # m/s.
    speed: float
    # Degrees from north towards east: where the wind comes from, as weather
    # reports give it, and where it blows to. RocketPy's ``wind_heading`` is
    # where it blows to, the angle of RocketPy's ``wind_velocity_x`` (east)
    # and ``wind_velocity_y`` (north) from north, and its
    # ``wind_direction`` is the heading less 180. Both are worked out here
    # from those two velocities with RocketPy's own
    # ``calculate_wind_heading`` and ``convert_wind_heading_to_direction``,
    # as the environment profile does: ``add_wind_gust`` leaves RocketPy's
    # ``wind_direction`` as it was before the gust. None when calm.
    direction: Optional[float]
    heading: Optional[float]
    # m/s, towards the east and towards the north (RocketPy's
    # ``wind_velocity_x`` and ``wind_velocity_y``).
    east: float
    north: float


class RocketOutline(BaseModel):
    """What the side view needs to draw the rocket on the rail to scale.
    Positions are m along the axis from the nose cone's tip towards the
    tail, whichever way the rocket's own coordinates run. Without a nose
    cone they are from the part nearest the nose."""

    # m. From the nose cone's tip to the aft-most of the tails, the fins and
    # the nozzle (RocketPy's ``length``), or the spec's when it gives one.
    # Without a nose cone, or without anything aft, from the part nearest
    # the nose to the one farthest from it.
    length: float
    # m (RocketPy's ``radius``).
    radius: float
    # The nozzle exit (RocketPy's ``nozzle_position``).
    nozzle_from_nose: float
    # The rail buttons, as RocketPy places them on the rail; None without
    # rail buttons.
    upper_button_from_nose: Optional[float]
    lower_button_from_nose: Optional[float]
    # At ignition, with the motor and its propellant (RocketPy's
    # ``center_of_mass``). None when RocketPy gives no finite value.
    center_of_mass_from_nose: Optional[float]


class FlightProfile(ApiBaseView):
    """What a flight configuration comes to on the pad, before any flight is
    solved. ``problems`` are on the flight stage, on the field of the flight
    configuration they are about: errors for what keeps the rocket from
    leaving the rail as it should, warnings for what a person should see."""

    message: str = "Flight profile"
    problems: list[Problem] = Field(default_factory=list)
    # True when no environment was given: the pad is then at sea level, in
    # the standard atmosphere, with standard gravity.
    environment_assumed: bool
    # Where the flight starts, as RocketPy decides it: on the rail, or in
    # free flight (a start from a given state past the rail's end).
    start: Literal["rail", "free_flight"]
    # False for a flight that starts in free flight: it has no rail phase,
    # and ``rail_exit`` and ``curves`` are None.
    rail_phase: bool
    # True when the rail exit and the curves come from RocketPy's own flight
    # of the rail phase. The engine does not estimate them: when RocketPy
    # cannot give them, they are None, this is False and a problem says why.
    exact: bool
    rail: RailGeometry
    launch: LaunchFigures
    rail_exit: Optional[RailExit] = None
    curves: Optional[RailCurves] = None
    # None when no environment was given.
    wind: Optional[PadWind] = None
    # Rows of [rail length m, exit speed m/s]: the speed the rocket would
    # leave the rail at were the rail that long, everything else the same,
    # for 25 lengths. The first is 1 cm longer than the distance from the
    # nozzle exit to the upper rail button, the others evenly spaced up to
    # twice the flight's rail length, or 10 m if that is longer. On the
    # rail the rocket moves along one line, so the speeds are read from
    # one RocketPy flight of a rail a little longer than the longest, at
    # the travel each length leaves to its upper button. Lengths that
    # rocket does not reach (one the clock or the time after burnout
    # stops), or that a start from a given state is already past, are left
    # out. None for a flight without a rail phase, and for one RocketPy
    # gives no rail exit for, unless that is because the rail is too short.
    exit_against_rail_length: Optional[list[list[float]]] = None
    # Rows of [travel m, speed m/s] of this flight's rail phase: 100 travels
    # evenly spaced from where it starts to the rail exit, the speed found
    # as in ``curves``. The last row is the rail exit. None without a rail
    # exit.
    speed_against_travel: Optional[list[list[float]]] = None
    # Rows of [height above sea level m, wind along m/s, wind across m/s]:
    # 60 heights evenly spaced from the pad's elevation up to 12 000 m
    # above it, or to the environment's ``max_expected_height`` if lower.
    # Along and across the rail's heading, as ``RailExit`` gives them at
    # the rail's top. None when no environment was given.
    wind_profile: Optional[list[list[float]]] = None
    rocket_outline: RocketOutline


# ---- the profile, worked out ----


def flight_profile(
    flight_spec: FlightSpec,
    rocket_spec: RocketSpec,
    motor_spec: MotorSpec,
    environment_spec: Optional[EnvironmentSpec] = None,
) -> FlightProfile:
    """The profile the page shows for ``flight_spec`` with the rocket, the
    motor and the environment (None: the assumed one).

    Raises :class:`BuildError` for an environment, a motor or a rocket that
    cannot be built, with their problems on their own stages, as the
    environment, the motor and the rocket profiles give them.
    """
    assumed = environment_spec is None
    environment, motor, rocket = _build(
        ASSUMED_ENVIRONMENT if assumed else environment_spec,
        motor_spec,
        rocket_spec,
    )

    with np.errstate(all="ignore"), warnings.catch_warnings():
        warnings.simplefilter("ignore")
        start = rail_start(flight_spec, rocket, environment)
        rail = rail_geometry(flight_spec, rocket)
        launch = launch_figures(rocket, motor, environment, flight_spec)
        problems = _setup_problems(flight_spec, motor_spec, rail)
        profile = FlightProfile(
            problems=problems,
            environment_assumed=assumed,
            start=start,
            rail_phase=start == "rail",
            exact=False,
            rail=rail,
            launch=launch,
            wind=None if assumed else pad_wind(environment),
            wind_profile=(
                None
                if assumed
                else wind_profile(environment, flight_spec.heading)
            ),
            rocket_outline=rocket_outline(rocket, motor),
        )
        if start != "rail":
            return profile
        if rail.upper_button_travel <= 0:
            # The rocket does not leave this rail, but would a longer one.
            return profile.model_copy(
                update={
                    "exit_against_rail_length": exit_against_rail_length(
                        flight_spec, motor_spec, rocket, motor, environment
                    )
                }
            )
        return _with_rail_phase(
            profile, flight_spec, motor_spec, rocket, motor, environment
        )


def _build(environment_spec, motor_spec, rocket_spec):
    """The environment, the motor and the rocket, built as the case builds
    them. The problems of all three come back together; a rocket waits for
    its motor's."""
    from engine.builders.code import CodeScope
    from engine.builders.environment import build_environment
    from engine.builders.motor import build_motor
    from engine.builders.rocket import build_rocket

    problems: list[Problem] = []

    def attempt(stage, what, build):
        try:
            return _built(stage, what, build)
        except BuildError as error:
            problems.extend(error.problems)
            return None

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        environment = attempt(
            "environment",
            "this environment",
            lambda: build_environment(environment_spec),
        )
        motor = attempt("motor", "this motor", lambda: build_motor(motor_spec))
        rocket = None
        if motor is not None:
            rocket = attempt(
                "rocket",
                "this rocket",
                lambda: build_rocket(rocket_spec, motor, CodeScope()),
            )
    if problems:
        raise BuildError(problems)
    return environment, motor, rocket


def _button_positions(rocket):
    """The nozzle exit and the upper and lower rail buttons along the
    rocket's axis, as RocketPy's ``Flight.effective_1rl`` and
    ``effective_2rl`` find them: the upper button is the lower one's
    position plus the distance between them towards the nose. Without rail
    buttons both are the nozzle exit. Also the rail buttons, or None."""
    nozzle = rocket.nozzle_position
    try:
        buttons = rocket.rail_buttons[0]
    except IndexError:
        return nozzle, nozzle, nozzle, None
    # pylint: disable-next=protected-access
    upper = buttons.component.buttons_distance * rocket._csys
    upper += buttons.position.z
    return nozzle, upper, buttons.position.z, buttons


def rail_start(spec: FlightSpec, rocket, environment) -> str:
    """Where the flight starts, as RocketPy's ``Flight`` decides it: a start
    from a given state at least the upper button's travel from the launch
    point is in free flight, any other on the rail."""
    if not isinstance(spec.start, StartFromState):
        return "rail"
    from engine.builders.flight import initial_solution

    nozzle, upper, _, _ = _button_positions(rocket)
    travel = spec.rail_length - abs(nozzle - upper)
    state = initial_solution(spec.start, environment)
    out = (
        state[1] ** 2 + state[2] ** 2 + (state[3] - environment.elevation) ** 2
        >= travel**2
    )
    return "free_flight" if out else "rail"


def rail_geometry(spec: FlightSpec, rocket) -> RailGeometry:
    nozzle, upper, lower, buttons = _button_positions(rocket)
    roll: Optional[float] = None
    if not isinstance(spec.start, StartFromState):
        # RocketPy's ``Flight`` turns the rocket by the buttons' angular
        # position, the other way round for a rocket measured nose to tail.
        roll = 0.0
        if buttons is not None:
            angle = buttons.component.angular_position_rad
            # pylint: disable-next=protected-access
            phi = angle if rocket._csys == 1 else 2 * np.pi - angle
            roll = math.degrees(phi) % 360
    has_buttons = buttons is not None
    return RailGeometry(
        length=spec.rail_length,
        inclination=spec.inclination,
        heading=spec.heading,
        has_rail_buttons=has_buttons,
        upper_button_travel=float(spec.rail_length - abs(nozzle - upper)),
        lower_button_travel=float(spec.rail_length - abs(nozzle - lower)),
        nozzle_to_upper_button=(
            float(abs(nozzle - upper)) if has_buttons else None
        ),
        nozzle_to_lower_button=(
            float(abs(nozzle - lower)) if has_buttons else None
        ),
        initial_roll=roll,
    )


def launch_figures(
    rocket, motor, environment, spec: FlightSpec
) -> LaunchFigures:
    start = float(motor.burn_start_time)
    mass = _value(lambda: rocket.total_mass(start))
    gravity = _value(
        lambda: environment.gravity.get_value_opt(environment.elevation)
    )
    weight = None if mass is None or gravity is None else mass * gravity
    along = math.sin(math.radians(spec.inclination))
    extra = _pressure_thrust(motor, environment, environment.elevation)
    average = _value(lambda: motor.average_thrust + extra)
    return LaunchFigures(
        mass=mass,
        gravity=gravity,
        weight=weight,
        weight_along_rail=None if weight is None else weight * along,
        thrust_at_ignition=_value(
            lambda: _thrust(motor, environment, start, environment.elevation)
        ),
        average_thrust=average,
        max_thrust=_value(lambda: max(motor.max_thrust + extra, 0.0)),
        thrust_to_weight=(
            average / weight if average is not None and weight else None
        ),
        static_margin=(
            _value(lambda: rocket.static_margin(start))
            if _lifts(rocket, 0.0)
            else None
        ),
    )


def _wind(environment, z: float) -> tuple[float, float]:
    """The wind at the height ``z`` above sea level, m/s, towards the east
    and towards the north (RocketPy's ``wind_velocity_x`` and
    ``wind_velocity_y``)."""
    return (
        float(environment.wind_velocity_x.get_value(z)),
        float(environment.wind_velocity_y.get_value(z)),
    )


def along_and_across(
    east: float, north: float, heading: float
) -> tuple[float, float]:
    """A wind towards ``east`` and ``north``, m/s, along a rail heading
    ``heading`` degrees from north towards east (positive for a tailwind)
    and across it (positive for a wind from the left, looking along it)."""
    h = math.radians(heading)
    return (
        east * math.sin(h) + north * math.cos(h),
        east * math.cos(h) - north * math.sin(h),
    )


def pad_wind(environment) -> PadWind:
    from engine.results.environment import CALM, wind_speed_and_direction

    east, north = _wind(environment, float(environment.elevation))
    speed, direction = wind_speed_and_direction([east], [north])
    calm = float(speed[0]) < CALM
    return PadWind(
        speed=float(speed[0]),
        direction=None if calm else float(direction[0]),
        heading=None if calm else (float(direction[0]) + 180) % 360,
        east=east,
        north=north,
    )


def wind_profile(environment, heading: float) -> list[list[float]]:
    elevation = float(environment.elevation)
    top = min(elevation + WIND_HEIGHT, float(environment.max_expected_height))
    heights = (
        np.linspace(elevation, top, WIND_POINTS)
        if top > elevation
        else np.array([elevation])
    )
    rows = []
    for z in heights:
        along, across = along_and_across(*_wind(environment, z), heading)
        rows.append([float(z), along, across])
    return rows


def rocket_outline(rocket, motor) -> RocketOutline:
    """The outline from the built rocket, with what the rocket profile
    takes for its figures and its drawing: RocketPy's ``length``,
    ``radius``, ``nozzle_position`` and ``center_of_mass``, the reach of
    the aerodynamic surfaces, and the rail buttons as the rail takes
    them."""
    from rocketpy import NoseCone

    from engine.results.rocket import _surfaces_reach

    # pylint: disable-next=protected-access
    csys = rocket._csys
    nozzle, upper, lower, buttons = _button_positions(rocket)
    reach = [*_surfaces_reach(rocket), float(nozzle)]
    tips = [
        float(position.z)
        for surface, position in rocket.aerodynamic_surfaces
        if isinstance(surface, NoseCone)
    ]
    # Nearest the nose: the largest position for "tail_to_nose", the
    # smallest for "nose_to_tail".
    nose = max(tips or reach, key=lambda x: csys * x)

    def from_nose(x: Optional[float]) -> Optional[float]:
        return None if x is None else float(csys * (nose - x))

    length = _value(lambda: rocket.length)
    if not length:
        length = max(from_nose(x) for x in reach)
    has_buttons = buttons is not None
    start = float(motor.burn_start_time)
    return RocketOutline(
        length=length,
        radius=float(rocket.radius),
        nozzle_from_nose=from_nose(float(nozzle)),
        upper_button_from_nose=from_nose(upper) if has_buttons else None,
        lower_button_from_nose=from_nose(lower) if has_buttons else None,
        center_of_mass_from_nose=from_nose(
            _value(lambda: rocket.center_of_mass(start))
        ),
    )


def _pressure_thrust(motor, environment, z: float) -> float:
    """RocketPy's pressure thrust of ``motor`` at the height ``z``: 0 for a
    motor without a reference pressure."""
    return float(motor.pressure_thrust(environment.pressure.get_value_opt(z)))


def _thrust(motor, environment, t: float, z: float) -> float:
    """The thrust at ``t`` and the height ``z`` as the rail's equations take
    it: the motor's, plus its pressure thrust, never below 0."""
    return max(
        float(motor.thrust.get_value_opt(t))
        + _pressure_thrust(motor, environment, z),
        0.0,
    )


def _setup_problems(
    spec: FlightSpec, motor_spec: MotorSpec, rail: RailGeometry
) -> list[Problem]:
    """What is wrong with the configuration before anything flies."""
    found: list[Problem] = []
    if rail.upper_button_travel <= 0:
        distance = rail.nozzle_to_upper_button or 0.0
        found.append(
            problem(
                "flight",
                f"The rail is {spec.rail_length:g} m long, no longer than "
                f"the {distance:.3g} m from the nozzle exit to the upper "
                "rail button, so the rocket would be off the rail before it "
                f"moves: make the rail longer than {distance:.3g} m.",
                field="rail_length",
            )
        )
    if (
        spec.equations_of_motion == "solid_propulsion"
        and motor_spec.motor_kind != "SOLID"
    ):
        found.append(
            problem(
                "flight",
                "The solid propulsion equations of motion hold only for a "
                f"solid motor, and this is a {motor_spec.motor_kind.lower()} "
                "motor: choose the standard equations.",
                field="equations_of_motion",
            )
        )
    return found


def _with_rail_phase(
    profile: FlightProfile,
    spec: FlightSpec,
    motor_spec: MotorSpec,
    rocket,
    motor,
    environment,
) -> FlightProfile:
    """``profile`` with the rail exit and the curves of RocketPy's flight of
    the rail phase, or with a problem saying why there are none."""
    problems = list(profile.problems)
    begin = spec.start.time if isinstance(spec.start, StartFromState) else 0.0
    cap = max(float(motor.burn_out_time), begin) + RAIL_TIME_AFTER_BURN_OUT
    try:
        flight, late = fly_rail_phase(
            spec, motor_spec, rocket, environment, cap
        )
    except BuildError as error:
        return profile.model_copy(
            update={"problems": problems + error.problems}
        )

    rows = flight.solution.canonical_array
    if len(flight.out_of_rail_state) == 1:  # still on the rail
        problems.append(
            _no_rail_exit(spec, profile, rows[-1], environment, motor, late)
        )
        return profile.model_copy(update={"problems": problems})

    rail_rows = rows[: flight.out_of_rail_time_index + 1]
    phase = _RailPhase(flight, rail_rows)
    exit_time = float(rail_rows[-1][0])
    lifts = _lifts(rocket, 0.0)
    top = environment.elevation + spec.rail_length * math.sin(
        math.radians(spec.inclination)
    )
    along, across = along_and_across(*_wind(environment, top), spec.heading)
    rail_exit = RailExit(
        time=exit_time,
        velocity=phase.speed(rail_rows[-1]),
        acceleration=phase.acceleration(rail_rows[-1]),
        thrust=_thrust(motor, environment, exit_time, rail_rows[-1][3]),
        static_margin=(
            _value(lambda: rocket.static_margin(exit_time)) if lifts else None
        ),
        stability_margin=(
            _value(lambda: flight.out_of_rail_stability_margin)
            if lifts
            else None
        ),
        travel=phase.travel(rail_rows[-1], environment),
        wind_along=along,
        wind_across=across,
        angle_of_attack=_value(
            lambda: _angle_of_attack(rail_rows[-1], environment)
        ),
    )
    problems += _rail_exit_problems(
        rail_exit, phase, motor, environment, begin
    )
    return profile.model_copy(
        update={
            "problems": problems,
            "exact": True,
            "rail_exit": rail_exit,
            "curves": phase.curves(motor, environment),
            "speed_against_travel": phase.speed_against_travel(
                rail_exit, environment
            ),
            "exit_against_rail_length": exit_against_rail_length(
                spec, motor_spec, rocket, motor, environment
            ),
        }
    )


def _angle_of_attack(row, environment) -> float:
    """RocketPy's ``Flight.angle_of_attack``, degrees, worked out as it
    works it out but at the one ``row`` alone: the angle between the
    rocket's axis (its attitude vector, from the row's quaternion) and the
    free stream, the wind at the row's height less the rocket's velocity.
    RocketPy's own works it out at every row of the flight, which takes
    longer than flying the rail phase."""
    e0, e1, e2, e3 = row[7:11]
    axis = np.array(
        [
            2 * (e1 * e3 + e0 * e2),
            2 * (e2 * e3 - e0 * e1),
            1 - 2 * (e1**2 + e2**2),
        ]
    )
    east, north = _wind(environment, float(row[3]))
    stream = np.array([east, north, 0.0]) - np.asarray(row[4:7], dtype=float)
    speed = float(np.linalg.norm(stream))
    if speed <= 1e-6:
        return 0.0
    along = float(np.clip(-axis @ stream / speed, -1, 1))
    return math.degrees(math.acos(along))


def exit_against_rail_length(
    spec: FlightSpec, motor_spec: MotorSpec, rocket, motor, environment
) -> Optional[list[list[float]]]:
    """The rows of ``FlightProfile.exit_against_rail_length``, from one
    RocketPy flight of the rail phase on a rail longer than the longest."""
    nozzle, upper, _, _ = _button_positions(rocket)
    distance = float(abs(nozzle - upper))
    longest = max(2 * spec.rail_length, LONGEST_RAIL)
    if longest <= distance + JUST_OVER:
        return None
    lengths = np.concatenate(
        [
            [distance + JUST_OVER],
            np.linspace(distance, longest, RAIL_LENGTHS)[1:],
        ]
    )
    begin = spec.start.time if isinstance(spec.start, StartFromState) else 0.0
    cap = max(float(motor.burn_out_time), begin) + RAIL_TIME_AFTER_BURN_OUT
    long_rail = spec.model_copy(
        update={"rail_length": longest + LONG_RAIL_MARGIN}
    )
    try:
        flight, _ = fly_rail_phase(
            long_rail, motor_spec, rocket, environment, cap
        )
    except BuildError:
        return None
    rows = flight.solution.canonical_array
    if len(flight.out_of_rail_state) > 1:
        rows = rows[: flight.out_of_rail_time_index + 1]
    phase = _RailPhase(flight, rows)
    speeds = phase.speeds_at(lengths - distance, environment)
    return [
        [float(length), speed]
        for length, speed in zip(lengths, speeds)
        if speed is not None
    ] or None


def fly_rail_phase(
    spec: FlightSpec, motor_spec: MotorSpec, rocket, environment, cap: float
):
    """RocketPy's ``Flight`` of ``spec``'s rail phase, stopped right after
    the rocket is off the rail, at the end of the first solver step past
    ``cap`` s of the flight, or after ``RAIL_WALL_TIME`` s of the clock,
    whichever comes first. Returns the flight and whether the clock stopped
    it. The flight's ``max_time`` is kept, so RocketPy's steps, and the rail
    exit, are those of the whole flight.

    It is flown without the flight's events and without the rocket's
    parachutes (taken off ``rocket``, which is built for this alone). The
    equations of motion past the rail are the standard ones when the solid
    propulsion ones are asked of a motor that is not solid.

    Raises :class:`BuildError` when RocketPy cannot fly it, with the user's
    code's own problem when that is what failed.
    """
    from rocketpy import Event

    from engine.builders.flight import solve_flight

    deadline = time.perf_counter() + RAIL_WALL_TIME
    late = []

    def stop(context):
        # The rail exit starts RocketPy's "free_flight" phase.
        if context.phase_name == "free_flight" or context.time > cap:
            context.commands.terminate_flight()
        elif time.perf_counter() > deadline:
            late.append(True)
            context.commands.terminate_flight()

    equations = spec.equations_of_motion
    if equations == "solid_propulsion" and motor_spec.motor_kind != "SOLID":
        equations = "standard"
    rail_only = spec.model_copy(
        update={
            "events": [],
            "terminate_on_apogee": False,
            "equations_of_motion": equations,
        }
    )
    rocket.parachutes = []
    flight = solve_flight(
        rail_only,
        rocket,
        environment,
        [Event(stop, name="End of the rail phase", priority=4)],
    )
    return flight, bool(late)


class _RailPhase:
    """RocketPy's rows of the rail phase (time and the 13 states), with
    their derivatives from RocketPy's rail equations."""

    def __init__(self, flight, rows: np.ndarray):
        self.flight = flight
        # A row repeated at the same time is kept once.
        keep = np.concatenate([[True], np.diff(rows[:, 0]) > 0])
        self.rows = rows[keep]
        self.slopes = np.array([self._derivative(row) for row in self.rows])

    def _derivative(self, row) -> np.ndarray:
        return np.asarray(
            self.flight.udot_rail1(float(row[0]), list(row[1:])), dtype=float
        )

    def speed(self, row) -> float:
        return float(np.linalg.norm(row[4:7]))

    def acceleration(self, row) -> float:
        return float(np.linalg.norm(self._derivative(row)[3:6]))

    def travel(self, row, environment) -> float:
        """From the launch point, as RocketPy measures the rail exit."""
        x, y, z = row[1:4]
        return float(math.sqrt(x**2 + y**2 + (z - environment.elevation) ** 2))

    def at(self, times: np.ndarray) -> np.ndarray:
        """Rows at ``times`` inside the phase: position and velocity
        interpolated with their derivatives, the attitude and the rates, which
        do not change on the rail, as they start."""
        from scipy.interpolate import CubicHermiteSpline

        if len(self.rows) == 1:
            found = np.repeat(self.rows[:1], len(times), axis=0)
            found[:, 0] = times
            return found
        spline = CubicHermiteSpline(
            self.rows[:, 0], self.rows[:, 1:7], self.slopes[:, :6]
        )
        found = np.repeat(self.rows[:1], len(times), axis=0)
        found[:, 0] = times
        found[:, 1:7] = spline(times)
        return found

    def speeds_at(
        self, travels: np.ndarray, environment
    ) -> list[Optional[float]]:
        """The speed, m/s, the first time the rocket is ``travels`` m from
        the launch point, found as in ``at``. The travel against time is
        interpolated with its rate (cubic Hermite), read backwards from 16
        times in each of RocketPy's steps, and the moment it reaches each
        travel brought closer with two Newton steps. None for a travel
        outside the phase."""
        from scipy.interpolate import CubicHermiteSpline

        travels = np.asarray(travels, dtype=float)
        times = self.rows[:, 0]
        offsets = self.rows[:, 1:4] - [0.0, 0.0, environment.elevation]
        velocities = self.rows[:, 4:7]
        reached = np.linalg.norm(offsets, axis=1)
        inside = (travels >= reached[0] - 1e-9) & (travels <= reached[-1])
        if len(times) == 1:
            return [
                float(self.speed(self.rows[0])) if i else None for i in inside
            ]
        # How fast the travel grows: the speed away from the launch point,
        # the whole speed at it.
        with np.errstate(all="ignore"):
            rates = np.where(
                reached > 0,
                np.sum(offsets * velocities, axis=1) / reached,
                np.linalg.norm(velocities, axis=1),
            )
        spline = CubicHermiteSpline(times, reached, rates)
        rate = spline.derivative()
        dense = np.concatenate(
            [
                np.linspace(a, b, 16, endpoint=False)
                for a, b in zip(times[:-1], times[1:])
            ]
            + [times[-1:]]
        )
        # Never back: the first time each travel is reached.
        along = np.maximum.accumulate(spline(dense))
        targets = np.clip(travels, reached[0], reached[-1])
        moments = np.interp(targets, along, dense)
        with np.errstate(all="ignore"):
            for _ in range(2):
                step = (spline(moments) - targets) / rate(moments)
                step = np.where(np.isfinite(step), step, 0.0)
                moments = np.clip(moments - step, times[0], times[-1])
        rows = self.at(moments)
        return [self.speed(row) if i else None for row, i in zip(rows, inside)]

    def speed_against_travel(
        self, rail_exit: RailExit, environment
    ) -> list[list[float]]:
        start = self.travel(self.rows[0], environment)
        travels = np.linspace(start, rail_exit.travel, TRAVEL_POINTS)
        rows = [
            [float(travel), speed]
            for travel, speed in zip(
                travels[:-1], self.speeds_at(travels[:-1], environment)
            )
            if speed is not None
        ]
        return rows + [[rail_exit.travel, rail_exit.velocity]]

    def curves(self, motor, environment) -> RailCurves:
        first, last = float(self.rows[0][0]), float(self.rows[-1][0])
        count = CURVE_POINTS if last > first else 1
        times = np.linspace(first, last, count)
        rows = self.at(times)
        # The ends are RocketPy's own rows.
        rows[0], rows[-1] = self.rows[0], self.rows[-1]
        return RailCurves(
            time=[float(t) for t in times],
            travel=[self.travel(row, environment) for row in rows],
            velocity=[self.speed(row) for row in rows],
            acceleration=[_value(lambda: self.acceleration(r)) for r in rows],
            thrust=[
                _value(lambda: _thrust(motor, environment, r[0], r[3]))
                for r in rows
            ],
        )


def _rail_exit_problems(
    rail_exit: RailExit, phase: _RailPhase, motor, environment, begin: float
) -> list[Problem]:
    found: list[Problem] = []
    out = float(motor.burn_out_time)
    if rail_exit.time > out >= begin:
        (row,) = phase.at(np.array([out]))
        found.append(
            problem(
                "flight",
                "The rocket is still on the rail when its motor burns out at "
                f"{out:.2f} s, {phase.travel(row, environment):.2f} m along "
                f"it at {phase.speed(row):.1f} m/s. RocketPy keeps it sliding "
                f"at that speed until it leaves at {rail_exit.time:.2f} s, "
                "but a real rocket would slow down and fall back: use a "
                "stronger motor or a lighter rocket.",
                field="rail_length",
            )
        )
    if rail_exit.velocity < RAIL_EXIT_VELOCITY:
        found.append(
            problem(
                "flight",
                f"The rocket leaves the rail at {rail_exit.velocity:.1f} m/s. "
                f"A rule of thumb asks for about {RAIL_EXIT_VELOCITY:g} m/s "
                "or more, so that the air flows fast enough over the fins "
                "to keep the rocket straight: a longer rail, a stronger "
                "motor or a lighter rocket gives more.",
                field="rail_length",
                severity="warning",
            )
        )
    return found


def _no_rail_exit(
    spec: FlightSpec,
    profile: FlightProfile,
    row,
    environment,
    motor,
    late: bool,
) -> Problem:
    """Why the rocket is still on the rail where RocketPy stopped: the
    clock, a thrust that never lifts it, the flight's maximum time, or the
    simulated time allowed after burnout."""
    if late:
        return problem(
            "flight",
            f"RocketPy took more than {RAIL_WALL_TIME:g} s to fly the rail "
            "phase, so it was stopped before the rocket left the rail: the "
            "rail exit is not known.",
        )
    launch = profile.launch
    speed = float(np.linalg.norm(row[4:7]))
    weight = launch.weight_along_rail
    if (
        speed == 0
        and launch.max_thrust is not None
        and weight is not None
        and launch.max_thrust <= weight
    ):
        return problem(
            "flight",
            "The motor's thrust never lifts the rocket off the rail: its "
            f"largest thrust, {launch.max_thrust:.0f} N, is not more than "
            f"the rocket's weight along the rail, {weight:.0f} N at "
            "ignition. Use a stronger motor or a lighter rocket.",
        )
    x, y, z = row[1:4]
    travel = math.sqrt(x**2 + y**2 + (z - environment.elevation) ** 2)
    at_max_time = float(row[0]) >= spec.max_time
    if at_max_time:
        within = f"within the flight's maximum time, {spec.max_time:g} s"
    elif isinstance(spec.start, StartFromState) and spec.start.time > float(
        motor.burn_out_time
    ):
        within = f"within {RAIL_TIME_AFTER_BURN_OUT:g} s of its start"
    else:
        within = f"within {RAIL_TIME_AFTER_BURN_OUT:g} s of burnout"
    return problem(
        "flight",
        f"The rocket does not leave the rail {within}: it has travelled "
        f"{travel:.2f} m of the {profile.rail.upper_button_travel:.2f} m to "
        f"the rail's end, at {speed:.2f} m/s. Use a stronger motor or a "
        "lighter rocket.",
        field="max_time" if at_max_time else None,
    )
