"""Typed Monte Carlo dispersion models: request config + result payload.

A dispersion run perturbs a curated set of flight parameters by Gaussian
sigmas, simulates ``iterations`` flights, and returns the sampled inputs, the
resulting outputs, per-quantity statistics, a landing ellipse, and a simple
sensitivity (input↔output correlation). All fields are concretely typed so the
OpenAPI typing gate stays green and the generated TS client is Any-free.

The run is the desktop-sidecar path: stateless, in-memory, JSON-serializable,
and driven over the existing job/WebSocket machinery (no files, no database).
"""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from engine.models.flight import FlightModel
from engine.views.interface import ApiBaseView


class MonteCarloConfig(BaseModel):
    """Dispersion knobs. Sigmas are 1-σ; ``_rel`` ones are fractional."""

    iterations: int = Field(default=30, ge=2, le=2000)
    seed: Optional[int] = Field(
        default=None, description="RNG seed for reproducible dispersion."
    )
    sigma_inclination: float = Field(
        default=1.0, ge=0, description="Rail inclination 1-σ, degrees."
    )
    sigma_heading: float = Field(
        default=2.0, ge=0, description="Rail heading 1-σ, degrees."
    )
    sigma_mass_rel: float = Field(
        default=0.02, ge=0, description="Rocket dry mass 1-σ, fraction."
    )
    sigma_drag_rel: float = Field(
        default=0.05,
        ge=0,
        description="Power on/off drag multiplier 1-σ, fraction.",
    )


class MonteCarloRequest(BaseModel):
    """POST body: the nominal flight plus the dispersion configuration."""

    model_config = ConfigDict(extra="forbid")

    flight: FlightModel
    config: MonteCarloConfig = Field(default_factory=MonteCarloConfig)


class Series(BaseModel):
    """A named per-iteration sample vector (a sampled input or an output)."""

    name: str
    label: str
    unit: Optional[str] = None
    values: list[float] = Field(default_factory=list)


class IterationRecord(BaseModel):
    """One dispersion iteration, row-shaped: realized inputs and its outcome.

    The columnar ``Series`` vectors stay the chart-friendly view (successful
    iterations only, parallel arrays); these records additionally cover the
    failed draws — inputs are always present (the perturbation happens before
    the simulation), ``outputs`` is empty and ``error`` set when it failed.
    """

    index: int
    status: Literal["ok", "failed"]
    inputs: dict[str, float] = Field(default_factory=dict)
    outputs: dict[str, float] = Field(default_factory=dict)
    error: Optional[str] = None


class Stat(BaseModel):
    """Summary statistics for one output quantity."""

    name: str
    label: str
    unit: Optional[str] = None
    mean: float
    std: float
    min: float
    max: float
    p05: float
    p50: float
    p95: float


class EllipseRing(BaseModel):
    """One confidence ring of the landing ellipse (k-σ)."""

    sigma: int
    semi_major: float
    semi_minor: float


class LandingEllipse(BaseModel):
    """Impact-point dispersion ellipse (PCA of the (x, y) landing cloud)."""

    center_x: float
    center_y: float
    angle_deg: float = Field(
        description="CCW rotation of the semi-major axis from +x, degrees."
    )
    rings: list[EllipseRing] = Field(default_factory=list)


class Sensitivity(BaseModel):
    """Pearson correlation of one sampled input against one output target."""

    parameter: str
    target: str
    correlation: float


class MonteCarloResult(ApiBaseView):
    """Everything a client needs to render a dispersion study."""

    message: str = "Monte Carlo dispersion complete"
    iterations: int = 0
    completed: int = 0
    failed: int = 0
    seed: Optional[int] = None
    inputs: list[Series] = Field(default_factory=list)
    outputs: list[Series] = Field(default_factory=list)
    stats: list[Stat] = Field(default_factory=list)
    landing_ellipse: Optional[LandingEllipse] = None
    sensitivity: list[Sensitivity] = Field(default_factory=list)
    # Default-valued so pre-upgrade cached job results still validate.
    samples: list[IterationRecord] = Field(default_factory=list)
