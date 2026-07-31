"""Typed, Any-free result models: FlightSummary, curves, event timeline.

These are the default simulation payloads (ARCHITECTURE.md sec.3 "Results API",
DESIGN.md sec.6.5). The summary is a small typed set of hero scalars plus the
event timeline; heavy discretized `Function` attributes are *not* here — they
are fetched, decimated, from the per-curve endpoints as :class:`Curve`.
"""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from engine.views.interface import ApiBaseView

EventKind = Literal[
    "ignition",
    "out_of_rail",
    "burnout",
    "apogee",
    "parachute_deployment",
    "impact",
]


class FlightEvent(BaseModel):
    """One point on the flight timeline (DESIGN.md sec.1.5, the spine)."""

    model_config = ConfigDict(ser_json_exclude_none=True)

    kind: EventKind
    name: str
    time: float = Field(description="Solver time of the event, seconds.")
    # Optional context, populated when meaningful for the event kind.
    altitude: Optional[float] = None
    velocity: Optional[float] = None


class FlightSummary(ApiBaseView):
    """Hero scalars + event timeline for a simulated flight."""

    model_config = ConfigDict(ser_json_exclude_none=True)

    message: str = "Flight successfully simulated"

    # Apogee
    apogee: Optional[float] = None
    apogee_time: Optional[float] = None
    apogee_x: Optional[float] = None
    apogee_y: Optional[float] = None
    apogee_freestream_speed: Optional[float] = None

    # Speed / Mach / acceleration extremes
    max_speed: Optional[float] = None
    max_speed_time: Optional[float] = None
    max_mach_number: Optional[float] = None
    max_mach_number_time: Optional[float] = None
    max_acceleration: Optional[float] = None
    max_acceleration_time: Optional[float] = None
    max_dynamic_pressure: Optional[float] = None

    # Rail departure
    out_of_rail_time: Optional[float] = None
    out_of_rail_velocity: Optional[float] = None
    out_of_rail_stability_margin: Optional[float] = None

    # Stability margins
    initial_stability_margin: Optional[float] = None
    max_stability_margin: Optional[float] = None
    min_stability_margin: Optional[float] = None

    # Landing / duration
    flight_time: Optional[float] = None
    x_impact: Optional[float] = None
    y_impact: Optional[float] = None
    impact_velocity: Optional[float] = None
    drift: Optional[float] = None

    # Timeline
    events: list[FlightEvent] = Field(default_factory=list)


class CurveInfo(BaseModel):
    """A plottable curve that can be requested for decimated data."""

    name: str
    label: str
    y_unit: Optional[str] = None


class CurveList(ApiBaseView):
    message: str = "Available curves"
    flight_time: Optional[float] = None
    curves: list[CurveInfo] = Field(default_factory=list)


class Curve(ApiBaseView):
    """A single decimated time-series curve, ready to plot."""

    model_config = ConfigDict(ser_json_exclude_none=True)

    message: str = "Curve retrieved"
    name: str
    x: list[float] = Field(default_factory=list)
    y: list[float] = Field(default_factory=list)
    x_label: str = "Time (s)"
    y_label: Optional[str] = None
    n_points: int = 0
    source_points: int = 0
    decimated: bool = False


class TrajectoryCurve(ApiBaseView):
    """Decimated 3-D trajectory for the ground track / playback (DESIGN 6.6)."""

    model_config = ConfigDict(ser_json_exclude_none=True)

    message: str = "Trajectory retrieved"
    t: list[float] = Field(default_factory=list)
    x: list[float] = Field(default_factory=list)
    y: list[float] = Field(default_factory=list)
    z: list[float] = Field(default_factory=list)
    n_points: int = 0
    source_points: int = 0
    decimated: bool = False


class AttitudeCurve(ApiBaseView):
    """Decimated attitude-quaternion solution over time (DESIGN.md sec.6.6).

    The data source for flight playback: the solver's quaternion
    (e0, e1, e2, e3) drives the rocket's orientation each frame. Decimated to a
    display rate in the engine — playback never re-simulates.
    """

    model_config = ConfigDict(ser_json_exclude_none=True)

    message: str = "Attitude retrieved"
    t: list[float] = Field(default_factory=list)
    e0: list[float] = Field(default_factory=list)
    e1: list[float] = Field(default_factory=list)
    e2: list[float] = Field(default_factory=list)
    e3: list[float] = Field(default_factory=list)
    n_points: int = 0
    source_points: int = 0
    decimated: bool = False


class FlightRunResult(ApiBaseView):
    """Everything a client needs from one simulation run.

    The default job result (summary + trajectory + a starter set of decimated
    curves) so the vertical slice can render tiles and a plot from a single
    fetch without re-simulating.
    """

    model_config = ConfigDict(ser_json_exclude_none=True)

    message: str = "Flight simulated"
    summary: FlightSummary = Field(default_factory=FlightSummary)
    trajectory: TrajectoryCurve = Field(default_factory=TrajectoryCurve)
    attitude: AttitudeCurve = Field(default_factory=AttitudeCurve)
    curves: list[Curve] = Field(default_factory=list)
