"""Compact Pydantic output and input schemas for the Infinity MCP server."""

from __future__ import annotations

from typing import Any, Literal, Optional

from pydantic import BaseModel, Field


class PresetMetadata(BaseModel):
    name: str
    description: str
    target_use_case: str
    motor_kind: str
    environment: dict[str, float]


class ValidationFinding(BaseModel):
    severity: Literal["error", "warning", "info"]
    code: str
    message: str
    value: Optional[float] = None
    threshold: Optional[float] = None


class DesignStaticSummary(BaseModel):
    rocket_dry_mass_kg: float
    motor_dry_mass_kg: float
    propellant_mass_kg: float
    liftoff_mass_kg: float
    average_thrust_n: float
    average_twr: float
    initial_static_margin_cal: Optional[float] = None
    center_of_mass_m: Optional[float] = None
    center_of_pressure_m: Optional[float] = None


class ValidationReport(BaseModel):
    valid: bool
    findings: list[ValidationFinding] = Field(default_factory=list)
    static_summary: Optional[DesignStaticSummary] = None


class TimeseriesCurve(BaseModel):
    metric: str
    unit: str
    points: list[tuple[float, float]]


class MotorSummaryResult(BaseModel):
    motor_kind: str
    impulse_class: str
    total_impulse_ns: float
    average_thrust_n: float
    max_thrust_n: float
    burn_duration_s: float
    dry_mass_kg: float
    propellant_initial_mass_kg: float
    curves: Optional[dict[str, TimeseriesCurve]] = None


class FlightSummaryResult(BaseModel):
    flight_id: Optional[str] = None
    apogee_m: float
    apogee_agl_m: float
    apogee_time_s: float
    max_speed_ms: float
    max_mach: float
    max_acceleration_ms2: float
    max_dynamic_pressure_pa: float
    out_of_rail_time_s: float
    out_of_rail_velocity_ms: float
    out_of_rail_stability_margin_cal: Optional[float] = None
    initial_stability_margin_cal: Optional[float] = None
    min_stability_margin_cal: Optional[float] = None
    max_stability_margin_cal: Optional[float] = None
    t_final_s: float
    impact_velocity_ms: Optional[float] = None
    impact_x_m: Optional[float] = None
    impact_y_m: Optional[float] = None
    drift_distance_m: Optional[float] = None
    parachute_events: list[dict[str, Any]] = Field(default_factory=list)
    motor_summary: Optional[MotorSummaryResult] = None
    warnings: list[str] = Field(default_factory=list)
    timeseries: Optional[dict[str, TimeseriesCurve]] = None


class VariantSpec(BaseModel):
    name: str
    overrides: dict[str, Any] = Field(default_factory=dict)


class VariantComparisonItem(BaseModel):
    name: str
    summary: Optional[FlightSummaryResult] = None
    delta_apogee_m: Optional[float] = None
    delta_max_speed_ms: Optional[float] = None
    delta_out_of_rail_velocity_ms: Optional[float] = None
    delta_drift_distance_m: Optional[float] = None
    error: Optional[str] = None


class FlightComparisonResult(BaseModel):
    baseline: FlightSummaryResult
    variants: list[VariantComparisonItem]


class RocketGeometrySummary(BaseModel):
    rocket_id: Optional[str] = None
    radius_m: float
    bounds_x_m: tuple[float, float]
    bounds_y_m: tuple[float, float]
    total_length_m: float
    center_of_mass_m: Optional[float] = None
    center_of_pressure_m: Optional[float] = None
    static_margin_cal: Optional[float] = None
    coordinate_system_orientation: str
    surface_summary: list[dict[str, Any]] = Field(default_factory=list)
