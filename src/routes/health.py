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

import json
from importlib import metadata
from typing import Literal, Optional

from fastapi import APIRouter
from pydantic import BaseModel

API_VERSION = "3.1.0"

router = APIRouter(tags=["HEALTH"])


def _rocketpy_installed() -> tuple[str, Optional[str]]:
    """Version and, when installed from a repository, commit of RocketPy.

    pip records where a package came from in ``direct_url.json`` (PEP 610);
    a release from an index has no such record, and then the commit is None.
    """
    try:
        dist = metadata.distribution("rocketpy")
    except metadata.PackageNotFoundError:
        return "unknown", None
    commit = None
    try:
        origin = json.loads(dist.read_text("direct_url.json") or "{}")
        commit = (origin.get("vcs_info") or {}).get("commit_id")
    except (ValueError, TypeError):
        commit = None
    return dist.version, commit


ROCKETPY_VERSION, ROCKETPY_COMMIT = _rocketpy_installed()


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
