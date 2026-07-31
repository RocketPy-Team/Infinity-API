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
