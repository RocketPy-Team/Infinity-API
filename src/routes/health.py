"""Health/liveness route shared by the hosted app and the desktop sidecar.

Schema-visible (unlike the old inline handlers) so the generated TS client
gets a typed probe, and carrying the API version: the packaged sidecar serves
no ``/openapi.json``, so the ``/health`` body is the only channel a desktop
client has to detect contract drift.

It also says which RocketPy the engine runs. The engine is pinned to a commit
of a branch that is not released (see ``requirements.txt``), so the version
number alone does not identify it: the commit does.
"""

from __future__ import annotations

from typing import Literal, Optional

from fastapi import APIRouter
from pydantic import BaseModel

# Re-exported: the health tests and the app read them from here.
from engine.rocketpy_info import (  # noqa: F401
    ROCKETPY_COMMIT,
    ROCKETPY_VERSION,
)

API_VERSION = "3.2.0"

router = APIRouter(tags=["HEALTH"])


class HealthCheck(BaseModel):
    """Liveness probe response."""

    status: Literal["ok"] = "ok"
    version: str = API_VERSION
    # No defaults: what is installed is a fact of the running engine, not of
    # the contract, so it must not be written into the OpenAPI schema.
    rocketpy: str
    rocketpy_commit: Optional[str]


@router.get("/health")
async def health() -> HealthCheck:
    """Liveness probe: the API is up and able to serve requests."""
    return HealthCheck(
        rocketpy=ROCKETPY_VERSION, rocketpy_commit=ROCKETPY_COMMIT
    )
