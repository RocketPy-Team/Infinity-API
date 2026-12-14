"""Tests for the curated agent-first Infinity MCP server."""

from __future__ import annotations

from copy import deepcopy
import json
from unittest.mock import AsyncMock, MagicMock

from fastapi import FastAPI
from fastmcp.client import Client
from fastmcp.exceptions import ToolError
from httpx import ASGITransport, AsyncClient
import pytest

from src import dependencies
from src.api import app
from src.mcp.presets import get_preset_payload
from src.mcp.server import SERVER_INSTRUCTIONS, build_mcp
from src.models.flight import FlightModel
from src.views.flight import FlightCreated, FlightRetrieved, FlightView


def _unwrap_data(result):
    if result.content:
        return json.loads(result.content[0].text)
    return result.data


@pytest.fixture(autouse=True)
def reset_mcp_state():
    if hasattr(app.state, "mcp"):
        delattr(app.state, "mcp")
    yield
    if hasattr(app.state, "mcp"):
        delattr(app.state, "mcp")


@pytest.mark.asyncio
async def test_mcp_exposes_curated_tools_and_annotations():
    dummy_app = FastAPI(title="Infinity API")
    mcp_server = build_mcp(dummy_app)
    assert build_mcp(dummy_app) is mcp_server
    assert mcp_server.instructions == SERVER_INSTRUCTIONS

    async with Client(mcp_server) as client:
        tools = await client.list_tools()

    by_name = {tool.name: tool for tool in tools}
    expected = {
        "list_presets",
        "get_preset",
        "validate_flight_design",
        "simulate_flight_inline",
        "compare_flight_variants",
        "simulate_motor_inline",
        "get_entity",
        "save_entity",
        "delete_entity",
        "create_flight_from_references",
        "simulate_saved_flight",
        "get_flight_timeseries",
        "get_rocket_geometry_summary",
    }
    assert set(by_name) == expected

    # Ensure raw binary / multipart upload routes are excluded.
    for forbidden in (
        "get_rocketpy_flight_rpy_flights",
        "import_flight_from_rpy_flights",
        "get_rocketpy_motor_binary_motors",
    ):
        assert forbidden not in by_name

    read_only_tools = (
        "list_presets",
        "get_preset",
        "validate_flight_design",
        "compare_flight_variants",
        "simulate_motor_inline",
        "get_entity",
        "simulate_saved_flight",
        "get_flight_timeseries",
        "get_rocket_geometry_summary",
    )
    for name in read_only_tools:
        assert by_name[name].annotations.read_only_hint is True
        assert by_name[name].annotations.destructive_hint is False

    assert by_name["delete_entity"].annotations.destructive_hint is True
    assert by_name["save_entity"].annotations.destructive_hint is False


@pytest.mark.asyncio
async def test_mcp_resources_and_prompts():
    mcp_server = build_mcp()
    async with Client(mcp_server) as client:
        resources = await client.list_resources()
        templates = await client.list_resource_templates()
        prompts = await client.list_prompts()

        resource_uris = {str(item.uri) for item in resources}
        assert resource_uris == {
            "rocketpy://guide/conventions",
            "rocketpy://presets",
        }

        template_uris = {item.uri_template for item in templates}
        assert template_uris == {
            "rocketpy://schemas/{entity_type}",
            "rocketpy://presets/{preset_name}",
            "rocketpy://flights/{flight_id}/summary",
            "rocketpy://flights/{flight_id}/kml",
            "rocketpy://flights/{flight_id}/notebook",
            "rocketpy://flights/{flight_id}/rpy",
        }

        prompt_names = {item.name for item in prompts}
        assert prompt_names == {
            "design_rocket_mission",
            "analyze_flight_safety",
            "optimize_parameter_sweep",
        }

        guide = await client.read_resource("rocketpy://guide/conventions")
        assert "SI units" in guide[0].text
        assert "tail_to_nose" in guide[0].text

        schema = await client.read_resource("rocketpy://schemas/flight")
        schema_json = json.loads(schema[0].text)
        assert "environment" in schema_json["properties"]

        preset_raw = await client.read_resource(
            "rocketpy://presets/hobby_solid"
        )
        preset_json = json.loads(preset_raw[0].text)
        assert preset_json["rocket"]["motor"]["motor_kind"] == "GENERIC"

        prompt_res = await client.get_prompt(
            "design_rocket_mission", {"target_apogee_m": 1200.0}
        )
        assert "1200.0 m" in prompt_res.messages[0].content.text


@pytest.mark.asyncio
async def test_stateless_presets_validation_and_simulation():
    mcp_server = build_mcp()
    async with Client(mcp_server) as client:
        presets = _unwrap_data(await client.call_tool("list_presets", {}))
        names = {item["name"] for item in presets}
        assert {"calisto_solid", "hobby_solid"} <= names

        hobby = _unwrap_data(
            await client.call_tool("get_preset", {"name": "hobby_solid"})
        )

        validation = _unwrap_data(
            await client.call_tool("validate_flight_design", {"flight": hobby})
        )
        assert validation["valid"] is True
        assert validation["static_summary"]["average_twr"] > 5.0

        overweight = deepcopy(hobby)
        overweight["rocket"]["mass"] = 120.0
        bad_validation = _unwrap_data(
            await client.call_tool(
                "validate_flight_design", {"flight": overweight}
            )
        )
        assert bad_validation["valid"] is False
        assert any(
            f["code"] == "TWR_TOO_LOW" and f["severity"] == "error"
            for f in bad_validation["findings"]
        )

        sim = _unwrap_data(
            await client.call_tool(
                "simulate_flight_inline",
                {
                    "flight": hobby,
                    "include_timeseries": ["altitude", "speed"],
                    "max_points": 12,
                },
            )
        )
        assert sim["apogee_agl_m"] > 100.0
        assert sim["out_of_rail_velocity_ms"] > 15.0
        assert len(sim["timeseries"]["altitude"]["points"]) == 12

        motor_sim = _unwrap_data(
            await client.call_tool(
                "simulate_motor_inline",
                {
                    "motor": hobby["rocket"]["motor"],
                    "include_curves": ["thrust"],
                    "max_points": 10,
                },
            )
        )
        assert motor_sim["total_impulse_ns"] > 100.0
        assert motor_sim["impulse_class"] != ""
        assert len(motor_sim["curves"]["thrust"]["points"]) == 10

        comparison = _unwrap_data(
            await client.call_tool(
                "compare_flight_variants",
                {
                    "base_flight": hobby,
                    "variants": [
                        {
                            "name": "tilted_75",
                            "overrides": {"inclination": 75.0},
                        },
                        {
                            "name": "bad_variant",
                            "overrides": {"rail_length": "not-a-number"},
                        },
                    ],
                },
            )
        )
        assert len(comparison["variants"]) == 2
        tilted, broken = comparison["variants"]
        assert tilted["error"] is None
        assert tilted["delta_apogee_m"] < 0
        assert tilted["delta_drift_distance_m"] != 0
        assert broken["error"] is not None

        curves = _unwrap_data(
            await client.call_tool(
                "get_flight_timeseries",
                {
                    "flight": hobby,
                    "metrics": ["mach_number"],
                    "max_points": 8,
                },
            )
        )
        assert len(curves["mach_number"]["points"]) == 8

        geom = _unwrap_data(
            await client.call_tool(
                "get_rocket_geometry_summary", {"rocket": hobby["rocket"]}
            )
        )
        assert geom["total_length_m"] > 0.5
        assert geom["static_margin_cal"] > 1.0


@pytest.mark.asyncio
async def test_persisted_tools_and_resources_with_mock_controllers(
    monkeypatch,
):
    hobby = get_preset_payload("hobby_solid")
    flight_model = FlightModel.model_validate(hobby)
    retrieved = FlightRetrieved(
        flight=FlightView(flight_id="f-1", **flight_model.model_dump())
    )

    mock_flight_ctrl = MagicMock()
    mock_flight_ctrl.get_flight_by_id = AsyncMock(return_value=retrieved)
    mock_flight_ctrl.post_flight = AsyncMock(
        return_value=FlightCreated(flight_id="f-new")
    )
    mock_flight_ctrl.put_flight_by_id = AsyncMock(return_value=None)
    mock_flight_ctrl.delete_flight_by_id = AsyncMock(return_value=None)
    mock_flight_ctrl.create_flight_from_references = AsyncMock(
        return_value=FlightCreated(flight_id="f-ref")
    )
    mock_flight_ctrl.get_flight_kml = AsyncMock(
        return_value=b"<kml><Document/></kml>"
    )
    mock_flight_ctrl.get_flight_notebook = AsyncMock(
        return_value={"nbformat": 4, "cells": []}
    )

    monkeypatch.setattr(
        dependencies, "get_flight_controller", lambda: mock_flight_ctrl
    )

    mcp_server = build_mcp()
    async with Client(mcp_server) as client:
        fetched = _unwrap_data(
            await client.call_tool(
                "get_entity",
                {"entity_type": "flight", "entity_id": "f-1"},
            )
        )
        assert fetched["flight"]["flight_id"] == "f-1"

        created = _unwrap_data(
            await client.call_tool(
                "save_entity",
                {"entity_type": "flight", "payload": hobby},
            )
        )
        assert created["flight_id"] == "f-new"

        updated = _unwrap_data(
            await client.call_tool(
                "save_entity",
                {
                    "entity_type": "flight",
                    "entity_id": "f-1",
                    "payload": hobby,
                },
            )
        )
        assert updated["updated"] is True

        ref_created = _unwrap_data(
            await client.call_tool(
                "create_flight_from_references",
                {
                    "environment_id": "e-1",
                    "rocket_id": "r-1",
                    "flight": {"rail_length": 4.0},
                },
            )
        )
        assert ref_created["flight_id"] == "f-ref"

        saved_sim = _unwrap_data(
            await client.call_tool(
                "simulate_saved_flight", {"flight_id": "f-1"}
            )
        )
        assert saved_sim["flight_id"] == "f-1"
        assert saved_sim["apogee_agl_m"] > 100.0

        deleted = _unwrap_data(
            await client.call_tool(
                "delete_entity",
                {"entity_type": "flight", "entity_id": "f-1"},
            )
        )
        assert deleted["deleted"] is True

        kml_res = await client.read_resource("rocketpy://flights/f-1/kml")
        assert "<kml>" in kml_res[0].text

        nb_res = await client.read_resource("rocketpy://flights/f-1/notebook")
        assert json.loads(nb_res[0].text)["nbformat"] == 4


@pytest.mark.asyncio
async def test_combined_app_serves_rest_and_stateless_streamable_http_mcp():
    init_payload = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": "2025-03-26",
            "capabilities": {},
            "clientInfo": {"name": "pytest", "version": "1.0"},
        },
    }
    headers = {
        "Accept": "application/json, text/event-stream",
        "Content-Type": "application/json",
    }

    async with app.router.lifespan_context(app):
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            assert (await client.get("/health")).status_code == 200
            assert (await client.get("/docs")).status_code == 200

            for mcp_path in ("/mcp", "/mcp/"):
                resp = await client.post(
                    mcp_path, json=init_payload, headers=headers
                )
                assert resp.status_code == 200
                assert "Infinity API" in resp.text


@pytest.mark.asyncio
async def test_mcp_handles_motorless_rockets_gracefully(monkeypatch):
    hobby_no_motor = get_preset_payload("hobby_solid")
    hobby_no_motor["rocket"]["motor"] = None

    mock_flight_ctrl = MagicMock()
    mock_flight_ctrl.post_flight = AsyncMock()
    monkeypatch.setattr(
        dependencies, "get_flight_controller", lambda: mock_flight_ctrl
    )

    mcp_server = build_mcp()
    async with Client(mcp_server) as client:
        validation = _unwrap_data(
            await client.call_tool(
                "validate_flight_design", {"flight": hobby_no_motor}
            )
        )
        assert validation["valid"] is False
        codes = [finding["code"] for finding in validation["findings"]]
        assert "MOTOR_MISSING" in codes
        assert "TWR_TOO_LOW" not in codes
        assert validation["static_summary"] is not None

        geom = _unwrap_data(
            await client.call_tool(
                "get_rocket_geometry_summary",
                {"rocket": hobby_no_motor["rocket"]},
            )
        )
        assert geom["total_length_m"] > 0.5
        assert geom["bounds_x_m"][1] > geom["bounds_x_m"][0]

        with pytest.raises(ToolError) as exc_info:
            await client.call_tool(
                "simulate_flight_inline",
                {"flight": hobby_no_motor, "persist": True},
            )
        assert "motor" in str(exc_info.value).lower()
        mock_flight_ctrl.post_flight.assert_not_awaited()
