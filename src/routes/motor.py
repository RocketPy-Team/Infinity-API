"""
Motor routes
"""

from fastapi import APIRouter, Response
from opentelemetry import trace

from engine.views.motor import (
    MotorSimulation,
    MotorCreated,
    MotorRetrieved,
    MotorDrawingGeometryView,
)
from engine.views.summary import Curve, CurveList
from engine.models.motor import MotorModel
from engine.services.motor import MotorService
from src.dependencies import MotorControllerDep

router = APIRouter(
    prefix="/motors",
    tags=["MOTOR"],
    responses={
        404: {"description": "Not found"},
        422: {"description": "Unprocessable Entity"},
        500: {"description": "Internal Server Error"},
    },
)

tracer = trace.get_tracer(__name__)


@router.post("/", status_code=201)
async def create_motor(
    motor: MotorModel,
    controller: MotorControllerDep,
) -> MotorCreated:
    """
    Creates a new motor

    ## Args
    ``` models.Motor JSON ```
    """
    with tracer.start_as_current_span("create_motor"):
        return await controller.post_motor(motor)


@router.get("/{motor_id}")
async def read_motor(
    motor_id: str,
    controller: MotorControllerDep,
) -> MotorRetrieved:
    """
    Reads an existing motor

    ## Args
    ``` motor_id: str ```
    """
    with tracer.start_as_current_span("read_motor"):
        return await controller.get_motor_by_id(motor_id)


@router.put("/{motor_id}", status_code=204)
async def update_motor(
    motor_id: str,
    motor: MotorModel,
    controller: MotorControllerDep,
) -> None:
    """
    Updates an existing motor

    ## Args
    ```
        motor_id: str
        motor: models.motor JSON
    ```
    """
    with tracer.start_as_current_span("update_motor"):
        return await controller.put_motor_by_id(motor_id, motor)


@router.delete("/{motor_id}", status_code=204)
async def delete_motor(
    motor_id: str,
    controller: MotorControllerDep,
) -> None:
    """
    Deletes an existing motor

    ## Args
    ``` motor_id: str ```
    """
    with tracer.start_as_current_span("delete_motor"):
        return await controller.delete_motor_by_id(motor_id)


@router.get(
    "/{motor_id}/rocketpy",
    responses={
        200: {
            "description": "Binary file download",
            "content": {"application/octet-stream": {}},
        }
    },
    status_code=200,
    response_class=Response,
)
async def get_rocketpy_motor_binary(
    motor_id: str,
    controller: MotorControllerDep,
):
    """
    Loads rocketpy.motor as a dill binary.
    Currently only amd64 architecture is supported.

    ## Args
    ``` motor_id: str ```
    """
    with tracer.start_as_current_span("get_rocketpy_motor_binary"):
        headers = {
            'Content-Disposition': f'attachment; filename="rocketpy_motor_{motor_id}.dill"'
        }
        binary = await controller.get_rocketpy_motor_binary(motor_id)
        return Response(
            content=binary,
            headers=headers,
            media_type="application/octet-stream",
            status_code=200,
        )


@router.get("/{motor_id}/simulate")
async def get_motor_simulation(
    motor_id: str,
    controller: MotorControllerDep,
) -> MotorSimulation:
    """
    Simulates a motor

    ## Args
    ``` motor_id: Motor ID ```
    """
    with tracer.start_as_current_span("get_motor_simulation"):
        return await controller.get_motor_simulation(motor_id)


@router.post("/drawing-geometry")
async def post_motor_drawing_geometry(
    motor: MotorModel,
) -> MotorDrawingGeometryView:
    """
    Build motor drawing geometry from an inline motor spec — stateless, no
    database. Mirrors ``GET /motors/{id}/drawing-geometry`` for an in-memory
    motor.

    ## Args
    ``` motor: models.Motor JSON ```
    """
    with tracer.start_as_current_span("post_motor_drawing_geometry"):
        return MotorService.from_motor_model(motor).get_drawing_geometry()


@router.get("/{motor_id}/drawing-geometry")
async def get_motor_drawing_geometry(
    motor_id: str,
    controller: MotorControllerDep,
) -> MotorDrawingGeometryView:
    """
    Returns motor-only drawing geometry so a frontend can render the
    motor in isolation. The payload mirrors what the motor portion of
    `rocketpy.Rocket.draw()` would produce, but at the motor's own
    coordinate origin rather than embedded inside a rocket.

    Use `GET /rockets/{rocket_id}/drawing-geometry` instead when the
    motor should be shown inside a complete rocket.

    ## Args
    ``` motor_id: Motor ID ```
    """
    with tracer.start_as_current_span("get_motor_drawing_geometry"):
        return await controller.get_motor_drawing_geometry(motor_id)


@router.get("/{motor_id}/curves")
async def list_motor_curves(
    motor_id: str,
    controller: MotorControllerDep,
) -> CurveList:
    """List the plottable curves available for a motor."""
    with tracer.start_as_current_span("list_motor_curves"):
        return await controller.list_motor_curves(motor_id)


@router.get("/{motor_id}/curves/{name}")
async def get_motor_curve(
    motor_id: str,
    name: str,
    controller: MotorControllerDep,
    max_points: int = 800,
) -> Curve:
    """Return a single decimated motor curve (LTTB) ready to plot."""
    with tracer.start_as_current_span("get_motor_curve"):
        return await controller.get_motor_curve(motor_id, name, max_points)
