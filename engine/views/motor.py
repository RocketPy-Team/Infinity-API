from typing import Optional
from pydantic import ConfigDict
from engine.views.interface import ApiBaseView
from engine.views.drawing import DrawingBounds, MotorDrawingGeometry
from engine.models.motor import MotorModel


class MotorSimulation(ApiBaseView):
    """
    Typed scalar summary of a RocketPy Motor.

    Only fully-typed scalars live here (no ``Any``). The discretized
    ``Function`` attributes (thrust, mass, mass-flow, ...) are served,
    decimated, from the motor per-curve endpoints instead.
    """

    model_config = ConfigDict(ser_json_exclude_none=True, extra='ignore')

    message: str = "Motor successfully simulated"

    # Core Motor attributes (always present)
    burn_start_time: Optional[float] = None
    burn_out_time: Optional[float] = None
    dry_mass: Optional[float] = None
    dry_inertia: Optional[tuple[float, float, float]] = None
    center_of_dry_mass_position: Optional[float] = None
    grains_center_of_mass_position: Optional[float] = None
    grain_number: Optional[int] = None
    grain_density: Optional[float] = None
    grain_outer_radius: Optional[float] = None
    grain_initial_inner_radius: Optional[float] = None
    grain_initial_height: Optional[float] = None
    nozzle_radius: Optional[float] = None
    throat_radius: Optional[float] = None
    nozzle_position: Optional[float] = None
    coordinate_system_orientation: Optional[str] = None
    motor_kind: Optional[str] = None
    interpolate: Optional[str] = None


class MotorView(MotorModel):
    motor_id: Optional[str] = None


class MotorCreated(ApiBaseView):
    message: str = "Motor successfully created"
    motor_id: str


class MotorRetrieved(ApiBaseView):
    message: str = "Motor successfully retrieved"
    motor: MotorView


class MotorDrawingGeometryView(ApiBaseView):
    """Motor-only drawing-geometry response.

    Returns exactly the subset of the rocket drawing payload that belongs
    to the motor — the patches rocketpy's ``Rocket.draw()`` would feed to
    matplotlib for this motor, plus a tight bounding box. When the client
    needs the motor embedded in a full rocket render it should call
    ``GET /rockets/{rocket_id}/drawing-geometry`` instead.
    """

    model_config = ConfigDict(ser_json_exclude_none=True)

    message: str = "Motor drawing geometry retrieved"
    motor: MotorDrawingGeometry
    coordinate_system_orientation: str
    bounds: DrawingBounds
