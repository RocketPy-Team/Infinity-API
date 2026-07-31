"""Asynchronous simulation-job routes.

The legacy ``GET /flights/{id}/simulate`` runs the ODE solve synchronously in
the request handler (it blocks the event loop, offers no progress, no cancel,
no cache). These routes add the job-based flow from ARCHITECTURE.md sec.3:

    POST   /flights/{flight_id}/simulations   submit -> job id
    GET    /simulations/{job_id}              poll status + progress
    POST   /simulations/{job_id}/cancel       cancel a running job
    GET    /simulations/{job_id}/result       fetch the completed result
    WS     /simulations/{job_id}/ws           stream progress in real time
"""

from fastapi import (
    APIRouter,
    HTTPException,
    WebSocket,
    WebSocketDisconnect,
    status,
)
from opentelemetry import trace

from engine.jobs import JobStatus, JobSubmitted, JobView, spec_hash
from engine.jobs.runner import (
    run_flight_simulation,
    run_monte_carlo_dispersion,
)
from engine.models.flight import FlightModel
from engine.views.montecarlo import MonteCarloRequest, MonteCarloResult
from engine.views.summary import FlightRunResult
from src.dependencies import (
    FlightControllerDep,
    JobManagerDep,
    get_job_manager,
)

router = APIRouter(
    tags=["SIMULATION"],
    responses={
        404: {"description": "Not found"},
        409: {"description": "Result not ready"},
        500: {"description": "Internal Server Error"},
    },
)

tracer = trace.get_tracer(__name__)


@router.post("/simulations", status_code=202)
async def submit_simulation(
    flight: FlightModel,
    jobs: JobManagerDep,
) -> JobSubmitted:
    """
    Submit a full flight spec for stateless simulation in a worker process.

    No persistence / database required (the desktop-sidecar path): the posted
    spec is hashed and either served from cache or queued as a new
    worker-process job. Poll ``GET /simulations/{job_id}`` or stream
    ``WS /simulations/{job_id}/ws``; fetch ``GET /simulations/{job_id}/result``.

    ## Args
    ``` flight: models.Flight JSON ```
    """
    with tracer.start_as_current_span("submit_simulation"):
        spec = flight.model_dump(mode="json")
        view = jobs.submit(
            run_flight_simulation,
            args=(spec,),
            hash_key=spec_hash(spec),
        )
        return JobSubmitted(
            job_id=view.job_id, status=view.status, cached=view.cached
        )


@router.post("/flights/{flight_id}/simulations", status_code=202)
async def submit_flight_simulation(
    flight_id: str,
    controller: FlightControllerDep,
    jobs: JobManagerDep,
) -> JobSubmitted:
    """
    Submit a *persisted* flight for asynchronous simulation in a worker process.

    Loads the persisted flight, hashes its resolved spec, and either returns a
    cached result immediately or queues a new worker-process job. Poll
    ``GET /simulations/{job_id}`` or stream ``WS /simulations/{job_id}/ws``.

    ## Args
    ``` flight_id: Flight ID ```
    """
    with tracer.start_as_current_span("submit_flight_simulation"):
        retrieved = await controller.get_flight_by_id(flight_id)
        spec = retrieved.flight.model_dump(mode="json")
        view = jobs.submit(
            run_flight_simulation,
            args=(spec,),
            hash_key=spec_hash(spec),
        )
        return JobSubmitted(
            job_id=view.job_id, status=view.status, cached=view.cached
        )


@router.post("/monte-carlo", status_code=202)
async def submit_monte_carlo(
    request: MonteCarloRequest,
    jobs: JobManagerDep,
) -> JobSubmitted:
    """
    Submit a stateless Monte Carlo dispersion study in a worker process.

    Perturbs a curated set of parameters (rail inclination/heading, dry mass,
    drag) by the requested sigmas and runs ``config.iterations`` flights. Reuse
    the shared job surface to observe it: poll ``GET /simulations/{job_id}`` or
    stream ``WS /simulations/{job_id}/ws``; fetch the dispersion payload from
    ``GET /monte-carlo/{job_id}/result``.

    ## Args
    ``` request: { flight: models.Flight, config: MonteCarloConfig } ```
    """
    with tracer.start_as_current_span("submit_monte_carlo"):
        spec = request.flight.model_dump(mode="json")
        config = request.config.model_dump(mode="json")
        view = jobs.submit(
            run_monte_carlo_dispersion,
            args=(spec, config),
            hash_key=spec_hash({"mc": spec, "cfg": config}),
        )
        return JobSubmitted(
            job_id=view.job_id, status=view.status, cached=view.cached
        )


@router.get("/monte-carlo/{job_id}/result")
async def get_monte_carlo_result(
    job_id: str,
    jobs: JobManagerDep,
) -> MonteCarloResult:
    """
    Fetch a completed Monte Carlo dispersion result (samples + statistics +
    landing ellipse + sensitivity).

    Returns 404 if the job is unknown and 409 if it exists but has not
    completed.
    """
    with tracer.start_as_current_span("get_monte_carlo_result"):
        view = jobs.get(job_id)
        if view is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Monte Carlo job not found",
            )
        if view.status is not JobStatus.COMPLETED:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Result not available; job is {view.status.value}",
            )
        return MonteCarloResult(**jobs.get_result(job_id))


@router.get("/simulations/{job_id}")
async def get_simulation_status(
    job_id: str,
    jobs: JobManagerDep,
) -> JobView:
    """Return the current status + progress of a simulation job."""
    with tracer.start_as_current_span("get_simulation_status"):
        view = jobs.get(job_id)
        if view is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Simulation job not found",
            )
        return view


@router.post("/simulations/{job_id}/cancel")
async def cancel_simulation(
    job_id: str,
    jobs: JobManagerDep,
) -> JobView:
    """Request cancellation of a running simulation job."""
    with tracer.start_as_current_span("cancel_simulation"):
        view = jobs.cancel(job_id)
        if view is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Simulation job not found",
            )
        return view


@router.get("/simulations/{job_id}/result")
async def get_simulation_result(
    job_id: str,
    jobs: JobManagerDep,
) -> FlightRunResult:
    """
    Fetch a completed flight simulation's combined result (summary + trajectory
    + starter curves).

    Returns 404 if the job is unknown and 409 if it exists but has not
    completed (still running, failed or cancelled).
    """
    with tracer.start_as_current_span("get_simulation_result"):
        view = jobs.get(job_id)
        if view is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Simulation job not found",
            )
        if view.status is not JobStatus.COMPLETED:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Result not available; job is {view.status.value}",
            )
        return FlightRunResult(**jobs.get_result(job_id))


@router.websocket("/simulations/{job_id}/ws")
async def stream_simulation_progress(websocket: WebSocket, job_id: str):
    """Stream JobView snapshots over a WebSocket until the job is terminal."""
    jobs = get_job_manager()
    await websocket.accept()
    if jobs.get(job_id) is None:
        await websocket.send_json({"error": "Simulation job not found"})
        await websocket.close(code=1008)
        return
    try:
        async for view in jobs.subscribe(job_id):
            await websocket.send_json(view.model_dump(mode="json"))
    except WebSocketDisconnect:  # pragma: no cover - client hangup
        return
    finally:
        try:
            await websocket.close()
        except RuntimeError:  # pragma: no cover - already closed
            pass
