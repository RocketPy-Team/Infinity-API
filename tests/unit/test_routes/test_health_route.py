"""The shared, schema-visible /health probe on both app assemblies."""

import os

from fastapi.testclient import TestClient

from src import app
from src.routes.health import API_VERSION

client = TestClient(app)


def test_health_on_hosted_app():
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok", "version": API_VERSION}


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
    assert resp.json() == {"status": "ok", "version": API_VERSION}
