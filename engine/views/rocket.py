from typing import Optional
from pydantic import ConfigDict
from engine.models.rocket import RocketModel
from engine.views.interface import ApiBaseView
from engine.views.motor import MotorView, MotorSimulation

# Re-export drawing types from engine.views.drawing so callers that previously
# imported them from engine.views.rocket (the original home) keep working.
from engine.views.drawing import (
    NoseConeGeometry,
    TailGeometry,
    FinOutline,
    FinsGeometry,
    TubeGeometry,
    MotorPatch,
    MotorDrawingGeometry,
    RailButtonsGeometry,
    SensorGeometry,
    DrawingBounds,
)

__all__ = [
    "RocketSimulation",
    "RocketView",
    "RocketCreated",
    "RocketRetrieved",
    "RocketDrawingGeometry",
    "NoseConeGeometry",
    "TailGeometry",
    "FinOutline",
    "FinsGeometry",
    "TubeGeometry",
    "MotorPatch",
    "MotorDrawingGeometry",
    "RailButtonsGeometry",
    "SensorGeometry",
    "DrawingBounds",
]


class RocketSimulation(MotorSimulation):
    """
    Typed scalar summary of a RocketPy Rocket (inherits the motor scalars).

    Only fully-typed scalars live here (no ``Any``). Discretized ``Function``
    attributes (drag curves, static margin, ...) are served, decimated, from
    the rocket per-curve endpoints instead.
    """

    model_config = ConfigDict(ser_json_exclude_none=True, extra='ignore')

    message: str = "Rocket successfully simulated"

    # Core Rocket attributes (always present)
    radius: Optional[float] = None
    mass: Optional[float] = None
    inertia: Optional[
        tuple[float, float, float]
        | tuple[float, float, float, float, float, float]
    ] = None
    center_of_mass_without_motor: Optional[float] = None
    coordinate_system_orientation: Optional[str] = None
    motor: Optional[MotorSimulation] = None


class RocketView(RocketModel):
    rocket_id: Optional[str] = None
    motor: MotorView


class RocketDrawingGeometry(ApiBaseView):
    """
    Geometry payload that mirrors what ``rocketpy.Rocket.draw()`` feeds to
    matplotlib, but as raw coordinate arrays instead of a rendered figure.
    All x/y values are already in the rocket drawing frame (the csys-applied
    axial direction matches what ``_RocketPlots`` would plot).
    """

    model_config = ConfigDict(ser_json_exclude_none=True)

    message: str = "Rocket drawing geometry retrieved"
    radius: float
    csys: int
    coordinate_system_orientation: str
    nose_cones: list[NoseConeGeometry] = []
    tails: list[TailGeometry] = []
    fins: list[FinsGeometry] = []
    tubes: list[TubeGeometry] = []
    motor: Optional[MotorDrawingGeometry] = None
    rail_buttons: Optional[RailButtonsGeometry] = None
    center_of_mass: Optional[float] = None
    cp_position: Optional[float] = None
    sensors: list[SensorGeometry] = []
    bounds: DrawingBounds


class RocketCreated(ApiBaseView):
    message: str = "Rocket successfully created"
    rocket_id: str


class RocketRetrieved(ApiBaseView):
    message: str = "Rocket successfully retrieved"
    rocket: RocketView
