"""Every curve of a solved flight, by name, for the output browser.

``list_outputs(flight)`` says which outputs a solved ``rocketpy.Flight`` has,
each with a label, a unit and a group (DECISIONS.md 7.5); ``get_output``
returns one of them decimated, through ``engine.curves.build_curve``.

The outputs are, in order:

- every curve of ``Flight`` against time (its ``@funcify_method``
  properties, the static margins and the rail button bending moments);
- a few the engine adds, read off the rocket, its motor and the atmosphere
  along the flight (mass, thrust, air temperature, wind speed);
- the four curves of ``Flight`` against frequency;
- what the rocket itself adds, group "Control": its control inputs
  (``controls.<part>.<control>``), its controllers' and parts' states
  (``state_history.<part>.<state>``), its sensor readings
  (``sensor_history.<sensor>.<channel>``), and what its flight events wrote
  to their outputs and recorded (``event_outputs.<event>.<output>``,
  ``records.<event>.<record>``), each name being the path RocketPy reads it
  by, in snake_case. Outputs and records are read only when every value is
  a number, as RocketPy plots them.

Only the outputs that resolve, on the given flight, to a RocketPy
``Function`` with samples are advertised, so the list is always real.
"""

from __future__ import annotations

from dataclasses import dataclass
from numbers import Real
from types import SimpleNamespace
from typing import Callable, Literal

import numpy as np
from pydantic import BaseModel, Field
from rocketpy.mathutils.function import Function
from rocketpy.tools import history_function, snake_case_key

from engine.curves import build_curve
from engine.exceptions import EngineValidationError
from engine.results.summary import has_bending_moments, has_rail_loads
from engine.views.summary import Curve

OutputGroup = Literal[
    "Position",
    "Velocity",
    "Acceleration",
    "Attitude",
    "Forces",
    "Aerodynamics",
    "Stability",
    "Rail buttons",
    "Mass and motor",
    "Energy",
    "Atmosphere",
    "Frequency response",
    "Control",
]

TIME = "Time (s)"
FREQUENCY = "Frequency (Hz)"


class OutputInfo(BaseModel):
    """An output the flight has, to fetch by ``name``."""

    name: str
    label: str
    unit: str = Field(description="Unit of the values; empty if none.")
    group: OutputGroup
    x_label: str = Field(description="What the values are against.")


# Curves of ``Flight`` against time: attribute name -> (label, unit, group)
FLIGHT_OUTPUTS: dict[str, tuple[str, str, OutputGroup]] = {
    # Position
    "z": ("Altitude above sea level", "m", "Position"),
    "altitude": ("Height above the launch site", "m", "Position"),
    "x": ("East of the pad", "m", "Position"),
    "y": ("North of the pad", "m", "Position"),
    "drift": ("Drift from the pad", "m", "Position"),
    "bearing": ("Bearing from the pad", "°", "Position"),
    "latitude": ("Latitude", "°", "Position"),
    "longitude": ("Longitude", "°", "Position"),
    # Velocity
    "speed": ("Speed", "m/s", "Velocity"),
    "vz": ("Vertical velocity", "m/s", "Velocity"),
    "vx": ("East velocity", "m/s", "Velocity"),
    "vy": ("North velocity", "m/s", "Velocity"),
    "horizontal_speed": ("Horizontal speed", "m/s", "Velocity"),
    "mach_number": ("Mach number", "", "Velocity"),
    "path_angle": ("Flight path angle", "°", "Velocity"),
    "free_stream_speed": ("Freestream speed", "m/s", "Velocity"),
    "stream_velocity_x": ("East freestream velocity", "m/s", "Velocity"),
    "stream_velocity_y": ("North freestream velocity", "m/s", "Velocity"),
    "stream_velocity_z": ("Vertical freestream velocity", "m/s", "Velocity"),
    "vx_body_frame": ("Velocity along body axis x", "m/s", "Velocity"),
    "vy_body_frame": ("Velocity along body axis y", "m/s", "Velocity"),
    "vz_body_frame": ("Velocity along body axis z", "m/s", "Velocity"),
    # Acceleration
    "acceleration": ("Acceleration", "m/s²", "Acceleration"),
    "az": ("Vertical acceleration", "m/s²", "Acceleration"),
    "ax": ("East acceleration", "m/s²", "Acceleration"),
    "ay": ("North acceleration", "m/s²", "Acceleration"),
    "axial_acceleration": ("Axial acceleration", "m/s²", "Acceleration"),
    "ax_body_frame": (
        "Acceleration along body axis x",
        "m/s²",
        "Acceleration",
    ),
    "ay_body_frame": (
        "Acceleration along body axis y",
        "m/s²",
        "Acceleration",
    ),
    "az_body_frame": (
        "Acceleration along body axis z",
        "m/s²",
        "Acceleration",
    ),
    # Attitude
    "attitude_angle": ("Attitude angle", "°", "Attitude"),
    "lateral_attitude_angle": ("Lateral attitude angle", "°", "Attitude"),
    "psi": ("Precession angle ψ", "°", "Attitude"),
    "theta": ("Nutation angle θ", "°", "Attitude"),
    "phi": ("Spin angle φ", "°", "Attitude"),
    "e0": ("Euler parameter e0", "", "Attitude"),
    "e1": ("Euler parameter e1", "", "Attitude"),
    "e2": ("Euler parameter e2", "", "Attitude"),
    "e3": ("Euler parameter e3", "", "Attitude"),
    "attitude_vector_x": ("Attitude vector, east component", "", "Attitude"),
    "attitude_vector_y": ("Attitude vector, north component", "", "Attitude"),
    "attitude_vector_z": (
        "Attitude vector, vertical component",
        "",
        "Attitude",
    ),
    "w1": ("Angular velocity ω1", "rad/s", "Attitude"),
    "w2": ("Angular velocity ω2", "rad/s", "Attitude"),
    "w3": ("Angular velocity ω3", "rad/s", "Attitude"),
    "alpha1": ("Angular acceleration α1", "rad/s²", "Attitude"),
    "alpha2": ("Angular acceleration α2", "rad/s²", "Attitude"),
    "alpha3": ("Angular acceleration α3", "rad/s²", "Attitude"),
    # Forces
    "net_thrust": ("Net thrust", "N", "Forces"),
    "aerodynamic_drag": ("Aerodynamic drag", "N", "Forces"),
    "aerodynamic_lift": ("Aerodynamic lift", "N", "Forces"),
    "aerodynamic_normal_force": ("Aerodynamic normal force", "N", "Forces"),
    "aerodynamic_axial_force": ("Aerodynamic axial force", "N", "Forces"),
    "R1": ("Aerodynamic force R1", "N", "Forces"),
    "R2": ("Aerodynamic force R2", "N", "Forces"),
    "R3": ("Aerodynamic force R3", "N", "Forces"),
    "M1": ("Aerodynamic moment M1", "N·m", "Forces"),
    "M2": ("Aerodynamic moment M2", "N·m", "Forces"),
    "M3": ("Aerodynamic moment M3", "N·m", "Forces"),
    "aerodynamic_bending_moment": (
        "Aerodynamic bending moment",
        "N·m",
        "Forces",
    ),
    "aerodynamic_spin_moment": ("Aerodynamic spin moment", "N·m", "Forces"),
    # Aerodynamics
    "angle_of_attack": ("Angle of attack", "°", "Aerodynamics"),
    "partial_angle_of_attack": (
        "Partial angle of attack",
        "°",
        "Aerodynamics",
    ),
    "angle_of_sideslip": ("Sideslip angle", "°", "Aerodynamics"),
    "reynolds_number": ("Reynolds number", "", "Aerodynamics"),
    "dynamic_pressure": ("Dynamic pressure", "Pa", "Aerodynamics"),
    "total_pressure": ("Total pressure", "Pa", "Aerodynamics"),
    # Stability
    "stability_margin": ("Stability margin", "cal", "Stability"),
    "stability_margin_yaw": ("Yaw stability margin", "cal", "Stability"),
    "static_margin": ("Static margin", "cal", "Stability"),
    "static_margin_yaw": ("Yaw static margin", "cal", "Stability"),
    "corrective_moment_coefficient": (
        "Corrective moment coefficient",
        "N·m/rad",
        "Stability",
    ),
    "damping_moment_coefficient": (
        "Damping moment coefficient",
        "N·m·s/rad",
        "Stability",
    ),
    "pitch_natural_frequency": (
        "Pitch natural frequency",
        "rad/s",
        "Stability",
    ),
    "pitch_damping_ratio": ("Pitch damping ratio", "", "Stability"),
    "yaw_natural_frequency": ("Yaw natural frequency", "rad/s", "Stability"),
    "yaw_damping_ratio": ("Yaw damping ratio", "", "Stability"),
    # Rail buttons
    "rail_button1_normal_force": (
        "Upper rail button normal force",
        "N",
        "Rail buttons",
    ),
    "rail_button1_shear_force": (
        "Upper rail button shear force",
        "N",
        "Rail buttons",
    ),
    "rail_button2_normal_force": (
        "Lower rail button normal force",
        "N",
        "Rail buttons",
    ),
    "rail_button2_shear_force": (
        "Lower rail button shear force",
        "N",
        "Rail buttons",
    ),
    "rail_button1_bending_moment": (
        "Upper rail button bending moment",
        "N·m",
        "Rail buttons",
    ),
    "rail_button2_bending_moment": (
        "Lower rail button bending moment",
        "N·m",
        "Rail buttons",
    ),
    # Energy
    "kinetic_energy": ("Kinetic energy", "J", "Energy"),
    "translational_energy": ("Translational kinetic energy", "J", "Energy"),
    "rotational_energy": ("Rotational kinetic energy", "J", "Energy"),
    "potential_energy": ("Potential energy", "J", "Energy"),
    "total_energy": ("Mechanical energy", "J", "Energy"),
    "thrust_power": ("Thrust power", "W", "Energy"),
    "drag_power": ("Drag power", "W", "Energy"),
    # Atmosphere
    "pressure": ("Air pressure", "Pa", "Atmosphere"),
    "density": ("Air density", "kg/m³", "Atmosphere"),
    "dynamic_viscosity": ("Air dynamic viscosity", "Pa·s", "Atmosphere"),
    "speed_of_sound": ("Speed of sound", "m/s", "Atmosphere"),
    "wind_velocity_x": ("East wind velocity", "m/s", "Atmosphere"),
    "wind_velocity_y": ("North wind velocity", "m/s", "Atmosphere"),
}

# Curves of ``Flight`` against frequency: name -> (label, unit). The
# amplitude is in the unit of the curve transformed.
FREQUENCY_OUTPUTS: dict[str, tuple[str, str]] = {
    "attitude_frequency_response": (
        "Attitude angle frequency response",
        "°",
    ),
    "omega1_frequency_response": (
        "Angular velocity ω1 frequency response",
        "rad/s",
    ),
    "omega2_frequency_response": (
        "Angular velocity ω2 frequency response",
        "rad/s",
    ),
    "omega3_frequency_response": (
        "Angular velocity ω3 frequency response",
        "rad/s",
    ),
}


def _on_flight_time(flight, function) -> Function:
    """A function of time over the whole flight: at the flight's instants,
    and at the function's own samples that fall within them."""
    times = np.asarray(flight.time, dtype=float)
    own = getattr(function, "x_array", None)
    if own is not None:
        own = np.asarray(own, dtype=float)
        times = np.union1d(times, own[(own >= times[0]) & (own <= times[-1])])
    values = [float(function(t)) for t in times]
    return Function(np.column_stack((times, values)), TIME, "Value", "linear")


def _along_flight(flight, function) -> Function:
    """A function of the altitude above sea level, as the rocket met it."""
    heights = flight.z
    values = [float(function(z)) for z in heights.y_array]
    return Function(
        np.column_stack((heights.x_array, values)), TIME, "Value", "linear"
    )


# Curves the engine adds, read off the rocket and the atmosphere along the
# flight: name -> (label, unit, group, how to read it)
ADDED_OUTPUTS: dict[
    str, tuple[str, str, OutputGroup, Callable[[object], Function]]
] = {
    "thrust": (
        "Thrust",
        "N",
        "Forces",
        lambda f: _on_flight_time(f, f.rocket.motor.thrust),
    ),
    "total_mass": (
        "Total mass",
        "kg",
        "Mass and motor",
        lambda f: _on_flight_time(f, f.rocket.total_mass),
    ),
    "propellant_mass": (
        "Propellant mass",
        "kg",
        "Mass and motor",
        lambda f: _on_flight_time(f, f.rocket.motor.propellant_mass),
    ),
    "mass_flow_rate": (
        "Mass flow rate",
        "kg/s",
        "Mass and motor",
        lambda f: _on_flight_time(f, f.rocket.motor.total_mass_flow_rate),
    ),
    "thrust_to_weight": (
        "Thrust-to-weight ratio",
        "",
        "Mass and motor",
        lambda f: _on_flight_time(f, f.rocket.thrust_to_weight),
    ),
    "air_temperature": (
        "Air temperature",
        "K",
        "Atmosphere",
        lambda f: _along_flight(f, f.env.temperature),
    ),
    "wind_speed": (
        "Wind speed",
        "m/s",
        "Atmosphere",
        lambda f: _along_flight(f, f.env.wind_speed),
    ),
}


@dataclass(frozen=True)
class _Source:
    """An output not read yet: what it is, and how to read its Function."""

    label: str
    unit: str
    group: OutputGroup
    x_label: str
    read: Callable[[], object]


def _words(name: str) -> str:
    return str(name).replace("_", " ")


def _unit(unit: str) -> str:
    """A unit as the other outputs write it."""
    return str(unit).replace("^2", "²").replace("^3", "³")


def _mapping(flight, attribute: str) -> dict:
    """``flight.<attribute>``, or nothing if this flight does not have it."""
    try:
        value = getattr(flight, attribute)
    except Exception:  # a flight that cannot build it has none
        return {}
    return value if isinstance(value, dict) else {}


def _sensor_units(flight) -> dict[str, dict[str, str]]:
    """The unit of each channel of each sensor position, by the name its
    readings go by in ``flight.sensor_history``."""
    positions = getattr(flight, "_sensors_by_key", None) or {}
    units = {}
    for sensor, event in positions.values():
        name = getattr(event, "_position_name", getattr(sensor, "name", ""))
        channels = getattr(sensor, "channels", None) or ()
        units[str(name)] = {str(c): _unit(u) for c, u in channels}
    return units


def _numbers_only(points) -> bool:
    """Whether a list of ``(time, value)`` pairs holds only numbers, the
    ones RocketPy plots."""
    return bool(points) and all(isinstance(v, Real) for _, v in points)


def _control_sources(flight) -> dict[str, _Source]:
    """What the rocket adds: control inputs, states, sensor readings, and
    the outputs and records of its events."""
    sources: dict[str, _Source] = {}

    def add(name, label, unit, read):
        # A repeated name keeps the first: RocketPy keeps names apart, so
        # this only guards against a name given twice by mistake
        sources.setdefault(name, _Source(label, unit, "Control", TIME, read))

    def held(points, label):
        return lambda: history_function(points, label)

    def given(function):
        return lambda: function

    for owner, controls in _mapping(flight, "controls").items():
        for control, function in controls.items():
            add(
                f"controls.{snake_case_key(owner)}.{control}",
                f"{owner}: {_words(control)}",
                "",
                given(function),
            )
    for owner, states in _mapping(flight, "state_history").items():
        for state, function in states.items():
            add(
                f"state_history.{snake_case_key(owner)}.{state}",
                f"{owner}: {_words(state)}",
                "",
                given(function),
            )
    units = _sensor_units(flight)
    for sensor, channels in _mapping(flight, "sensor_history").items():
        for channel, function in channels.items():
            add(
                f"sensor_history.{snake_case_key(sensor)}.{channel}",
                f"{sensor}: {_words(channel)}",
                units.get(str(sensor), {}).get(str(channel), ""),
                given(function),
            )
    for attribute, kind in (
        ("event_outputs", "output"),
        ("records", "recorded"),
    ):
        for event, series in _mapping(flight, attribute).items():
            for name, points in series.items():
                if not _numbers_only(points):
                    continue
                label = f"{event}: {_words(name)} ({kind})"
                add(
                    f"{attribute}.{snake_case_key(event)}.{name}",
                    label,
                    "",
                    held(list(points), label),
                )
    return sources


def _sources(flight) -> dict[str, _Source]:
    """Every output this engine knows of, for ``flight``, by name. Nothing
    is read yet."""

    def attribute(name):
        return lambda: getattr(flight, name)

    sources = {
        name: _Source(label, unit, group, TIME, attribute(name))
        for name, (label, unit, group) in FLIGHT_OUTPUTS.items()
    }
    for name, (label, unit, group, read) in ADDED_OUTPUTS.items():
        sources[name] = _Source(
            label, unit, group, TIME, lambda read=read: read(flight)
        )
    for name, (label, unit) in FREQUENCY_OUTPUTS.items():
        sources[name] = _Source(
            label, unit, "Frequency response", FREQUENCY, attribute(name)
        )
    sources.update(_control_sources(flight))
    return sources


def _function(flight, name: str, source: _Source) -> Function | None:
    """The Function behind an output, or ``None`` if this flight does not
    have it as samples to plot."""
    # Not read where RocketPy would warn and give zeros
    if name.startswith("rail_button"):
        if name.endswith("bending_moment"):
            if not has_bending_moments(flight):
                return None
        elif not has_rail_loads(flight):
            return None
    try:
        function = source.read()
    except Exception:  # RocketPy could not build it for this flight
        return None
    if not isinstance(function, Function):
        return None
    samples = getattr(function, "x_array", None)
    if samples is None or len(samples) == 0:
        return None
    return function


def list_outputs(flight) -> list[OutputInfo]:
    """The outputs ``flight`` has, each one fetchable with ``get_output``."""
    return [
        OutputInfo(
            name=name,
            label=source.label,
            unit=source.unit,
            group=source.group,
            x_label=source.x_label,
        )
        for name, source in _sources(flight).items()
        if _function(flight, name, source) is not None
    ]


def get_output(flight, name: str, max_points: int = 800) -> Curve:
    """The output ``name`` of ``flight``, decimated to ``max_points``."""
    sources = _sources(flight)
    source = sources.get(name)
    if source is None:
        raise EngineValidationError(
            f"Unknown output '{name}'. Available: {', '.join(sources)}"
        )
    function = _function(flight, name, source)
    if function is None:
        raise EngineValidationError(f"This flight has no output '{name}'")
    holder = SimpleNamespace(**{name: function})
    catalog = {name: (source.label, source.unit, source.x_label, None)}
    return build_curve(holder, name, catalog, max_points)
