"""The shared, schema-visible /health probe on both app assemblies."""

import os

from fastapi.testclient import TestClient

from src import app
from src.routes.health import (
    API_VERSION,
    ROCKETPY_COMMIT,
    ROCKETPY_VERSION,
)

client = TestClient(app)

EXPECTED = {
    "status": "ok",
    "version": API_VERSION,
    "rocketpy": ROCKETPY_VERSION,
    "rocketpy_commit": ROCKETPY_COMMIT,
}


def test_health_on_hosted_app():
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == EXPECTED


def test_health_is_schema_visible():
    from src.api import rest_app

    schema = rest_app.openapi()
    assert "/health" in schema["paths"]


def test_health_on_sidecar_app():
    os.environ.setdefault("SIDECAR_MODE", "1")
    os.environ.setdefault(
        "MONGODB_CONNECTION_STRING", "mongodb://localhost:27017/unused"
    )
    from sidecar.run_sidecar import build_sidecar_app

    resp = TestClient(build_sidecar_app()).get("/health")
    assert resp.status_code == 200
    assert resp.json() == EXPECTED


def test_health_names_the_rocketpy_it_runs():
    """A real version, not the placeholder for a missing install."""
    assert ROCKETPY_VERSION != "unknown"
    assert client.get("/health").json()["rocketpy"] == ROCKETPY_VERSION


def test_the_engine_runs_a_rocketpy_with_flight_events():
    """The engine builds on RocketPy's control work, which is not released:
    a plain ``pip install rocketpy`` would not have it (requirements.txt pins
    the commit)."""
    from rocketpy import ContinuousController, Controller, Event

    assert Event and Controller and ContinuousController
