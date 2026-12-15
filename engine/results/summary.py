"""The Summary of a solved flight: every single number, typed.

``summarize(flight)`` reads a solved ``rocketpy.Flight`` the way
``rocketpy/prints/flight_prints.py`` prints it, and returns it as values a
page can show and Compare can subtract (DECISIONS.md 7.2, 7.5, 12.7):

- ``events``: the state of the flight at rail departure, burnout, apogee,
  each parachute fully open and impact, with the same quantities at every
  event;
- ``maxima``: the largest values, each with its time;
- ``stability``: the pitch and yaw margins, and the pitch oscillation;
- ``rail``: the launch rail and the rail button loads;
- ``parachutes``: when each one was ejected and opened;
- ``activity``: what the controllers, sensors and flight events did;
- ``solver``: how much work the integration took.

Values are in base SI (m, s, m/s, Pa, J, N), angles in degrees as RocketPy
gives them, margins in calibers, frequencies in Hz. A value that does not
apply, or that this RocketPy does not compute, is ``None``.
"""

from __future__ import annotations

import math
from typing import Callable, Optional

import numpy as np
from pydantic import BaseModel, Field
from rocketpy.tools import unique_names

# What a read of a RocketPy attribute may raise when the value does not
# exist for this flight or this RocketPy: the value is then ``None``.
_MISSING = (
    AttributeError,
    IndexError,
    KeyError,
    TypeError,
    ValueError,
    ZeroDivisionError,
)

_TWO_PI = 2 * math.pi


# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------


class EventState(BaseModel):
    """The state of the flight at one event. Every event carries the same
    quantities; one that means nothing at this event is ``None``."""

    key: str = Field(
        description=(
            "Stable key: rail_departure, burnout, apogee, "
            "parachute:<name> or impact."
        )
    )
    name: str = Field(description="The event, for people.")
    time: float = Field(description="Time of the event, s.")
    altitude_asl: Optional[float] = Field(
        description="Altitude above sea level, m."
    )
    height_agl: Optional[float] = Field(
        description="Height above the launch site, m."
    )
    x: Optional[float] = Field(description="East of the pad (x), m.")
    y: Optional[float] = Field(description="North of the pad (y), m.")
    speed: Optional[float] = Field(description="Speed, m/s.")
    free_stream_speed: Optional[float] = Field(
        description="Speed of the air past the rocket, m/s."
    )
    vertical_velocity: Optional[float] = Field(
        description="Vertical velocity, positive up, m/s."
    )
    mach_number: Optional[float] = Field(description="Mach number.")
    acceleration: Optional[float] = Field(
        description="Magnitude of the acceleration, m/s²."
    )
    angle_of_attack: Optional[float] = Field(
        description="Angle of attack, degrees. None after apogee."
    )
    stability_margin: Optional[float] = Field(
        description="Stability margin, calibers. None after apogee."
    )
    thrust_to_weight: Optional[float] = Field(
        description="Thrust-to-weight ratio. None once the motor burnt out."
    )
    reynolds_number: Optional[float] = Field(description="Reynolds number.")
    dynamic_pressure: Optional[float] = Field(
        description="Dynamic pressure, Pa."
    )
    kinetic_energy: Optional[float] = Field(description="Kinetic energy, J.")
    drift: Optional[float] = Field(
        description="Horizontal distance from the pad, m."
    )
    bearing: Optional[float] = Field(
        description="Bearing from the pad, degrees from north."
    )
    latitude: Optional[float] = Field(description="Latitude, degrees.")
    longitude: Optional[float] = Field(description="Longitude, degrees.")


class Extreme(BaseModel):
    """The largest value of a quantity over the flight, and when."""

    key: str
    label: str
    unit: str = Field(description="Unit of value; empty if it has none.")
    value: Optional[float] = None
    time: Optional[float] = Field(default=None, description="s.")


class MarginSummary(BaseModel):
    """The stability margin of one plane, in calibers."""

    ignition: Optional[float] = Field(
        default=None, description="At the first instant of the flight."
    )
    rail_departure: Optional[float] = None
    lowest: Optional[float] = None
    lowest_time: Optional[float] = Field(default=None, description="s.")
    highest: Optional[float] = None
    highest_time: Optional[float] = Field(default=None, description="s.")


class OscillationSummary(BaseModel):
    """The pitch oscillation at one moment. ``None`` where the rocket has no
    oscillation to describe (no restoring moment, or a point mass)."""

    time: float = Field(description="s.")
    natural_frequency: Optional[float] = Field(
        default=None, description="Undamped natural frequency, Hz."
    )
    damping_ratio: Optional[float] = None


class StabilitySummary(BaseModel):
    pitch: MarginSummary = Field(default_factory=MarginSummary)
    yaw: MarginSummary = Field(default_factory=MarginSummary)
    percent_of_length_per_caliber: Optional[float] = Field(
        default=None,
        description=(
            "What one caliber of a margin is as a percentage of the rocket's "
            "length: its diameter over RocketPy's ``Rocket.length``, times "
            "100, the factor of RocketPy's own prints and plots. It holds "
            "for every margin of the flight, the curves too. None when the "
            "rocket has no length."
        ),
    )
    axisymmetric: Optional[bool] = Field(
        default=None,
        description=(
            "Whether the rocket behaves the same in every plane through its "
            "axis (RocketPy's ``Rocket.is_axisymmetric``). The yaw margins "
            "then equal the pitch ones, and the total angle of attack says "
            "all there is; for a rocket that is not, the partial angle of "
            "attack and the sideslip angle are read apart."
        ),
    )
    pitch_oscillation_at_rail_departure: Optional[OscillationSummary] = None
    pitch_oscillation_at_max_dynamic_pressure: Optional[OscillationSummary] = (
        None
    )


class RailSummary(BaseModel):
    """The launch rail. Rail button loads are ``None`` when the rocket has no
    rail buttons or did not slide along the rail; the bending moments also
    when the buttons have no height."""

    effective_1rl: Optional[float] = Field(
        default=None,
        description="Travel along the rail until the upper button leaves, m.",
    )
    effective_2rl: Optional[float] = Field(
        default=None,
        description="Travel along the rail until the lower button leaves, m.",
    )
    frontal_surface_wind: Optional[float] = Field(
        default=None, description="Surface wind along the heading, m/s."
    )
    lateral_surface_wind: Optional[float] = Field(
        default=None, description="Surface wind across the heading, m/s."
    )
    max_rail_button1_normal_force: Optional[float] = Field(
        default=None, description="Upper button, N."
    )
    max_rail_button1_shear_force: Optional[float] = Field(
        default=None, description="Upper button, N."
    )
    max_rail_button2_normal_force: Optional[float] = Field(
        default=None, description="Lower button, N."
    )
    max_rail_button2_shear_force: Optional[float] = Field(
        default=None, description="Lower button, N."
    )
    max_rail_button1_bending_moment: Optional[float] = Field(
        default=None, description="Upper button, N·m."
    )
    max_rail_button2_bending_moment: Optional[float] = Field(
        default=None, description="Lower button, N·m."
    )


class ParachuteSummary(BaseModel):
    """A parachute that was ejected. The values when it is fully open are
    ``None`` if the flight ended before it opened fully."""

    key: str = Field(description="The key of its event: parachute:<name>.")
    name: str
    ejection_time: float = Field(description="s.")
    open_time: float = Field(description="Ejection time plus its lag, s.")
    free_stream_speed: Optional[float] = Field(
        default=None, description="When fully open, m/s."
    )
    altitude_asl: Optional[float] = Field(
        default=None, description="When fully open, m above sea level."
    )
    height_agl: Optional[float] = Field(
        default=None, description="When fully open, m above the launch site."
    )


class ControllerActivity(BaseModel):
    """A controller that flew. A continuous one runs with the equations of
    motion at every instant: it has no sampling rate and no runs to count."""

    name: str
    continuous: bool
    sampling_rate: Optional[float] = Field(default=None, description="Hz.")
    runs: Optional[int] = None
    first_run: Optional[float] = Field(default=None, description="s.")
    last_run: Optional[float] = Field(default=None, description="s.")


class SensorActivity(BaseModel):
    """A sensor in one position: ``name`` is how its readings are named in
    the outputs (a sensor added twice is numbered from 2)."""

    name: str
    kind: str = Field(description="Barometer, Accelerometer...")
    sampling_rate: Optional[float] = Field(default=None, description="Hz.")
    readings: int = 0


class EventActivity(BaseModel):
    """A flight event given to the flight."""

    name: str
    sampling_rate: Optional[float] = Field(
        default=None,
        description="Hz; None if checked at the end of every solver step.",
    )
    times_fired: int = 0
    first_time: Optional[float] = Field(default=None, description="s.")
    last_time: Optional[float] = Field(default=None, description="s.")


class Activity(BaseModel):
    controllers: list[ControllerActivity] = Field(default_factory=list)
    sensors: list[SensorActivity] = Field(default_factory=list)
    events: list[EventActivity] = Field(default_factory=list)


class SolverSummary(BaseModel):
    time_steps: int = 0
    function_evaluations: int = 0
    evaluations_per_step: Optional[float] = None


class CaseSummary(BaseModel):
    """Every single number of a solved flight."""

    events: list[EventState] = Field(default_factory=list)
    maxima: list[Extreme] = Field(default_factory=list)
    stability: StabilitySummary = Field(default_factory=StabilitySummary)
    rail: RailSummary = Field(default_factory=RailSummary)
    parachutes: list[ParachuteSummary] = Field(default_factory=list)
    activity: Activity = Field(default_factory=Activity)
    solver: SolverSummary = Field(default_factory=SolverSummary)


# ---------------------------------------------------------------------------
# Reading values
# ---------------------------------------------------------------------------


def _number(value) -> Optional[float]:
    """A finite float, or ``None``."""
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _read(read: Callable[[], object]) -> Optional[float]:
    """The number ``read()`` gives, or ``None`` if it is not there."""
    try:
        return _number(read())
    except _MISSING:
        return None


def _length(value) -> int:
    return len(np.atleast_1d(value))


def _left_rail(flight) -> bool:
    """Whether the rocket slid along the rail and left it in this flight
    (not one that started off the rail, nor one stuck on it)."""
    return getattr(flight, "out_of_rail_time_index", 0) > 0


def _reached_apogee(flight) -> bool:
    return _length(getattr(flight, "apogee_state", [0])) > 1


def _landed(flight) -> bool:
    return _length(getattr(flight, "impact_state", [0])) > 1


def _burn_out_time(flight) -> Optional[float]:
    return _read(lambda: flight.rocket.motor.burn_out_time)


def has_rail_loads(flight) -> bool:
    """Whether RocketPy computes rail button loads for ``flight``: as
    ``flight_prints.py``, when the rocket has rail buttons and slid along
    the rail. Otherwise RocketPy warns and gives zeros."""
    try:
        buttons = len(flight.rocket.rail_buttons)
    except _MISSING:
        return False
    return buttons > 0 and _left_rail(flight)


def has_bending_moments(flight) -> bool:
    """Whether RocketPy also computes the rail button bending moments: the
    buttons need a height."""
    if not has_rail_loads(flight):
        return False
    try:
        height = flight.rocket.rail_buttons[0].component.button_height
    except _MISSING:
        return False
    return height is not None


# ---------------------------------------------------------------------------
# Events
# ---------------------------------------------------------------------------


def _event_state(flight, key, name, time, exact, apogee_time, burn_out):
    """The state at ``time``, read from the flight's curves, with ``exact``
    replacing the values RocketPy keeps for this event."""

    def at(attribute):
        return _read(lambda: getattr(flight, attribute)(time))

    values = {
        "altitude_asl": at("z"),
        "height_agl": at("altitude"),
        "x": at("x"),
        "y": at("y"),
        "speed": at("speed"),
        "free_stream_speed": at("free_stream_speed"),
        "vertical_velocity": at("vz"),
        "mach_number": at("mach_number"),
        "acceleration": at("acceleration"),
        "angle_of_attack": at("angle_of_attack"),
        "stability_margin": at("stability_margin"),
        "thrust_to_weight": _read(
            lambda: flight.rocket.thrust_to_weight(time)
        ),
        "reynolds_number": at("reynolds_number"),
        "dynamic_pressure": at("dynamic_pressure"),
        "kinetic_energy": at("kinetic_energy"),
        "drift": at("drift"),
        "bearing": at("bearing"),
        "latitude": at("latitude"),
        "longitude": at("longitude"),
    }
    values.update(exact)
    if apogee_time is not None and time > apogee_time:
        values["angle_of_attack"] = None
        values["stability_margin"] = None
    if burn_out is not None and time >= burn_out:
        values["thrust_to_weight"] = None
    return EventState(key=key, name=name, time=time, **values)


def _parachute_names(flight) -> list[str]:
    """The name of each parachute event, repeats numbered from 2."""
    return unique_names(
        [str(parachute.name) for _, parachute in flight.parachute_events]
    )


def _events(flight) -> list[EventState]:
    t_final = float(flight.t_final)
    apogee_time = (
        float(flight.apogee_time) if _reached_apogee(flight) else None
    )
    burn_out = _burn_out_time(flight)
    found = []  # (key, name, time, exact values)

    if _left_rail(flight):
        found.append(
            (
                "rail_departure",
                "Rail departure",
                float(flight.out_of_rail_time),
                {
                    "speed": _read(lambda: flight.out_of_rail_velocity),
                    "stability_margin": _read(
                        lambda: flight.out_of_rail_stability_margin
                    ),
                },
            )
        )
    if burn_out is not None and flight.time[0] < burn_out <= t_final:
        found.append(("burnout", "Burnout", burn_out, {}))
    if apogee_time is not None:
        found.append(
            (
                "apogee",
                "Apogee",
                apogee_time,
                {
                    "altitude_asl": _read(lambda: flight.apogee),
                    "x": _read(lambda: flight.apogee_x),
                    "y": _read(lambda: flight.apogee_y),
                    "free_stream_speed": _read(
                        lambda: flight.apogee_freestream_speed
                    ),
                },
            )
        )
    for (ejected, parachute), name in zip(
        flight.parachute_events, _parachute_names(flight)
    ):
        opened = float(ejected) + float(parachute.lag)
        if opened <= t_final:
            found.append(
                (f"parachute:{name}", f"{name} fully open", opened, {})
            )
    if _landed(flight):
        found.append(
            (
                "impact",
                "Impact",
                t_final,
                {
                    "altitude_asl": _read(lambda: flight.z_impact),
                    "x": _read(lambda: flight.x_impact),
                    "y": _read(lambda: flight.y_impact),
                    "vertical_velocity": _read(lambda: flight.impact_velocity),
                },
            )
        )

    # A stable sort: events at the same time keep the order above
    found.sort(key=lambda event: event[2])
    return [
        _event_state(flight, key, name, time, exact, apogee_time, burn_out)
        for key, name, time, exact in found
    ]


# ---------------------------------------------------------------------------
# Maxima, stability, rail, parachutes
# ---------------------------------------------------------------------------


def _extreme(key, label, unit, value, time) -> Extreme:
    return Extreme(
        key=key, label=label, unit=unit, value=_read(value), time=_read(time)
    )


def _largest_sample(flight, attribute, label, unit) -> Extreme:
    """The largest sample of a curve, as ``flight_prints.py`` finds the
    largest aerodynamic forces."""
    try:
        function = getattr(flight, attribute)
        values, times = function[:, 1], function[:, 0]
        index = int(np.argmax(values))
        return _extreme(
            attribute,
            label,
            unit,
            lambda: values[index],
            lambda: times[index],
        )
    except _MISSING:
        return Extreme(key=attribute, label=label, unit=unit)


def _maxima(flight) -> list[Extreme]:
    f = flight
    maxima = [
        _extreme(
            "speed",
            "Maximum speed",
            "m/s",
            lambda: f.max_speed,
            lambda: f.max_speed_time,
        ),
        _extreme(
            "mach_number",
            "Maximum Mach number",
            "",
            lambda: f.max_mach_number,
            lambda: f.max_mach_number_time,
        ),
        _extreme(
            "reynolds_number",
            "Maximum Reynolds number",
            "",
            lambda: f.max_reynolds_number,
            lambda: f.max_reynolds_number_time,
        ),
        _extreme(
            "dynamic_pressure",
            "Maximum dynamic pressure",
            "Pa",
            lambda: f.max_dynamic_pressure,
            lambda: f.max_dynamic_pressure_time,
        ),
        _extreme(
            "total_pressure",
            "Maximum total pressure",
            "Pa",
            lambda: f.max_total_pressure,
            lambda: f.max_total_pressure_time,
        ),
        _extreme(
            "acceleration",
            "Maximum acceleration",
            "m/s²",
            lambda: f.max_acceleration,
            lambda: f.max_acceleration_time,
        ),
        _extreme(
            "acceleration_power_on",
            "Maximum acceleration while the motor burns",
            "m/s²",
            lambda: f.max_acceleration_power_on,
            lambda: f.max_acceleration_power_on_time,
        ),
    ]
    # RocketPy reads "after burnout" from the last instant when the motor
    # was still burning at the end of the flight: it does not apply then
    burn_out = _burn_out_time(f)
    after_burn_out = Extreme(
        key="acceleration_power_off",
        label="Maximum acceleration after burnout",
        unit="m/s²",
    )
    if burn_out is not None and burn_out < f.t_final:
        after_burn_out = _extreme(
            after_burn_out.key,
            after_burn_out.label,
            after_burn_out.unit,
            lambda: f.max_acceleration_power_off,
            lambda: f.max_acceleration_power_off_time,
        )
    maxima.append(after_burn_out)
    for attribute, label in (
        ("aerodynamic_normal_force", "Maximum aerodynamic normal force"),
        ("aerodynamic_axial_force", "Maximum aerodynamic axial force"),
        ("aerodynamic_lift", "Maximum aerodynamic lift"),
        ("aerodynamic_drag", "Maximum aerodynamic drag"),
    ):
        maxima.append(_largest_sample(f, attribute, label, "N"))
    return maxima


def _margins(flight, plane: str) -> MarginSummary:
    """The margins of ``plane``: RocketPy names the pitch ones without a
    suffix and the yaw ones with ``_yaw``."""
    suffix = "" if plane == "pitch" else "_yaw"

    def attribute(name):
        return _read(lambda: getattr(flight, name.format(suffix)))

    return MarginSummary(
        ignition=attribute("initial_stability_margin{}"),
        rail_departure=(
            attribute("out_of_rail_stability_margin{}")
            if _left_rail(flight)
            else None
        ),
        lowest=attribute("min_stability_margin{}"),
        lowest_time=attribute("min_stability_margin{}_time"),
        highest=attribute("max_stability_margin{}"),
        highest_time=attribute("max_stability_margin{}_time"),
    )


def _oscillation(flight, time) -> Optional[OscillationSummary]:
    """The pitch oscillation at ``time``. As ``flight_prints.py``, a
    frequency that is not above 0 and a damping ratio of exactly 0 mean the
    rocket has no oscillation there."""
    if time is None or not hasattr(flight, "pitch_natural_frequency"):
        return None
    frequency = _read(
        lambda: flight.pitch_natural_frequency.get_value_opt(time) / _TWO_PI
    )
    ratio = _read(lambda: flight.pitch_damping_ratio.get_value_opt(time))
    return OscillationSummary(
        time=time,
        natural_frequency=(
            frequency if frequency is not None and frequency > 0 else None
        ),
        damping_ratio=ratio if ratio != 0 else None,
    )


def _axisymmetric(flight) -> Optional[bool]:
    """RocketPy's word on whether the rocket is the same in every plane
    through its axis; ``None`` where it does not say."""
    try:
        return bool(flight.rocket.is_axisymmetric)
    except _MISSING:
        return None


def _stability(flight) -> StabilitySummary:
    from engine.results.rocket import percent_of_length_per_caliber

    rail_time = float(flight.out_of_rail_time) if _left_rail(flight) else None
    return StabilitySummary(
        pitch=_margins(flight, "pitch"),
        yaw=_margins(flight, "yaw"),
        percent_of_length_per_caliber=_read(
            lambda: percent_of_length_per_caliber(flight.rocket)
        ),
        axisymmetric=_axisymmetric(flight),
        pitch_oscillation_at_rail_departure=_oscillation(flight, rail_time),
        pitch_oscillation_at_max_dynamic_pressure=_oscillation(
            flight, _read(lambda: flight.max_dynamic_pressure_time)
        ),
    )


def _rail(flight) -> RailSummary:
    def attribute(name):
        return _read(lambda: getattr(flight, name))

    rail = RailSummary(
        effective_1rl=attribute("effective_1rl"),
        effective_2rl=attribute("effective_2rl"),
        frontal_surface_wind=attribute("frontal_surface_wind"),
        lateral_surface_wind=attribute("lateral_surface_wind"),
    )
    # Read only when RocketPy computes them: it warns and gives zeros
    # otherwise, as flight_prints.py skips them
    if not has_rail_loads(flight):
        return rail
    for name in (
        "max_rail_button1_normal_force",
        "max_rail_button1_shear_force",
        "max_rail_button2_normal_force",
        "max_rail_button2_shear_force",
    ):
        setattr(rail, name, attribute(name))
    if has_bending_moments(flight):
        rail.max_rail_button1_bending_moment = attribute(
            "max_rail_button1_bending_moment"
        )
        rail.max_rail_button2_bending_moment = attribute(
            "max_rail_button2_bending_moment"
        )
    return rail


def _parachutes(flight) -> list[ParachuteSummary]:
    t_final = float(flight.t_final)
    parachutes = []
    for (ejected, parachute), name in zip(
        flight.parachute_events, _parachute_names(flight)
    ):
        ejected = float(ejected)
        opened = ejected + float(parachute.lag)
        summary = ParachuteSummary(
            key=f"parachute:{name}",
            name=name,
            ejection_time=ejected,
            open_time=opened,
        )
        if opened <= t_final:
            summary.free_stream_speed = _read(
                lambda: flight.free_stream_speed(opened)
            )
            summary.altitude_asl = _read(lambda: flight.z(opened))
            summary.height_agl = _read(lambda: flight.altitude(opened))
        parachutes.append(summary)
    return parachutes


# ---------------------------------------------------------------------------
# Activity and solver
# ---------------------------------------------------------------------------


def _times(event) -> list[float]:
    return [float(t) for t in getattr(event, "triggered_times", None) or []]


def _controllers(flight) -> list[ControllerActivity]:
    activity = []
    for controller in getattr(flight, "controllers", None) or []:
        runs = _times(controller)
        activity.append(
            ControllerActivity(
                name=str(controller.name),
                continuous=False,
                sampling_rate=_read(lambda: controller.sampling_rate),
                runs=len(runs),
                first_run=runs[0] if runs else None,
                last_run=runs[-1] if runs else None,
            )
        )
    continuous = getattr(flight.rocket, "continuous_controllers", None) or ()
    for controller in continuous:
        activity.append(
            ControllerActivity(name=str(controller.name), continuous=True)
        )
    return activity


def _sensors(flight) -> list[SensorActivity]:
    """As ``flight_prints.py``: one entry per position of a sensor, its
    readings counted on its first channel."""
    positions = getattr(flight, "_sensors_by_key", None) or {}
    history = getattr(flight, "sensor_history", None) or {}
    activity = []
    for sensor, event in positions.values():
        name = str(getattr(event, "_position_name", sensor.name))
        readings = 0
        try:
            first_channel = sensor.channels[0][0]
            if name in history:
                readings = len(history[name][first_channel].y_array)
        except _MISSING:
            readings = 0
        activity.append(
            SensorActivity(
                name=name,
                kind=type(sensor).__name__,
                sampling_rate=_read(lambda: sensor.sampling_rate),
                readings=readings,
            )
        )
    return activity


def _flight_events(flight) -> list[EventActivity]:
    events = getattr(flight, "custom_events", None) or []
    if not isinstance(events, (list, tuple)):
        events = [events]
    activity = []
    for event in events:
        fired = _times(event)
        activity.append(
            EventActivity(
                name=str(event.name),
                sampling_rate=_number(getattr(event, "sampling_rate", None)),
                times_fired=len(fired),
                first_time=fired[0] if fired else None,
                last_time=fired[-1] if fired else None,
            )
        )
    return activity


def _solver(flight) -> SolverSummary:
    """As ``flight_prints.py`` counts them."""
    steps = len(flight.time_steps)
    evaluations = int(sum(flight.function_evaluations_per_time_step))
    return SolverSummary(
        time_steps=steps,
        function_evaluations=evaluations,
        evaluations_per_step=evaluations / steps if steps else None,
    )


def summarize(flight) -> CaseSummary:
    """Every single number of a solved ``rocketpy.Flight``."""
    return CaseSummary(
        events=_events(flight),
        maxima=_maxima(flight),
        stability=_stability(flight),
        rail=_rail(flight),
        parachutes=_parachutes(flight),
        activity=Activity(
            controllers=_controllers(flight),
            sensors=_sensors(flight),
            events=_flight_events(flight),
        ),
        solver=_solver(flight),
    )
