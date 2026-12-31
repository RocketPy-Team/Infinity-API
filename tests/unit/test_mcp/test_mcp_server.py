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
        assert "(cg - cp) / diameter" in guide[0].text
        assert "(cp - cg) / diameter" in guide[0].text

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
        assert "<kml" in kml_res[0].text

        rpy_res = await client.read_resource("rocketpy://flights/f-1/rpy")
        assert "simulation" in json.loads(rpy_res[0].text)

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


@pytest.mark.asyncio
async def test_mcp_validation_edge_cases_and_impact_nullability(monkeypatch):
    from src.mcp import validation as mcp_validation
    from src.services.rocket import RocketService

    hobby = get_preset_payload("hobby_solid")
    mcp_server = build_mcp()

    async with Client(mcp_server) as client:
        for bad_rail in (0.0, -1.5):
            bad_flight = deepcopy(hobby)
            bad_flight["rail_length"] = bad_rail
            report = _unwrap_data(
                await client.call_tool(
                    "validate_flight_design", {"flight": bad_flight}
                )
            )
            assert report["valid"] is False
            assert any(
                f["code"] == "RAIL_LENGTH_INVALID" and f["severity"] == "error"
                for f in report["findings"]
            )

        short_rail = deepcopy(hobby)
        short_rail["rail_length"] = 0.5
        short_report = _unwrap_data(
            await client.call_tool(
                "validate_flight_design", {"flight": short_rail}
            )
        )
        assert short_report["valid"] is True
        assert any(
            f["code"] == "RAIL_LENGTH_SHORT" and f["severity"] == "warning"
            for f in short_report["findings"]
        )

        # Raw static margin below threshold (0.4999 rounds to 0.500) must error.
        orig_from_rocket = RocketService.from_rocket_model

        def _borderline_rocket_service(rocket_model):
            svc = orig_from_rocket(rocket_model)
            svc.rocket.static_margin = lambda _t=0: 0.4999
            return svc

        with monkeypatch.context() as mp:
            mp.setattr(
                mcp_validation.RocketService,
                "from_rocket_model",
                _borderline_rocket_service,
            )
            borderline = _unwrap_data(
                await client.call_tool(
                    "validate_flight_design", {"flight": hobby}
                )
            )
        assert borderline["valid"] is False
        assert borderline["static_summary"]["initial_static_margin_cal"] == 0.5
        assert any(
            f["code"] == "STABILITY_MARGIN_LOW" and f["severity"] == "error"
            for f in borderline["findings"]
        )

        # Time bounds must stay clamped within [0, t_final].
        apogee_flight = deepcopy(hobby)
        apogee_flight["terminate_on_apogee"] = True
        apogee_sim = _unwrap_data(
            await client.call_tool(
                "simulate_flight_inline", {"flight": apogee_flight}
            )
        )
        t_final = apogee_sim["t_final_s"]
        assert apogee_sim["impact_velocity_ms"] is None
        assert apogee_sim["impact_x_m"] is None
        assert apogee_sim["impact_y_m"] is None
        assert apogee_sim["drift_distance_m"] is None

        clamped_hi = _unwrap_data(
            await client.call_tool(
                "get_flight_timeseries",
                {
                    "flight": apogee_flight,
                    "metrics": ["altitude"],
                    "t_start": 999.0,
                },
            )
        )
        hi_pts = clamped_hi["altitude"]["points"]
        assert len(hi_pts) == 1
        assert hi_pts[0][0] == pytest.approx(t_final, abs=1e-3)

        clamped_lo = _unwrap_data(
            await client.call_tool(
                "get_flight_timeseries",
                {
                    "flight": apogee_flight,
                    "metrics": ["altitude"],
                    "t_end": -5.0,
                },
            )
        )
        lo_pts = clamped_lo["altitude"]["points"]
        assert len(lo_pts) == 1
        assert lo_pts[0][0] == pytest.approx(0.0, abs=1e-4)

        # Comparison propagates missing drift when a simulation terminates early.
        comp = _unwrap_data(
            await client.call_tool(
                "compare_flight_variants",
                {
                    "base_flight": hobby,
                    "variants": [
                        {
                            "name": "apogee_stop",
                            "overrides": {"terminate_on_apogee": True},
                        }
                    ],
                },
            )
        )
        assert comp["baseline"]["drift_distance_m"] is not None
        assert comp["variants"][0]["summary"]["drift_distance_m"] is None
        assert comp["variants"][0]["delta_drift_distance_m"] is None

        # initial_solution skips short-rail and rail-exit velocity warnings,
        # while still enforcing RocketPy's rail_length > 0 requirement.
        air_start = deepcopy(hobby)
        air_start["rail_length"] = 0.5
        air_start["terminate_on_apogee"] = True
        air_start["environment"]["elevation"] = 100.0
        air_start["initial_solution"] = [
            0.0,
            0.0,
            0.0,
            500.0,
            0.0,
            0.0,
            5.0,
            1.0,
            0.0,
            0.0,
            0.0,
            0.0,
            0.0,
            0.0,
        ]
        air_report = _unwrap_data(
            await client.call_tool(
                "validate_flight_design", {"flight": air_start}
            )
        )
        assert air_report["valid"] is True
        assert not any(
            f["code"] == "RAIL_LENGTH_SHORT" for f in air_report["findings"]
        )

        air_sim = _unwrap_data(
            await client.call_tool(
                "simulate_flight_inline", {"flight": air_start}
            )
        )
        assert not any(
            "Low rail-exit velocity" in w for w in air_sim["warnings"]
        )

        air_start_zero_rail = deepcopy(air_start)
        air_start_zero_rail["rail_length"] = 0.0
        zr_report = _unwrap_data(
            await client.call_tool(
                "validate_flight_design", {"flight": air_start_zero_rail}
            )
        )
        assert zr_report["valid"] is False
        assert any(
            f["code"] == "RAIL_LENGTH_INVALID" and f["severity"] == "error"
            for f in zr_report["findings"]
        )

        below_ground = deepcopy(air_start)
        below_ground["initial_solution"][3] = 50.0
        bg_report = _unwrap_data(
            await client.call_tool(
                "validate_flight_design", {"flight": below_ground}
            )
        )
        assert bg_report["valid"] is False
        assert any(
            f["code"] == "INITIAL_ALTITUDE_BELOW_GROUND"
            and f["severity"] == "error"
            for f in bg_report["findings"]
        )


@pytest.mark.asyncio
async def test_mcp_initial_solution_elevation_and_timeseries_bounds(
    monkeypatch,
):
    from types import SimpleNamespace

    import numpy as np

    from src.mcp import summaries as mcp_summaries
    from src.mcp import validation as mcp_validation
    from src.services.environment import EnvironmentService

    hobby = get_preset_payload("hobby_solid")
    base_init = [
        0.0,
        0.0,
        0.0,
        500.0,
        0.0,
        0.0,
        100.0,
        1.0,
        0.0,
        0.0,
        0.0,
        0.0,
        0.0,
        0.0,
    ]
    mcp_server = build_mcp()

    orig_from_env = EnvironmentService.from_env_model

    def _resolved_elev_service(env_model):
        svc = orig_from_env(env_model)
        svc.environment.elevation = 600.0
        return svc

    async with Client(mcp_server) as client:
        # Compare against the constructed environment's resolved elevation.
        resolved_flight = deepcopy(hobby)
        resolved_flight["environment"]["elevation"] = 0.0
        resolved_flight["initial_solution"] = list(base_init)
        with monkeypatch.context() as mp:
            mp.setattr(
                mcp_validation.EnvironmentService,
                "from_env_model",
                _resolved_elev_service,
            )
            report = _unwrap_data(
                await client.call_tool(
                    "validate_flight_design", {"flight": resolved_flight}
                )
            )
        assert report["valid"] is False
        below_findings = [
            f
            for f in report["findings"]
            if f["code"] == "INITIAL_ALTITUDE_BELOW_GROUND"
        ]
        assert len(below_findings) == 1
        assert below_findings[0]["threshold"] == pytest.approx(600.0)

        # numpy.float32 forecast elevation is accepted as a finite real number.
        def _float32_elev_service(env_model):
            svc = orig_from_env(env_model)
            svc.environment.elevation = np.float32(600.0)
            return svc

        with monkeypatch.context() as mp:
            mp.setattr(
                mcp_validation.EnvironmentService,
                "from_env_model",
                _float32_elev_service,
            )
            f32_below = _unwrap_data(
                await client.call_tool(
                    "validate_flight_design", {"flight": resolved_flight}
                )
            )
            f32_above_flight = deepcopy(resolved_flight)
            f32_above_flight["initial_solution"][3] = 700.0
            f32_above = _unwrap_data(
                await client.call_tool(
                    "validate_flight_design", {"flight": f32_above_flight}
                )
            )
        assert f32_below["valid"] is False
        f32_below_codes = {f["code"] for f in f32_below["findings"]}
        assert "ENVIRONMENT_INVALID" not in f32_below_codes
        f32_bg = [
            f
            for f in f32_below["findings"]
            if f["code"] == "INITIAL_ALTITUDE_BELOW_GROUND"
        ]
        assert len(f32_bg) == 1
        assert f32_bg[0]["threshold"] == pytest.approx(600.0)
        assert f32_above["valid"] is True
        assert "ENVIRONMENT_INVALID" not in {
            f["code"] for f in f32_above["findings"]
        }

        # Airborne initial_solution skips liftoff TWR checks, keeps MOTOR_MISSING.
        low_twr_air = deepcopy(hobby)
        low_twr_air["rocket"]["mass"] = 120.0
        low_twr_air["environment"]["elevation"] = 100.0
        low_twr_air["initial_solution"] = list(base_init)
        low_twr_report = _unwrap_data(
            await client.call_tool(
                "validate_flight_design", {"flight": low_twr_air}
            )
        )
        assert "TWR_TOO_LOW" not in {
            f["code"] for f in low_twr_report["findings"]
        }

        no_motor_air = deepcopy(low_twr_air)
        no_motor_air["rocket"]["motor"] = None
        no_motor_report = _unwrap_data(
            await client.call_tool(
                "validate_flight_design", {"flight": no_motor_air}
            )
        )
        assert no_motor_report["valid"] is False
        assert "MOTOR_MISSING" in {
            f["code"] for f in no_motor_report["findings"]
        }

        # Stability margin and CoM use initial_solution[0] when provided.
        from src.services.rocket import RocketService

        orig_from_rocket = RocketService.from_rocket_model

        def _time_varying_rocket_service(rocket_model):
            svc = orig_from_rocket(rocket_model)
            svc.rocket.static_margin = lambda t=0.0: 0.2 if t < 1.0 else 2.0
            svc.rocket.center_of_mass = lambda t=0.0: -0.5 if t < 1.0 else -0.3
            return svc

        delayed_stab = deepcopy(hobby)
        delayed_stab["environment"]["elevation"] = 100.0
        delayed_stab["initial_solution"] = [5.0, *base_init[1:]]
        with monkeypatch.context() as mp:
            mp.setattr(
                mcp_validation.RocketService,
                "from_rocket_model",
                _time_varying_rocket_service,
            )
            air_stab_report = _unwrap_data(
                await client.call_tool(
                    "validate_flight_design", {"flight": delayed_stab}
                )
            )
            rail_stab_report = _unwrap_data(
                await client.call_tool(
                    "validate_flight_design", {"flight": hobby}
                )
            )
        assert air_stab_report["valid"] is True
        assert (
            air_stab_report["static_summary"]["initial_static_margin_cal"]
            == 2.0
        )
        assert air_stab_report["static_summary"]["center_of_mass_m"] == -0.3
        assert "STABILITY_MARGIN_LOW" not in {
            f["code"] for f in air_stab_report["findings"]
        }
        assert rail_stab_report["valid"] is False
        assert (
            rail_stab_report["static_summary"]["initial_static_margin_cal"]
            == 0.2
        )
        assert "STABILITY_MARGIN_LOW" in {
            f["code"] for f in rail_stab_report["findings"]
        }

        # Unset elevation records ENVIRONMENT_INVALID without TypeError.
        null_elev_flight = deepcopy(hobby)
        null_elev_flight["environment"]["elevation"] = None
        null_elev_flight["initial_solution"] = list(base_init)
        null_report = _unwrap_data(
            await client.call_tool(
                "validate_flight_design", {"flight": null_elev_flight}
            )
        )
        assert null_report["valid"] is False
        null_codes = {f["code"] for f in null_report["findings"]}
        assert "ENVIRONMENT_INVALID" in null_codes
        assert "INITIAL_ALTITUDE_BELOW_GROUND" not in null_codes

        # Positive non-zero t_initial starts and clamps timeseries at t_initial.
        delayed_start = deepcopy(hobby)
        delayed_start["terminate_on_apogee"] = True
        delayed_start["environment"]["elevation"] = 100.0
        delayed_start["initial_solution"] = [10.0, *base_init[1:]]
        delayed_sim = _unwrap_data(
            await client.call_tool(
                "simulate_flight_inline",
                {
                    "flight": delayed_start,
                    "include_timeseries": ["altitude"],
                    "max_points": 8,
                },
            )
        )
        pts = delayed_sim["timeseries"]["altitude"]["points"]
        assert pts[0][0] == pytest.approx(10.0, abs=1e-3)
        assert all(t >= 10.0 - 1e-4 for t, _ in pts)

        clamped_delayed = _unwrap_data(
            await client.call_tool(
                "get_flight_timeseries",
                {
                    "flight": delayed_start,
                    "metrics": ["altitude"],
                    "t_start": 0.0,
                    "t_end": 15.0,
                },
            )
        )
        clamped_pts = clamped_delayed["altitude"]["points"]
        assert clamped_pts[0][0] == pytest.approx(10.0, abs=1e-3)

    # Negative t_initial preserves the solved interval before zero.
    stub_flight = SimpleNamespace(
        t_initial=-2.0,
        t_final=4.0,
        altitude=lambda t: 100.0 + t,
        rocket=SimpleNamespace(motor=None),
    )
    neg_curves = mcp_summaries.extract_flight_timeseries(
        stub_flight, ["altitude"], max_points=7
    )
    neg_pts = neg_curves["altitude"].points
    assert neg_pts[0][0] == pytest.approx(-2.0)
    assert any(t < 0.0 for t, _ in neg_pts)

    neg_clamped = mcp_summaries.extract_flight_timeseries(
        stub_flight, ["altitude"], max_points=7, t_start=-5.0, t_end=1.0
    )
    assert neg_clamped["altitude"].points[0][0] == pytest.approx(-2.0)
    assert neg_clamped["altitude"].points[-1][0] == pytest.approx(1.0)
