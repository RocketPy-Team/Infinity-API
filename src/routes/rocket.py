"""
Rocket routes
"""

from fastapi import APIRouter, Response
from opentelemetry import trace

from engine.views.rocket import (
    RocketSimulation,
    RocketCreated,
    RocketRetrieved,
    RocketDrawingGeometry,
)
from engine.views.summary import Curve, CurveList
from engine.models.rocket import (
    RocketModel,
    RocketWithMotorReferenceRequest,
)
from engine.exceptions import EngineValidationError
from engine.services.rocket import RocketService
from src import logger
from src.dependencies import RocketControllerDep

router = APIRouter(
    prefix="/rockets",
    tags=["ROCKET"],
    responses={
        404: {"description": "Not found"},
        422: {"description": "Unprocessable Entity"},
        500: {"description": "Internal Server Error"},
    },
)

tracer = trace.get_tracer(__name__)


@router.post("/", status_code=201)
async def create_rocket(
    rocket: RocketModel,
    controller: RocketControllerDep,
) -> RocketCreated:
    """
    Creates a new rocket

    ## Args
    ``` models.Rocket JSON ```
    """
    with tracer.start_as_current_span("create_rocket"):
        return await controller.post_rocket(rocket)


@router.post("/from-motor-reference", status_code=201)
async def create_rocket_from_motor_reference(
    payload: RocketWithMotorReferenceRequest,
    controller: RocketControllerDep,
) -> RocketCreated:
    """
    Creates a rocket using an existing motor reference.

    ## Args
    ```
        motor_id: str
        rocket: Rocket-only fields JSON
    ```
    """
    with tracer.start_as_current_span("create_rocket_from_motor_reference"):
        return await controller.create_rocket_from_motor_reference(payload)


@router.get("/{rocket_id}")
async def read_rocket(
    rocket_id: str,
    controller: RocketControllerDep,
) -> RocketRetrieved:
    """
    Reads an existing rocket

    ## Args
    ``` rocket_id: str ```
    """
    with tracer.start_as_current_span("read_rocket"):
        return await controller.get_rocket_by_id(rocket_id)


@router.put("/{rocket_id}", status_code=204)
async def update_rocket(
    rocket_id: str,
    rocket: RocketModel,
    controller: RocketControllerDep,
) -> None:
    """
    Updates an existing rocket

    ## Args
    ```
        rocket_id: str
        rocket: models.rocket JSON
    ```
    """
    with tracer.start_as_current_span("update_rocket"):
        return await controller.put_rocket_by_id(rocket_id, rocket)


@router.put("/{rocket_id}/from-motor-reference", status_code=204)
async def update_rocket_from_motor_reference(
    rocket_id: str,
    payload: RocketWithMotorReferenceRequest,
    controller: RocketControllerDep,
) -> None:
    """
    Updates a rocket using an existing motor reference.

    ## Args
    ```
        rocket_id: str
        motor_id: str
        rocket: Rocket-only fields JSON
    ```
    """
    with tracer.start_as_current_span("update_rocket_from_motor_reference"):
        return await controller.update_rocket_from_motor_reference(
            rocket_id, payload
        )


@router.delete("/{rocket_id}", status_code=204)
async def delete_rocket(
    rocket_id: str,
    controller: RocketControllerDep,
) -> None:
    """
    Deletes an existing rocket

    ## Args
    ``` rocket_id: str ```
    """
    with tracer.start_as_current_span("delete_rocket"):
        return await controller.delete_rocket_by_id(rocket_id)


@router.get(
    "/{rocket_id}/rocketpy",
    responses={
        200: {
            "description": "Binary file download",
            "content": {"application/octet-stream": {}},
        }
    },
    status_code=200,
    response_class=Response,
)
async def get_rocketpy_rocket_binary(
    rocket_id: str,
    controller: RocketControllerDep,
):
    """
    Loads rocketpy.rocket as a dill binary.
    Currently only amd64 architecture is supported.

    ## Args
    ``` rocket_id: str ```
    """
    with tracer.start_as_current_span("get_rocketpy_rocket_binary"):
        headers = {
            'Content-Disposition': f'attachment; filename="rocketpy_rocket_{rocket_id}.dill"'
        }
        binary = await controller.get_rocketpy_rocket_binary(rocket_id)
        return Response(
            content=binary,
            headers=headers,
            media_type="application/octet-stream",
            status_code=200,
        )


@router.get("/{rocket_id}/simulate")
async def simulate_rocket(
    rocket_id: str,
    controller: RocketControllerDep,
) -> RocketSimulation:
    """
    Simulates a rocket

    ## Args
    ``` rocket_id: Rocket ID ```
    """
    with tracer.start_as_current_span("get_rocket_simulation"):
        return await controller.get_rocket_simulation(rocket_id)


@router.post("/drawing-geometry")
async def post_rocket_drawing_geometry(
    rocket: RocketModel,
) -> RocketDrawingGeometry:
    """
    Build drawing geometry from an inline rocket spec — stateless, no database
    (the desktop-sidecar / vertical-slice path). Mirrors the persisted
    ``GET /rockets/{id}/drawing-geometry`` but for an in-memory rocket.

    ## Args
    ``` rocket: models.Rocket JSON ```
    """
    with tracer.start_as_current_span("post_rocket_drawing_geometry"):
        try:
            return RocketService.from_rocket_model(
                rocket
            ).get_drawing_geometry()
        except EngineValidationError:
            raise
        except Exception as exc:  # noqa: BLE001
            # Live-preview endpoint, hit on every editor keystroke: a mid-edit
            # spec RocketPy cannot build yet is EXPECTED — report it as a
            # validation problem (422), never a 500. Log it first so a genuine
            # server-side regression is not silently reclassified.
            logger.info(
                "drawing-geometry preview rejected an unbuildable rocket",
                exc_info=exc,
            )
            raise EngineValidationError(
                f"Rocket cannot be drawn yet: {type(exc).__name__}: {exc}"
            ) from exc


@router.get("/{rocket_id}/drawing-geometry")
async def get_rocket_drawing_geometry(
    rocket_id: str,
    controller: RocketControllerDep,
) -> RocketDrawingGeometry:
    """
    Returns structured drawing geometry for the rocket so that a frontend
    can redraw exactly what rocketpy.Rocket.draw() would render.

    Response contains shape coordinate arrays for each aerodynamic surface,
    tube segments, motor polygons (nozzle, chamber, grains, tanks, outline),
    rail-button positions, CG/CP at t=0, sensors, and overall drawing bounds.

    ## Args
    ``` rocket_id: Rocket ID ```
    """
    with tracer.start_as_current_span("get_rocket_drawing_geometry"):
        return await controller.get_rocket_drawing_geometry(rocket_id)


@router.get("/{rocket_id}/curves")
async def list_rocket_curves(
    rocket_id: str,
    controller: RocketControllerDep,
) -> CurveList:
    """List the plottable curves available for a rocket."""
    with tracer.start_as_current_span("list_rocket_curves"):
        return await controller.list_rocket_curves(rocket_id)


@router.get("/{rocket_id}/curves/{name}")
async def get_rocket_curve(
    rocket_id: str,
    name: str,
    controller: RocketControllerDep,
    max_points: int = 800,
) -> Curve:
    """Return a single decimated rocket curve (LTTB) ready to plot."""
    with tracer.start_as_current_span("get_rocket_curve"):
        return await controller.get_rocket_curve(rocket_id, name, max_points)
