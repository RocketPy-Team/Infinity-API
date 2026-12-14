"""Curated, agent-first MCP tool definitions for RocketPy Infinity-API."""

from __future__ import annotations

import asyncio
from copy import deepcopy
from typing import Any, Literal, Optional

from fastapi import HTTPException
from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from pydantic import ValidationError

from mcp.types import ToolAnnotations  # pylint: disable=wrong-import-order

from src import dependencies
from src.mcp.presets import get_preset_payload, list_presets_metadata
from src.mcp.schemas import (
    FlightComparisonResult,
    FlightSummaryResult,
    MotorSummaryResult,
    PresetMetadata,
    RocketGeometrySummary,
    TimeseriesCurve,
    ValidationReport,
    VariantComparisonItem,
    VariantSpec,
)
from src.mcp.summaries import (
    extract_flight_timeseries,
    summarize_flight,
    summarize_motor,
    summarize_rocket_geometry,
)
from src.mcp.validation import validate_flight_model
from src.models.environment import EnvironmentModel
from src.models.flight import FlightModel, FlightWithReferencesRequest
from src.models.motor import MotorModel
from src.models.rocket import RocketModel
from src.services.flight import FlightService
from src.services.motor import MotorService
from src.services.rocket import RocketService

EntityType = Literal["environment", "motor", "rocket", "flight"]

_ENTITY_SPEC: dict[str, tuple[type[Any], str]] = {
    "environment": (EnvironmentModel, "get_environment_controller"),
    "motor": (MotorModel, "get_motor_controller"),
    "rocket": (RocketModel, "get_rocket_controller"),
    "flight": (FlightModel, "get_flight_controller"),
}

_READ_ONLY = ToolAnnotations(
    readOnlyHint=True,
    destructiveHint=False,
    idempotentHint=True,
    openWorldHint=False,
)
_WRITE_SAFE = ToolAnnotations(
    readOnlyHint=False,
    destructiveHint=False,
    idempotentHint=False,
    openWorldHint=False,
)
_DESTRUCTIVE = ToolAnnotations(
    readOnlyHint=False,
    destructiveHint=True,
    idempotentHint=True,
    openWorldHint=False,
)


def _to_tool_error(exc: Exception) -> ToolError:
    if isinstance(exc, ToolError):
        return exc
    if isinstance(exc, HTTPException):
        return ToolError(f"HTTP {exc.status_code}: {exc.detail}")
    if isinstance(exc, ValidationError):
        return ToolError(f"Validation error: {exc}")
    return ToolError(str(exc))


def _deep_merge(
    base: dict[str, Any], overrides: dict[str, Any]
) -> dict[str, Any]:
    merged = deepcopy(base)
    for key, value in overrides.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _deep_merge(merged[key], value)
        else:
            merged[key] = deepcopy(value)
    return merged


async def _load_flight_model(
    flight: Optional[dict[str, Any]],
    flight_id: Optional[str],
) -> FlightModel:
    if flight is not None and flight_id is not None:
        raise ToolError("Provide either 'flight' or 'flight_id', not both.")
    if flight is None and flight_id is None:
        raise ToolError("Provide either 'flight' or 'flight_id'.")
    if flight is not None:
        try:
            return FlightModel.model_validate(flight)
        except ValidationError as exc:
            raise _to_tool_error(exc) from exc

    ctrl = dependencies.get_flight_controller()
    try:
        retrieved = await ctrl.get_flight_by_id(flight_id)
        return FlightModel.model_validate(retrieved.flight.model_dump())
    except Exception as exc:
        raise _to_tool_error(exc) from exc


def _run_flight_sim_sync(
    flight_model: FlightModel,
    *,
    flight_id: Optional[str] = None,
    include_timeseries: Optional[list[str]] = None,
    max_points: int = 30,
) -> FlightSummaryResult:
    flight_service = FlightService.from_flight_model(flight_model)
    motor_kind = (
        str(flight_model.rocket.motor.motor_kind)
        if flight_model.rocket.motor is not None
        else "EMPTY"
    )
    return summarize_flight(
        flight_service.flight,
        flight_id=flight_id,
        motor_kind=motor_kind,
        include_timeseries=include_timeseries,
        max_points=max_points,
    )


def _run_motor_sim_sync(
    motor_model: MotorModel,
    *,
    include_curves: Optional[list[str]] = None,
    max_points: int = 30,
) -> MotorSummaryResult:
    motor_service = MotorService.from_motor_model(motor_model)
    return summarize_motor(
        motor_service.motor,
        motor_kind=str(motor_model.motor_kind),
        include_curves=include_curves,
        max_points=max_points,
    )


def _run_timeseries_sync(
    flight_model: FlightModel,
    metrics: list[str],
    max_points: int,
    t_start: Optional[float],
    t_end: Optional[float],
) -> dict[str, TimeseriesCurve]:
    flight_service = FlightService.from_flight_model(flight_model)
    return extract_flight_timeseries(
        flight_service.flight,
        metrics,
        max_points=max_points,
        t_start=t_start,
        t_end=t_end,
    )


def _run_geometry_sync(
    rocket_model: RocketModel, rocket_id: Optional[str]
) -> RocketGeometrySummary:
    rocket_service = RocketService.from_rocket_model(rocket_model)
    return summarize_rocket_geometry(rocket_service, rocket_id=rocket_id)


def register_tools(mcp: FastMCP) -> None:
    """Register curated, agent-friendly tools on the FastMCP instance."""

    @mcp.tool(annotations=_READ_ONLY)
    async def list_presets() -> list[PresetMetadata]:
        """List available starter rocket flight presets and metadata."""
        return [PresetMetadata(**item) for item in list_presets_metadata()]

    @mcp.tool(annotations=_READ_ONLY)
    async def get_preset(name: str) -> dict[str, Any]:
        """Return a complete, valid FlightModel payload for a named preset.

        Use `list_presets` first to discover preset names.
        """
        try:
            return get_preset_payload(name)
        except KeyError as exc:
            raise _to_tool_error(exc) from exc

    @mcp.tool(annotations=_READ_ONLY)
    async def validate_flight_design(
        flight: Optional[dict[str, Any]] = None,
        flight_id: Optional[str] = None,
    ) -> ValidationReport:
        """Validate a flight design and compute static safety margins.

        Checks schema validity, RocketPy object construction, average TWR,
        initial static margin (calibers), rail length, and parachute setup
        without running the full 6-DOF trajectory integration.
        """
        flight_model = await _load_flight_model(flight, flight_id)
        return await asyncio.to_thread(validate_flight_model, flight_model)

    @mcp.tool(annotations=_WRITE_SAFE)
    async def simulate_flight_inline(
        flight: dict[str, Any],
        include_timeseries: Optional[list[str]] = None,
        max_points: int = 30,
        persist: bool = False,
    ) -> FlightSummaryResult:
        """Run a full 6-DOF RocketPy flight simulation from an inline spec.

        Returns concise engineering KPIs (apogee m/AGL, max speed/Mach,
        out-of-rail speed & stability, drift, parachute events) instead of
        giant raw arrays. Pass `include_timeseries` (e.g. ['altitude',
        'speed']) for downsampled curves. Set `persist=True` to store the
        flight in MongoDB and populate `flight_id`.
        """
        try:
            flight_model = FlightModel.model_validate(flight)
        except ValidationError as exc:
            raise _to_tool_error(exc) from exc

        try:
            summary = await asyncio.to_thread(
                _run_flight_sim_sync,
                flight_model,
                include_timeseries=include_timeseries,
                max_points=max_points,
            )
        except Exception as exc:
            raise _to_tool_error(exc) from exc

        if persist:
            ctrl = dependencies.get_flight_controller()
            try:
                created = await ctrl.post_flight(flight_model)
                return summary.model_copy(
                    update={"flight_id": created.flight_id}
                )
            except Exception as exc:
                raise _to_tool_error(exc) from exc

        return summary

    @mcp.tool(annotations=_READ_ONLY)
    async def compare_flight_variants(
        variants: list[VariantSpec],
        base_flight: Optional[dict[str, Any]] = None,
        base_flight_id: Optional[str] = None,
    ) -> FlightComparisonResult:
        """Compare up to 5 parameter-override variants against a baseline.

        Each variant deep-merges `overrides` onto the baseline FlightModel,
        simulates it statelessly, and reports apogee, max speed, rail-exit
        velocity, and drift deltas. Individual variant failures are isolated
        in the variant's `error` field.
        """
        if not variants:
            raise ToolError("Provide at least 1 variant to compare.")
        if len(variants) > 5:
            raise ToolError(
                "A maximum of 5 variants can be compared per call."
            )

        base_model = await _load_flight_model(base_flight, base_flight_id)
        base_dict = base_model.model_dump(mode="python")

        try:
            baseline = await asyncio.to_thread(
                _run_flight_sim_sync, base_model, flight_id=base_flight_id
            )
        except Exception as exc:
            raise _to_tool_error(exc) from exc

        async def _eval_variant(item: VariantSpec) -> VariantComparisonItem:
            try:
                merged = _deep_merge(base_dict, item.overrides)
                variant_model = FlightModel.model_validate(merged)
                summary = await asyncio.to_thread(
                    _run_flight_sim_sync, variant_model
                )
                delta_drift = (
                    round(
                        summary.drift_distance_m - baseline.drift_distance_m,
                        3,
                    )
                    if summary.drift_distance_m is not None
                    and baseline.drift_distance_m is not None
                    else None
                )
                return VariantComparisonItem(
                    name=item.name,
                    summary=summary,
                    delta_apogee_m=round(
                        summary.apogee_m - baseline.apogee_m, 3
                    ),
                    delta_max_speed_ms=round(
                        summary.max_speed_ms - baseline.max_speed_ms, 3
                    ),
                    delta_out_of_rail_velocity_ms=round(
                        summary.out_of_rail_velocity_ms
                        - baseline.out_of_rail_velocity_ms,
                        3,
                    ),
                    delta_drift_distance_m=delta_drift,
                )
            except Exception as exc:
                return VariantComparisonItem(
                    name=item.name,
                    error=str(exc),
                )

        results = await asyncio.gather(*(_eval_variant(v) for v in variants))
        return FlightComparisonResult(
            baseline=baseline, variants=list(results)
        )

    @mcp.tool(annotations=_READ_ONLY)
    async def simulate_motor_inline(
        motor: dict[str, Any],
        include_curves: Optional[list[str]] = None,
        max_points: int = 30,
    ) -> MotorSummaryResult:
        """Evaluate a MotorModel inline without persistence.

        Returns impulse class, total impulse, average/max thrust, burn time,
        and optional downsampled curves (`thrust`, `total_mass`,
        `propellant_mass`, `total_mass_flow_rate`).
        """
        try:
            motor_model = MotorModel.model_validate(motor)
            return await asyncio.to_thread(
                _run_motor_sim_sync,
                motor_model,
                include_curves=include_curves,
                max_points=max_points,
            )
        except Exception as exc:
            raise _to_tool_error(exc) from exc

    @mcp.tool(annotations=_READ_ONLY)
    async def get_entity(
        entity_type: EntityType,
        entity_id: str,
    ) -> dict[str, Any]:
        """Fetch a saved environment, motor, rocket, or flight by ID."""
        if entity_type not in _ENTITY_SPEC:
            raise ToolError(f"Unsupported entity_type: {entity_type}")
        _, getter_name = _ENTITY_SPEC[entity_type]
        ctrl = getattr(dependencies, getter_name)()
        method = getattr(ctrl, f"get_{entity_type}_by_id")
        try:
            result = await method(entity_id)
            return result.model_dump(mode="json")
        except Exception as exc:
            raise _to_tool_error(exc) from exc

    @mcp.tool(annotations=_WRITE_SAFE)
    async def save_entity(
        entity_type: EntityType,
        payload: dict[str, Any],
        entity_id: Optional[str] = None,
    ) -> dict[str, Any]:
        """Create (when entity_id is omitted) or update a saved entity."""
        if entity_type not in _ENTITY_SPEC:
            raise ToolError(f"Unsupported entity_type: {entity_type}")
        model_cls, getter_name = _ENTITY_SPEC[entity_type]
        try:
            model_obj = model_cls.model_validate(payload)
        except ValidationError as exc:
            raise _to_tool_error(exc) from exc

        ctrl = getattr(dependencies, getter_name)()
        try:
            if entity_id is None:
                created = await getattr(ctrl, f"post_{entity_type}")(model_obj)
                return created.model_dump(mode="json")
            await getattr(ctrl, f"put_{entity_type}_by_id")(
                entity_id, model_obj
            )
            return {
                "entity_type": entity_type,
                "entity_id": entity_id,
                "updated": True,
            }
        except Exception as exc:
            raise _to_tool_error(exc) from exc

    @mcp.tool(annotations=_DESTRUCTIVE)
    async def delete_entity(
        entity_type: EntityType,
        entity_id: str,
    ) -> dict[str, Any]:
        """Permanently delete a saved environment, motor, rocket, or flight."""
        if entity_type not in _ENTITY_SPEC:
            raise ToolError(f"Unsupported entity_type: {entity_type}")
        _, getter_name = _ENTITY_SPEC[entity_type]
        ctrl = getattr(dependencies, getter_name)()
        try:
            await getattr(ctrl, f"delete_{entity_type}_by_id")(entity_id)
            return {
                "entity_type": entity_type,
                "entity_id": entity_id,
                "deleted": True,
            }
        except Exception as exc:
            raise _to_tool_error(exc) from exc

    @mcp.tool(annotations=_WRITE_SAFE)
    async def create_flight_from_references(
        environment_id: str,
        rocket_id: str,
        flight: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        """Assemble and save a Flight from existing environment & rocket IDs."""
        ctrl = dependencies.get_flight_controller()
        try:
            req = FlightWithReferencesRequest.model_validate(
                {
                    "environment_id": environment_id,
                    "rocket_id": rocket_id,
                    "flight": flight or {},
                }
            )
            created = await ctrl.create_flight_from_references(req)
            return created.model_dump(mode="json")
        except Exception as exc:
            raise _to_tool_error(exc) from exc

    @mcp.tool(annotations=_READ_ONLY)
    async def simulate_saved_flight(
        flight_id: str,
        include_timeseries: Optional[list[str]] = None,
        max_points: int = 30,
    ) -> FlightSummaryResult:
        """Simulate a persisted flight by ID and return a compact summary."""
        flight_model = await _load_flight_model(None, flight_id)
        try:
            return await asyncio.to_thread(
                _run_flight_sim_sync,
                flight_model,
                flight_id=flight_id,
                include_timeseries=include_timeseries,
                max_points=max_points,
            )
        except Exception as exc:
            raise _to_tool_error(exc) from exc

    @mcp.tool(annotations=_READ_ONLY)
    async def get_flight_timeseries(
        metrics: list[str],
        flight_id: Optional[str] = None,
        flight: Optional[dict[str, Any]] = None,
        max_points: int = 40,
        t_start: Optional[float] = None,
        t_end: Optional[float] = None,
    ) -> dict[str, TimeseriesCurve]:
        """Extract downsampled trajectory curves for specific flight metrics.

        Supported metrics: altitude, speed, mach_number, acceleration,
        dynamic_pressure, angle_of_attack, stability_margin, x, y, z, vx,
        vy, vz, thrust.
        """
        if not metrics:
            raise ToolError("Provide at least one metric name.")
        flight_model = await _load_flight_model(flight, flight_id)
        try:
            return await asyncio.to_thread(
                _run_timeseries_sync,
                flight_model,
                metrics,
                max_points,
                t_start,
                t_end,
            )
        except Exception as exc:
            raise _to_tool_error(exc) from exc

    @mcp.tool(annotations=_READ_ONLY)
    async def get_rocket_geometry_summary(
        rocket_id: Optional[str] = None,
        rocket: Optional[dict[str, Any]] = None,
    ) -> RocketGeometrySummary:
        """Compute rocket geometry bounds, CG, CP, and static margin."""
        if rocket is not None and rocket_id is not None:
            raise ToolError(
                "Provide either 'rocket' or 'rocket_id', not both."
            )
        if rocket is None and rocket_id is None:
            raise ToolError("Provide either 'rocket' or 'rocket_id'.")

        if rocket is not None:
            try:
                rocket_model = RocketModel.model_validate(rocket)
            except ValidationError as exc:
                raise _to_tool_error(exc) from exc
        else:
            ctrl = dependencies.get_rocket_controller()
            try:
                retrieved = await ctrl.get_rocket_by_id(rocket_id)
                rocket_model = RocketModel.model_validate(
                    retrieved.rocket.model_dump()
                )
            except Exception as exc:
                raise _to_tool_error(exc) from exc

        try:
            return await asyncio.to_thread(
                _run_geometry_sync, rocket_model, rocket_id
            )
        except Exception as exc:
            raise _to_tool_error(exc) from exc
