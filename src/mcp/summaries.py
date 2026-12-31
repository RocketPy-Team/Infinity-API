"""Compact engineering summary and timeseries helpers for MCP tools."""

from __future__ import annotations

import math
from typing import Any, Optional

import numpy as np

from src.mcp.schemas import (
    FlightSummaryResult,
    MotorSummaryResult,
    RocketGeometrySummary,
    TimeseriesCurve,
)
from src.services.rocket import RocketService

_IMPULSE_CLASSES: tuple[tuple[float, str], ...] = (
    (0.3125, "Micro"),
    (0.625, "1/4A"),
    (1.25, "1/2A"),
    (2.5, "A"),
    (5.0, "B"),
    (10.0, "C"),
    (20.0, "D"),
    (40.0, "E"),
    (80.0, "F"),
    (160.0, "G"),
    (320.0, "H"),
    (640.0, "I"),
    (1280.0, "J"),
    (2560.0, "K"),
    (5120.0, "L"),
    (10240.0, "M"),
    (20480.0, "N"),
    (40960.0, "O"),
)

_FLIGHT_METRIC_UNITS: dict[str, str] = {
    "altitude": "m",
    "speed": "m/s",
    "mach_number": "Mach",
    "acceleration": "m/s^2",
    "dynamic_pressure": "Pa",
    "angle_of_attack": "deg",
    "stability_margin": "cal",
    "x": "m",
    "y": "m",
    "z": "m",
    "vx": "m/s",
    "vy": "m/s",
    "vz": "m/s",
    "thrust": "N",
}

_MOTOR_CURVE_UNITS: dict[str, str] = {
    "thrust": "N",
    "total_mass": "kg",
    "propellant_mass": "kg",
    "total_mass_flow_rate": "kg/s",
}


def _safe_float(value: Any, default: Optional[float] = 0.0) -> Optional[float]:
    if value is None:
        return default
    try:
        num = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(num):
        return default
    return num


def classify_motor_impulse(total_impulse_ns: float) -> str:
    """Return NAR/TRA impulse letter class for a total impulse in N*s."""
    impulse = max(0.0, float(total_impulse_ns))
    for upper_bound, label in _IMPULSE_CLASSES:
        if impulse <= upper_bound:
            return label
    return "O+"


def _sample_function(
    fn: Any,
    t_min: float,
    t_max: float,
    max_points: int,
) -> list[tuple[float, float]]:
    count = max(5, min(int(max_points), 200))
    if t_max <= t_min:
        t_values = [t_min]
    else:
        t_values = np.linspace(t_min, t_max, count).tolist()

    points: list[tuple[float, float]] = []
    for t in t_values:
        try:
            y = float(fn(t))
        except Exception:
            continue
        if math.isfinite(y):
            points.append((round(float(t), 4), round(y, 6)))
    return points


def summarize_motor(
    rocketpy_motor: Any,
    motor_kind: str,
    include_curves: Optional[list[str]] = None,
    max_points: int = 30,
) -> MotorSummaryResult:
    """Build a compact MotorSummaryResult from a RocketPy Motor object."""
    total_impulse = _safe_float(
        getattr(rocketpy_motor, "total_impulse", 0.0), 0.0
    )
    burn_time = getattr(rocketpy_motor, "burn_time", (0.0, 0.0))
    t_start = float(burn_time[0]) if isinstance(burn_time, tuple) else 0.0
    burn_dur = _safe_float(getattr(rocketpy_motor, "burn_duration", 0.0), 0.0)
    t_end = t_start + (burn_dur or 0.0)

    curves: Optional[dict[str, TimeseriesCurve]] = None
    if include_curves:
        curves = {}
        for metric in include_curves:
            if metric not in _MOTOR_CURVE_UNITS:
                raise ValueError(
                    f"Unsupported motor curve '{metric}'. Supported: "
                    f"{', '.join(sorted(_MOTOR_CURVE_UNITS))}"
                )
            fn = getattr(rocketpy_motor, metric, None)
            if fn is not None:
                curves[metric] = TimeseriesCurve(
                    metric=metric,
                    unit=_MOTOR_CURVE_UNITS[metric],
                    points=_sample_function(fn, t_start, t_end, max_points),
                )

    return MotorSummaryResult(
        motor_kind=str(motor_kind),
        impulse_class=classify_motor_impulse(total_impulse or 0.0),
        total_impulse_ns=round(total_impulse or 0.0, 3),
        average_thrust_n=round(
            _safe_float(getattr(rocketpy_motor, "average_thrust", 0.0), 0.0)
            or 0.0,
            3,
        ),
        max_thrust_n=round(
            _safe_float(getattr(rocketpy_motor, "max_thrust", 0.0), 0.0)
            or 0.0,
            3,
        ),
        burn_duration_s=round(burn_dur or 0.0, 4),
        dry_mass_kg=round(
            _safe_float(getattr(rocketpy_motor, "dry_mass", 0.0), 0.0) or 0.0,
            4,
        ),
        propellant_initial_mass_kg=round(
            _safe_float(
                getattr(rocketpy_motor, "propellant_initial_mass", 0.0), 0.0
            )
            or 0.0,
            4,
        ),
        curves=curves,
    )


def extract_flight_timeseries(
    rocketpy_flight: Any,
    metrics: list[str],
    max_points: int = 40,
    t_start: Optional[float] = None,
    t_end: Optional[float] = None,
) -> dict[str, TimeseriesCurve]:
    """Sample requested flight curves evenly without dumping raw arrays."""
    t_initial = _safe_float(getattr(rocketpy_flight, "t_initial", 0.0), 0.0)
    if t_initial is None:
        t_initial = 0.0
    t_final = _safe_float(
        getattr(rocketpy_flight, "t_final", t_initial), t_initial
    )
    if t_final is None or t_final < t_initial:
        t_final = t_initial
    start = (
        t_initial
        if t_start is None
        else min(t_final, max(t_initial, float(t_start)))
    )
    end = (
        t_final
        if t_end is None
        else min(t_final, max(t_initial, float(t_end)))
    )
    if end < start:
        start, end = end, start

    curves: dict[str, TimeseriesCurve] = {}
    for metric in metrics:
        if metric not in _FLIGHT_METRIC_UNITS:
            raise ValueError(
                f"Unsupported flight metric '{metric}'. Supported: "
                f"{', '.join(sorted(_FLIGHT_METRIC_UNITS))}"
            )
        if metric == "thrust":
            motor = getattr(rocketpy_flight.rocket, "motor", None)
            fn = getattr(motor, "thrust", None) if motor is not None else None
        else:
            fn = getattr(rocketpy_flight, metric, None)
        if fn is None:
            continue
        curves[metric] = TimeseriesCurve(
            metric=metric,
            unit=_FLIGHT_METRIC_UNITS[metric],
            points=_sample_function(fn, start, end, max_points),
        )
    return curves


def _flight_has_impact(rocketpy_flight: Any) -> bool:
    """Return True when the simulation reached ground impact."""
    impact_state = getattr(rocketpy_flight, "impact_state", None)
    if impact_state is not None:
        try:
            return len(impact_state) > 1
        except TypeError:
            pass
    return hasattr(rocketpy_flight, "z_impact")


def summarize_flight(
    rocketpy_flight: Any,
    *,
    flight_id: Optional[str] = None,
    motor_kind: Optional[str] = None,
    include_timeseries: Optional[list[str]] = None,
    max_points: int = 30,
) -> FlightSummaryResult:
    """Summarize a solved RocketPy Flight into scalar metrics and warnings."""
    elevation = (
        _safe_float(getattr(rocketpy_flight.env, "elevation", 0.0), 0.0) or 0.0
    )
    apogee = _safe_float(getattr(rocketpy_flight, "apogee", 0.0), 0.0) or 0.0

    impact_velocity_ms: Optional[float] = None
    impact_x_m: Optional[float] = None
    impact_y_m: Optional[float] = None
    drift_distance_m: Optional[float] = None
    if _flight_has_impact(rocketpy_flight):
        impact_x = (
            _safe_float(getattr(rocketpy_flight, "x_impact", 0.0), 0.0) or 0.0
        )
        impact_y = (
            _safe_float(getattr(rocketpy_flight, "y_impact", 0.0), 0.0) or 0.0
        )
        impact_vel = (
            _safe_float(getattr(rocketpy_flight, "impact_velocity", 0.0), 0.0)
            or 0.0
        )
        impact_velocity_ms = round(impact_vel, 3)
        impact_x_m = round(impact_x, 3)
        impact_y_m = round(impact_y, 3)
        drift_distance_m = round(math.hypot(impact_x, impact_y), 3)

    warnings_list: list[str] = []
    out_of_rail_stab = _safe_float(
        getattr(rocketpy_flight, "out_of_rail_stability_margin", None), None
    )
    if out_of_rail_stab is not None and out_of_rail_stab < 1.0:
        warnings_list.append(
            f"Low out-of-rail stability margin ({out_of_rail_stab:.2f} cal)"
        )
    out_of_rail_vel = (
        _safe_float(getattr(rocketpy_flight, "out_of_rail_velocity", 0.0), 0.0)
        or 0.0
    )
    if (
        not getattr(rocketpy_flight, "_initial_solution_given", False)
        and out_of_rail_vel < 15.0
    ):
        warnings_list.append(
            f"Low rail-exit velocity ({out_of_rail_vel:.2f} m/s)"
        )

    parachute_events = [
        {"name": parachute.name, "time_s": round(float(deploy_time), 3)}
        for deploy_time, parachute in getattr(
            rocketpy_flight, "parachute_events", []
        )
    ]

    motor_summary = None
    motor = getattr(rocketpy_flight.rocket, "motor", None)
    if motor is not None:
        resolved_kind = motor_kind or type(motor).__name__.upper()
        motor_summary = summarize_motor(motor, resolved_kind)

    timeseries = None
    if include_timeseries:
        timeseries = extract_flight_timeseries(
            rocketpy_flight,
            include_timeseries,
            max_points=max_points,
        )

    return FlightSummaryResult(
        flight_id=flight_id,
        apogee_m=round(apogee, 3),
        apogee_agl_m=round(apogee - elevation, 3),
        apogee_time_s=round(
            _safe_float(getattr(rocketpy_flight, "apogee_time", 0.0), 0.0)
            or 0.0,
            3,
        ),
        max_speed_ms=round(
            _safe_float(getattr(rocketpy_flight, "max_speed", 0.0), 0.0)
            or 0.0,
            3,
        ),
        max_mach=round(
            _safe_float(getattr(rocketpy_flight, "max_mach_number", 0.0), 0.0)
            or 0.0,
            4,
        ),
        max_acceleration_ms2=round(
            _safe_float(getattr(rocketpy_flight, "max_acceleration", 0.0), 0.0)
            or 0.0,
            3,
        ),
        max_dynamic_pressure_pa=round(
            _safe_float(
                getattr(rocketpy_flight, "max_dynamic_pressure", 0.0), 0.0
            )
            or 0.0,
            2,
        ),
        out_of_rail_time_s=round(
            _safe_float(getattr(rocketpy_flight, "out_of_rail_time", 0.0), 0.0)
            or 0.0,
            4,
        ),
        out_of_rail_velocity_ms=round(out_of_rail_vel, 3),
        out_of_rail_stability_margin_cal=(
            round(out_of_rail_stab, 3)
            if out_of_rail_stab is not None
            else None
        ),
        initial_stability_margin_cal=_safe_float(
            getattr(rocketpy_flight, "initial_stability_margin", None), None
        ),
        min_stability_margin_cal=_safe_float(
            getattr(rocketpy_flight, "min_stability_margin", None), None
        ),
        max_stability_margin_cal=_safe_float(
            getattr(rocketpy_flight, "max_stability_margin", None), None
        ),
        t_final_s=round(
            _safe_float(getattr(rocketpy_flight, "t_final", 0.0), 0.0) or 0.0,
            3,
        ),
        impact_velocity_ms=impact_velocity_ms,
        impact_x_m=impact_x_m,
        impact_y_m=impact_y_m,
        drift_distance_m=drift_distance_m,
        parachute_events=parachute_events,
        motor_summary=motor_summary,
        warnings=warnings_list,
        timeseries=timeseries,
    )


def summarize_rocket_geometry(
    rocket_service: RocketService,
    *,
    rocket_id: Optional[str] = None,
) -> RocketGeometrySummary:
    """Summarize rocket drawing geometry bounds, CG, CP, and surfaces."""
    geom = rocket_service.get_drawing_geometry()
    rocket = rocket_service.rocket
    x_min = float(geom.bounds.x_min)
    x_max = float(geom.bounds.x_max)
    y_min = float(geom.bounds.y_min)
    y_max = float(geom.bounds.y_max)

    surface_summary: list[dict[str, Any]] = []
    for nose in geom.nose_cones:
        surface_summary.append(
            {
                "type": "nose_cone",
                "name": nose.name,
                "kind": nose.kind,
                "position_m": round(float(nose.position), 4),
            }
        )
    for fin in geom.fins:
        surface_summary.append(
            {
                "type": "fins",
                "name": fin.name,
                "kind": fin.kind,
                "count": fin.n,
                "position_m": round(float(fin.position), 4),
            }
        )
    for tail in geom.tails:
        surface_summary.append(
            {
                "type": "tail",
                "name": tail.name,
                "position_m": round(float(tail.position), 4),
            }
        )

    return RocketGeometrySummary(
        rocket_id=rocket_id,
        radius_m=float(geom.radius),
        bounds_x_m=(round(x_min, 4), round(x_max, 4)),
        bounds_y_m=(round(y_min, 4), round(y_max, 4)),
        total_length_m=round(max(0.0, x_max - x_min), 4),
        center_of_mass_m=_safe_float(rocket.center_of_mass(0), None),
        center_of_pressure_m=_safe_float(rocket.cp_position(0), None),
        static_margin_cal=_safe_float(rocket.static_margin(0), None),
        coordinate_system_orientation=geom.coordinate_system_orientation,
        surface_summary=surface_summary,
    )
