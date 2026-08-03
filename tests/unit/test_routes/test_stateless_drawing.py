"""Stateless drawing-geometry endpoints (no DB) — rocket + motor."""

from fastapi.testclient import TestClient

from src import app
from tests.unit.flight_spec import MINIMAL_FLIGHT_SPEC

client = TestClient(app)


def test_stateless_rocket_drawing_geometry():
    resp = client.post(
        "/rockets/drawing-geometry", json=MINIMAL_FLIGHT_SPEC["rocket"]
    )
    assert resp.status_code == 200
    body = resp.json()
    assert len(body["nose_cones"]) == 1
    assert len(body["fins"]) == 1
    assert body["fins"][0]["n"] == 4
    assert body["motor"] is not None
    assert body["center_of_mass"] is not None
    assert body["cp_position"] is not None
    assert body["bounds"]["x_max"] > body["bounds"]["x_min"]


def test_stateless_motor_drawing_geometry():
    resp = client.post(
        "/motors/drawing-geometry",
        json=MINIMAL_FLIGHT_SPEC["rocket"]["motor"],
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["motor"]["type"] == "solid"
    assert body["motor"]["patches"]
    assert body["bounds"]["x_max"] >= body["bounds"]["x_min"]


def test_stateless_rocket_drawing_rejects_malformed_spec():
    resp = client.post("/rockets/drawing-geometry", json={"radius": 0.05})
    assert resp.status_code == 422


def _unbuildable_rocket_spec() -> dict:
    """Structurally valid, but RocketPy cannot build it (half-configured
    liquid motor with a degenerate tank) — the mid-edit live-preview case."""
    import copy

    spec = copy.deepcopy(MINIMAL_FLIGHT_SPEC["rocket"])
    spec["motor"] = {
        **spec["motor"],
        "motor_kind": "LIQUID",
        "dry_inertia": [0.1, 0.1, 0.1],
        "tanks": [
            {
                "name": "Tank 1",
                "tank_kind": "LEVEL",
                "geometry": [[[0.0, 0.0], 0.0]],  # degenerate — unbuildable
                "flux_time": [0.0, 3.9],
                "position": 0.0,
                "discretize": 100,
                "gas": {"name": "gas", "density": 1.2},
                "liquid": {"name": "liquid", "density": 1000.0},
                "liquid_height": 0.0,
            }
        ],
    }
    return spec


def test_stateless_rocket_drawing_unbuildable_spec_is_422_not_500():
    resp = client.post(
        "/rockets/drawing-geometry", json=_unbuildable_rocket_spec()
    )
    assert resp.status_code == 422
    assert "detail" in resp.json()


def test_sidecar_app_maps_engine_validation_to_422():
    """The sidecar assembly needs the same EngineValidationError -> 422
    mapping as rest_app — a bare FastAPI turns it into a 500."""
    import os

    os.environ.setdefault("SIDECAR_MODE", "1")
    os.environ.setdefault(
        "MONGODB_CONNECTION_STRING", "mongodb://localhost:27017/unused"
    )
    from sidecar.run_sidecar import build_sidecar_app

    sc = TestClient(build_sidecar_app())
    resp = sc.post(
        "/rockets/drawing-geometry", json=_unbuildable_rocket_spec()
    )
    assert resp.status_code == 422
    assert "detail" in resp.json()


def test_stateless_rocket_drawing_duplicate_tank_segments_rejected():
    """dict() would silently collapse duplicate geometry ranges — the builder
    must reject them instead of dropping user geometry."""
    spec = _unbuildable_rocket_spec()
    spec["motor"]["tanks"][0]["geometry"] = [
        [[0.0, 0.3], 0.05],
        [[0.0, 0.3], 0.04],  # duplicate range
    ]
    resp = client.post("/rockets/drawing-geometry", json=spec)
    assert resp.status_code == 422
    assert "duplicate geometry" in str(resp.json().get("detail", "")).lower()
