"""MCP Resources and Resource Templates for RocketPy Infinity-API."""

from __future__ import annotations

import asyncio
import json
from typing import Any

from fastapi import HTTPException
from fastmcp import FastMCP
from fastmcp.exceptions import ResourceError

from src import dependencies
from src.mcp.presets import get_preset_payload, list_presets_metadata
from src.mcp.summaries import summarize_flight
from src.models.environment import EnvironmentModel
from src.models.flight import FlightModel
from src.models.motor import MotorModel
from src.models.rocket import RocketModel
from src.services.flight import FlightService

_CONVENTIONS_GUIDE = """# RocketPy & Infinity-API Engineering Conventions

## Units
All physical inputs and outputs use **SI units** unless noted:
- Length / position / altitude: meters (`m`)
- Mass: kilograms (`kg`)
- Time: seconds (`s`)
- Force / thrust: Newtons (`N`)
- Pressure: Pascals (`Pa`)
- Temperature: Kelvin (`K`)
- Density: `kg/m^3`
- Angles (inclination, heading, cant angle): degrees (`deg`)

## Coordinate Systems & Orientations
- **Rocket**: `coordinate_system_orientation` is `'tail_to_nose'` (default) or
  `'nose_to_tail'`. Static margin is in calibers (`cal`):
  `(cg - cp) / diameter` for `'tail_to_nose'` and `(cp - cg) / diameter` for
  `'nose_to_tail'` (positive = stable; recommended `>= 1.0 cal` off the rail,
  typically `1.5–3.5 cal`).
- **Motor**: `coordinate_system_orientation` is
  `'nozzle_to_combustion_chamber'` (default) or `'combustion_chamber_to_nozzle'`.
  `motor_kind` is one of `SOLID`, `LIQUID`, `HYBRID`, `GENERIC`.
- **Tanks (LIQUID / HYBRID)**: `tank_kind` is `LEVEL`, `MASS`, `MASS_FLOW`,
  or `ULLAGE`; `geometry.geometry_kind` is `cylindrical`, `spherical`, or
  `custom`.
- **Flight**: `inclination` is degrees from horizontal (`90` = vertical,
  `85` = 5 deg off vertical); `heading` is degrees clockwise from North.
  Optional `initial_solution` is a 14-element SI state vector
  `[t, x, y, z, vx, vy, vz, e0, e1, e2, e3, w1, w2, w3]` with a unit attitude
  quaternion `(e0..e3)` that bypasses the launch rail (for upper stages or
  air-starts); RocketPy still requires `rail_length > 0` (leave default `1.0`).

## Recommended Agent Workflow
1. Read `rocketpy://presets` or call `list_presets` + `get_preset` to start from
   a verified baseline.
2. Adjust parameters and call `validate_flight_design` before running a full
   simulation (fast static check for TWR, static margin, and parachutes).
3. Run `simulate_flight_inline` for compact KPIs, or `compare_flight_variants`
   for up to 5 parametric overrides at once.
4. Call `get_flight_timeseries` only for the specific curves you need.
5. Persist validated designs with `save_entity` or `simulate_flight_inline(...,
   persist=True)` and export via `rocketpy://flights/{flight_id}/kml` or
   `/notebook` / `/rpy`.
"""

_SCHEMA_MODELS: dict[str, type[Any]] = {
    "environment": EnvironmentModel,
    "motor": MotorModel,
    "rocket": RocketModel,
    "flight": FlightModel,
}


def _to_resource_error(exc: Exception) -> ResourceError:
    if isinstance(exc, ResourceError):
        return exc
    if isinstance(exc, HTTPException):
        return ResourceError(f"HTTP {exc.status_code}: {exc.detail}")
    return ResourceError(str(exc))


def _summarize_flight_sync(flight_model: FlightModel, flight_id: str) -> str:
    flight_service = FlightService.from_flight_model(flight_model)
    motor_kind = (
        str(flight_model.rocket.motor.motor_kind)
        if flight_model.rocket.motor is not None
        else "EMPTY"
    )
    summary = summarize_flight(
        flight_service.flight,
        flight_id=flight_id,
        motor_kind=motor_kind,
    )
    return summary.model_dump_json(indent=2)


def _export_flight_kml_sync(flight_model: FlightModel) -> str:
    flight_service = FlightService.from_flight_model(flight_model)
    return flight_service.get_flight_kml().decode("utf-8")


def _export_flight_rpy_sync(flight_model: FlightModel) -> str:
    flight_service = FlightService.from_flight_model(flight_model)
    return flight_service.get_flight_rpy().decode("utf-8")


def register_resources(mcp: FastMCP) -> None:
    """Register static and templated MCP resources on the FastMCP server."""

    @mcp.resource(
        "rocketpy://guide/conventions",
        name="RocketPy Conventions Guide",
        description=(
            "SI units, coordinate-frame orientations, motor/tank kinds, "
            "and recommended simulation workflow."
        ),
        mime_type="text/markdown",
    )
    async def conventions_guide() -> str:
        return _CONVENTIONS_GUIDE

    @mcp.resource(
        "rocketpy://schemas/{entity_type}",
        name="Entity JSON Schema",
        description=(
            "JSON Schema for environment, motor, rocket, or flight payloads."
        ),
        mime_type="application/json",
    )
    async def entity_schema(entity_type: str) -> str:
        model_cls = _SCHEMA_MODELS.get(entity_type)
        if model_cls is None:
            available = ", ".join(sorted(_SCHEMA_MODELS))
            raise ResourceError(
                f"Unknown entity_type '{entity_type}'. Choose: {available}"
            )
        return json.dumps(model_cls.model_json_schema(), indent=2)

    @mcp.resource(
        "rocketpy://presets",
        name="Flight Presets Index",
        description="Catalog of verified baseline RocketPy flight presets.",
        mime_type="application/json",
    )
    async def presets_index() -> str:
        return json.dumps(list_presets_metadata(), indent=2)

    @mcp.resource(
        "rocketpy://presets/{preset_name}",
        name="Flight Preset Payload",
        description="Complete FlightModel JSON payload for a named preset.",
        mime_type="application/json",
    )
    async def preset_payload(preset_name: str) -> str:
        try:
            payload = get_preset_payload(preset_name)
        except KeyError as exc:
            raise ResourceError(str(exc)) from exc
        return json.dumps(payload, indent=2)

    @mcp.resource(
        "rocketpy://flights/{flight_id}/summary",
        name="Saved Flight Summary",
        description="Simulate a persisted flight and return summary JSON.",
        mime_type="application/json",
    )
    async def flight_summary_resource(flight_id: str) -> str:
        ctrl = dependencies.get_flight_controller()
        try:
            retrieved = await ctrl.get_flight_by_id(flight_id)
            flight_model = FlightModel.model_validate(
                retrieved.flight.model_dump()
            )
            return await asyncio.to_thread(
                _summarize_flight_sync, flight_model, flight_id
            )
        except Exception as exc:
            raise _to_resource_error(exc) from exc

    @mcp.resource(
        "rocketpy://flights/{flight_id}/kml",
        name="Saved Flight KML Trajectory",
        description="Google Earth KML trajectory XML for a persisted flight.",
        mime_type="application/vnd.google-earth.kml+xml",
    )
    async def flight_kml_resource(flight_id: str) -> str:
        ctrl = dependencies.get_flight_controller()
        try:
            retrieved = await ctrl.get_flight_by_id(flight_id)
            flight_model = FlightModel.model_validate(
                retrieved.flight.model_dump()
            )
            return await asyncio.to_thread(
                _export_flight_kml_sync, flight_model
            )
        except Exception as exc:
            raise _to_resource_error(exc) from exc

    @mcp.resource(
        "rocketpy://flights/{flight_id}/notebook",
        name="Saved Flight Jupyter Notebook",
        description="Auto-generated .ipynb analysis notebook JSON.",
        mime_type="application/x-ipynb+json",
    )
    async def flight_notebook_resource(flight_id: str) -> str:
        ctrl = dependencies.get_flight_controller()
        try:
            notebook = await ctrl.get_flight_notebook(flight_id)
            return json.dumps(notebook, indent=2)
        except Exception as exc:
            raise _to_resource_error(exc) from exc

    @mcp.resource(
        "rocketpy://flights/{flight_id}/rpy",
        name="Saved Flight Portable .rpy",
        description="Portable JSON .rpy export for RocketPy.",
        mime_type="application/json",
    )
    async def flight_rpy_resource(flight_id: str) -> str:
        ctrl = dependencies.get_flight_controller()
        try:
            retrieved = await ctrl.get_flight_by_id(flight_id)
            flight_model = FlightModel.model_validate(
                retrieved.flight.model_dump()
            )
            return await asyncio.to_thread(
                _export_flight_rpy_sync, flight_model
            )
        except Exception as exc:
            raise _to_resource_error(exc) from exc
