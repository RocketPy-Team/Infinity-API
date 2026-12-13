"""Agent-first FastMCP server wiring for RocketPy Infinity-API."""

from __future__ import annotations

from typing import Optional

from fastapi import FastAPI
from fastmcp import FastMCP

from src.mcp.prompts import register_prompts
from src.mcp.resources import register_resources
from src.mcp.tools import register_tools
from src.telemetry import get_app_version

SERVER_INSTRUCTIONS = (
    "RocketPy Infinity-API MCP Server for 6-DOF high-power rocketry "
    "simulation.\n"
    "- All physical quantities use SI units (meters, kilograms, seconds, "
    "Newtons, Pascals, Kelvin) and degrees for launch inclination/heading.\n"
    "- Rocket coordinates default to 'tail_to_nose'; motor coordinates default "
    "to 'nozzle_to_combustion_chamber'. Read rocketpy://guide/conventions or "
    "rocketpy://schemas/{entity_type} before constructing custom models.\n"
    "- Prefer starting from `list_presets` / `get_preset`, checking static "
    "safety with `validate_flight_design`, and running `simulate_flight_inline` "
    "or `compare_flight_variants` rather than guessing payloads.\n"
    "- Use `get_flight_timeseries` only when curve samples are needed."
)


def build_mcp(app: Optional[FastAPI] = None) -> FastMCP:
    """Create or return the cached curated FastMCP server.

    When `app` is provided, caches the created instance on `app.state.mcp`.
    """
    if app is not None and hasattr(app.state, "mcp"):
        return app.state.mcp  # type: ignore[attr-defined]

    name = app.title if app is not None else "Infinity API"
    mcp = FastMCP(
        name=name,
        instructions=SERVER_INSTRUCTIONS,
        version=get_app_version(),
    )
    register_tools(mcp)
    register_resources(mcp)
    register_prompts(mcp)

    if app is not None:
        app.state.mcp = mcp  # type: ignore[attr-defined]
    return mcp
