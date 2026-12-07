"""Typed job models for the simulation job service.

These are deliberately small and fully typed (no ``Any``) so they can be used
directly as OpenAPI response models. The job *result* is intentionally NOT part
of :class:`JobView` — results are payload-specific (e.g. a ``FlightSummary``)
and are fetched from a separate, typed result endpoint.
"""

from __future__ import annotations

from enum import Enum
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field


class JobStatus(str, Enum):
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"

    @property
    def is_terminal(self) -> bool:
        return self in (
            JobStatus.COMPLETED,
            JobStatus.FAILED,
            JobStatus.CANCELLED,
        )


class JobProgress(BaseModel):
    """Determinate progress for a running job (see DESIGN.md sec.3.3)."""

    model_config = ConfigDict(ser_json_exclude_none=True)

    fraction: float = Field(
        default=0.0, ge=0.0, le=1.0, description="Completion in [0, 1]."
    )
    stage: str = Field(default="queued", description="Human-readable phase.")
    message: Optional[str] = None
    # Counted progress, for a job made of many items, such as the flights of
    # a Monte Carlo study; absent for other jobs.
    done: Optional[int] = Field(
        default=None, description="Items done so far, such as flights."
    )
    total: Optional[int] = Field(
        default=None, description="Items asked for."
    )
    failed: Optional[int] = Field(
        default=None, description="Items that failed so far."
    )


class JobView(BaseModel):
    """Snapshot of a simulation job's lifecycle state."""

    model_config = ConfigDict(ser_json_exclude_none=True)

    job_id: str
    status: JobStatus
    progress: JobProgress = Field(default_factory=JobProgress)
    spec_hash: Optional[str] = None
    cached: bool = False
    error: Optional[str] = None


class JobSubmitted(BaseModel):
    """Returned when a job is accepted (or served straight from cache)."""

    message: str = "Simulation job submitted"
    job_id: str
    status: JobStatus
    cached: bool = False
