"""Worker-process simulation job service.

Framework-agnostic: the :class:`JobManager` uses only the stdlib + engine
models, so it is importable without FastAPI/Mongo (the WebSocket + REST surface
that drives it lives server-side in ``src.routes``).
"""

from engine.jobs.manager import JobManager, spec_hash
from engine.jobs.models import (
    JobProgress,
    JobStatus,
    JobSubmitted,
    JobView,
)

__all__ = [
    "JobManager",
    "spec_hash",
    "JobProgress",
    "JobStatus",
    "JobSubmitted",
    "JobView",
]
