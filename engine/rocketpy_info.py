"""Which RocketPy this engine runs.

The engine is pinned to a commit of a branch that is not released (see
``requirements.txt``), so the version number alone does not identify it: the
commit does. Both ride on ``/health`` and on every solved case.
"""

from __future__ import annotations

import json
from importlib import metadata
from typing import Optional


def rocketpy_installed() -> tuple[str, Optional[str]]:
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


ROCKETPY_VERSION, ROCKETPY_COMMIT = rocketpy_installed()
