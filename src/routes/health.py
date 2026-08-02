"""Health/liveness route shared by the hosted app and the desktop sidecar.

Schema-visible (unlike the old inline handlers) so the generated TS client
gets a typed probe, and carrying the API version: the packaged sidecar serves
no ``/openapi.json``, so the ``/health`` body is the only channel a desktop
client has to detect contract drift.
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel

API_VERSION = "3.0.0"

router = APIRouter(tags=["HEALTH"])


class HealthCheck(BaseModel):
    """Liveness probe response."""

    status: Literal["ok"] = "ok"
    version: str = API_VERSION


@router.get("/health")
async def health() -> HealthCheck:
    """Liveness probe: the API is up and able to serve requests."""
    return HealthCheck()
