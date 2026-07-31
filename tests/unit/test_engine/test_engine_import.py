"""Guards for the shared engine package (ARCHITECTURE.md sec.5).

The engine (models + services + views + serialization) must be importable and
usable with **no MongoDB, no network, and no FastAPI application**. These tests
lock that contract in so a future import in the engine layer can't silently drag
the server stack back in.
"""

import os
import subprocess
import sys
import pathlib

import pytest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[3]

# Run in a *fresh* interpreter: within the full pytest process the route tests
# already import `from src import app`, so pymongo/fastapi are loaded there. A
# clean subprocess is the only honest way to prove the engine import graph does
# not pull them in.
_ISOLATION_SNIPPET = r"""
import sys
import engine
import engine.models.flight
import engine.services.flight
import engine.views.flight
import engine.serialization
from engine.services.flight import FlightService  # noqa: F401

forbidden = [
    "pymongo", "fastapi", "fastmcp", "starlette",
    "src.api", "src.controllers", "src.repositories",
    "gunicorn", "uvicorn", "opentelemetry",
]
present = [m for m in forbidden if m in sys.modules]
if present:
    print("LEAK:" + ",".join(present))
    sys.exit(1)
print("CLEAN")
"""


def test_engine_imports_without_server_stack():
    env = {**os.environ, "PYTHONPATH": str(REPO_ROOT)}
    result = subprocess.run(
        [sys.executable, "-c", _ISOLATION_SNIPPET],
        capture_output=True,
        text=True,
        cwd=str(REPO_ROOT),
        env=env,
    )
    assert result.returncode == 0, (
        "engine import leaked server modules:\n"
        + result.stdout
        + result.stderr
    )
    assert "CLEAN" in result.stdout


def test_engine_builds_live_rocketpy_environment():
    """A spec -> live RocketPy object round-trip, no server involved."""
    from engine.models.environment import EnvironmentModel
    from engine.services.environment import EnvironmentService
    from rocketpy.environment.environment import Environment

    model = EnvironmentModel(latitude=32.99, longitude=-106.97, elevation=1400)
    service = EnvironmentService.from_env_model(model)
    assert isinstance(service.environment, Environment)
    assert service.environment.latitude == pytest.approx(32.99)


def test_builders_raise_engine_validation_error_not_httpexception():
    """Builders reject bad specs with the framework-agnostic engine error."""
    from engine.exceptions import EngineValidationError
    from engine.models.sub.aerosurfaces import Fins
    from engine.services.rocket import RocketService

    # rocket_radius is required by RocketPy fins; the builder must surface a
    # plain EngineValidationError (mapped to HTTP 422 only at the server edge).
    fins = Fins(
        fins_kind="trapezoidal",
        name="fins",
        n=4,
        root_chord=0.1,
        span=0.05,
        position=1.0,
        rocket_radius=None,
    )
    with pytest.raises(EngineValidationError):
        RocketService.get_rocketpy_finset(fins, "trapezoidal")
