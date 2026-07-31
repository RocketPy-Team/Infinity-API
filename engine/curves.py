"""Curve extraction + decimation for the per-curve plot endpoints.

A *catalog* maps a curve name to ``(label, y_unit, x_label, domain)``. ``domain``
is ``None`` for Functions that carry their own discrete samples (solution- or
table-derived), or ``(lo, hi)`` for callable Functions (e.g. the rocket drag
curves, whose source is a lambda) that must be sampled over a known range.
Extraction reads the named RocketPy ``Function`` off a live object, obtains
(x, y), LTTB-decimates to a point budget, and returns a typed :class:`Curve`.
``list_curves`` only advertises catalog entries that actually resolve to a
``Function`` on the given object, so the advertised set is always real.
"""

from __future__ import annotations

from typing import Optional

import numpy as np
from rocketpy.mathutils.function import Function

from engine.decimation import lttb, lttb_indices
from engine.exceptions import EngineValidationError
from engine.views.summary import (
    AttitudeCurve,
    Curve,
    CurveInfo,
    TrajectoryCurve,
)

# name -> (label, y_unit, x_label, sample_domain)
FLIGHT_CURVES: dict[str, tuple] = {
    "altitude": ("Altitude", "m", "Time (s)", None),
    "speed": ("Speed", "m/s", "Time (s)", None),
    "vx": ("Velocity X", "m/s", "Time (s)", None),
    "vy": ("Velocity Y", "m/s", "Time (s)", None),
    "vz": ("Velocity Z", "m/s", "Time (s)", None),
    "acceleration": ("Acceleration", "m/s^2", "Time (s)", None),
    "mach_number": ("Mach number", "", "Time (s)", None),
    "stability_margin": ("Stability margin", "cal", "Time (s)", None),
    "angle_of_attack": ("Angle of attack", "deg", "Time (s)", None),
    "dynamic_pressure": ("Dynamic pressure", "Pa", "Time (s)", None),
}

MOTOR_CURVES: dict[str, tuple] = {
    "thrust": ("Thrust", "N", "Time (s)", None),
    "total_mass": ("Total mass", "kg", "Time (s)", None),
    "propellant_mass": ("Propellant mass", "kg", "Time (s)", None),
    "mass_flow_rate": ("Mass flow rate", "kg/s", "Time (s)", None),
    "exhaust_velocity": ("Exhaust velocity", "m/s", "Time (s)", None),
    "center_of_mass": ("Center of mass", "m", "Time (s)", None),
}

ROCKET_CURVES: dict[str, tuple] = {
    # Rocket drag Functions wrap a lambda source -> sample over a Mach range.
    "power_off_drag": ("Power-off drag coefficient", "", "Mach", (0.0, 3.0)),
    "power_on_drag": ("Power-on drag coefficient", "", "Mach", (0.0, 3.0)),
}

ENVIRONMENT_CURVES: dict[str, tuple] = {
    "pressure": ("Pressure", "Pa", "Altitude (m)", None),
    "temperature": ("Temperature", "K", "Altitude (m)", None),
    "density": ("Density", "kg/m^3", "Altitude (m)", None),
    "speed_of_sound": ("Speed of sound", "m/s", "Altitude (m)", None),
    "wind_velocity_x": ("Wind velocity X", "m/s", "Altitude (m)", None),
    "wind_velocity_y": ("Wind velocity Y", "m/s", "Altitude (m)", None),
    "wind_speed": ("Wind speed", "m/s", "Altitude (m)", None),
}

# Points sampled from a callable Function before LTTB decimation.
_CALLABLE_SAMPLES = 400


def _y_label(label: str, unit: str) -> str:
    return f"{label} ({unit})" if unit else label


def _function_xy(fn, domain: Optional[tuple]) -> tuple[np.ndarray, np.ndarray]:
    """Return (x, y) samples for a Function, discrete or callable.

    Solution-derived Functions expose ``x_array``/``y_array``; table Functions
    only carry the Nx2 ``source`` array; callable Functions (lambda source)
    are sampled uniformly over ``domain``.
    """
    x = getattr(fn, "x_array", None)
    y = getattr(fn, "y_array", None)
    if x is not None and y is not None:
        return np.asarray(x, dtype=float), np.asarray(y, dtype=float)

    source = getattr(fn, "source", None)
    if (
        isinstance(source, np.ndarray)
        and source.ndim == 2
        and source.shape[1] >= 2
    ):
        return source[:, 0].astype(float), source[:, 1].astype(float)

    if domain is not None:
        lo, hi = domain
        xs = np.linspace(float(lo), float(hi), _CALLABLE_SAMPLES)
        ys = np.array([float(fn(v)) for v in xs], dtype=float)
        return xs, ys

    raise EngineValidationError("Curve has no discrete samples to decimate")


def list_curves(obj, catalog: dict) -> list[CurveInfo]:
    """Advertise the catalog curves that resolve to a Function on ``obj``."""
    infos: list[CurveInfo] = []
    for name, (label, unit, _x, _domain) in catalog.items():
        if isinstance(getattr(obj, name, None), Function):
            infos.append(
                CurveInfo(name=name, label=label, y_unit=unit or None)
            )
    return infos


def build_curve(obj, name: str, catalog: dict, max_points: int = 800) -> Curve:
    """Extract, decimate and type a single named curve from ``obj``."""
    if name not in catalog:
        raise EngineValidationError(
            f"Unknown curve '{name}'. "
            f"Available: {', '.join(sorted(catalog))}"
        )
    label, unit, x_label, domain = catalog[name]
    fn = getattr(obj, name, None)
    if not isinstance(fn, Function):
        raise EngineValidationError(
            f"Attribute '{name}' is not a plottable curve"
        )
    x, y = _function_xy(fn, domain)
    x_out, y_out = lttb(x, y, max_points)
    return Curve(
        name=name,
        x=x_out,
        y=y_out,
        x_label=x_label,
        y_label=_y_label(label, unit),
        n_points=len(x_out),
        source_points=int(x.shape[0]),
        decimated=len(x_out) < int(x.shape[0]),
    )


def build_trajectory(flight, max_points: int = 1000) -> TrajectoryCurve:
    """Decimate the 3-D trajectory, sampling x/y/z at shared indices.

    Indices are chosen by LTTB on the altitude profile (the most feature-rich
    axis), then applied to time and all three position axes so the sampled
    points stay aligned.
    """
    t = np.asarray(flight.x.x_array, dtype=float)
    x = np.asarray(flight.x.y_array, dtype=float)
    y = np.asarray(flight.y.y_array, dtype=float)
    z = np.asarray(flight.z.y_array, dtype=float)
    idx = lttb_indices(t, z, max_points)
    return TrajectoryCurve(
        t=t[idx].tolist(),
        x=x[idx].tolist(),
        y=y[idx].tolist(),
        z=z[idx].tolist(),
        n_points=len(idx),
        source_points=int(t.shape[0]),
        decimated=len(idx) < int(t.shape[0]),
    )


def build_attitude(flight, max_points: int = 1000) -> AttitudeCurve:
    """Decimate the attitude quaternion (e0..e3), sampled at shared indices.

    Indices are chosen by LTTB on e0 and applied to time and all four
    quaternion components so orientation frames stay aligned.
    """
    t = np.asarray(flight.e0.x_array, dtype=float)
    e0 = np.asarray(flight.e0.y_array, dtype=float)
    e1 = np.asarray(flight.e1.y_array, dtype=float)
    e2 = np.asarray(flight.e2.y_array, dtype=float)
    e3 = np.asarray(flight.e3.y_array, dtype=float)
    idx = lttb_indices(t, e0, max_points)
    return AttitudeCurve(
        t=t[idx].tolist(),
        e0=e0[idx].tolist(),
        e1=e1[idx].tolist(),
        e2=e2[idx].tolist(),
        e3=e3[idx].tolist(),
        n_points=len(idx),
        source_points=int(t.shape[0]),
        decimated=len(idx) < int(t.shape[0]),
    )
