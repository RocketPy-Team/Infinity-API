"""What the Environment page asks of the engine, beside a flight case:

    POST   /cases/environment/profile                 the atmosphere drawn
    POST   /cases/environment/fetch                   fetch it -> job id
    GET    /cases/environment/fetch/{job_id}/result   the fetched profile
    POST   /cases/environment/elevation               Open-Elevation's

The profile is built as a flight builds it, so it never touches the
network. A fetch is a job: its status, cancel and WebSocket are the
``/simulations/{job_id}`` routes, as for ``/cases/simulations``.

A body that does not validate is refused with problems on the environment
stage, as for a flight case; anything that keeps a fetch or an elevation
from being found is a problem in the answer, not an error.
"""

import os
from urllib.parse import urlparse

from fastapi import APIRouter, HTTPException, status
from fastapi.exceptions import RequestValidationError
from opentelemetry import trace

from engine.builders.atmosphere import find_elevation
from engine.jobs import JobStatus, JobSubmitted
from engine.jobs.runner import run_atmosphere_fetch
from engine.results.environment import (
    AtmosphereFetched,
    AtmosphereFetchRequest,
    ElevationFound,
    ElevationRequest,
    EnvironmentProfile,
    EnvironmentProfileRequest,
    environment_profile,
)
from engine.specs.case import problems_from_validation
from engine.specs.common import Problem, problem
from src.dependencies import JobManagerDep
from src.routes.cases import CaseProblems, ProblemsRoute, _Errors, _refused


class _Listed:
    """Validation errors already taken out of a request, in the shape
    ``problems_from_validation`` reads."""

    def __init__(self, errors):
        self._errors = errors

    def errors(self):
        return self._errors


class EnvironmentProblemsRoute(ProblemsRoute):
    """Problems placed as for a flight case, all on the environment stage:
    an error inside the spec on its field, one beside it (``points``,
    ``file``, a point's ``latitude``) on that field of the environment."""

    def problems(self, error: RequestValidationError) -> list[Problem]:
        errors = _Errors(error.errors()).errors()
        inside = [e for e in errors if e["loc"][:1] == ("environment",)]
        beside = [
            {**e, "loc": ("environment", *e["loc"])}
            for e in errors
            if e["loc"][:1] != ("environment",)
        ]
        return problems_from_validation(
            _Listed(inside), error.body
        ) + problems_from_validation(
            _Listed(beside), {"environment": error.body}
        )


router = APIRouter(
    prefix="/cases/environment",
    tags=["ENVIRONMENT TOOLS"],
    route_class=EnvironmentProblemsRoute,
    responses={
        404: {"description": "Not found"},
        409: {"description": "Result not ready"},
        422: {"model": CaseProblems, "description": "The body has problems"},
        500: {"description": "Internal Server Error"},
    },
)

tracer = trace.get_tracer(__name__)


@router.post("/profile")
def get_environment_profile(
    request: EnvironmentProfileRequest,
) -> EnvironmentProfile:
    """
    The environment's atmosphere at evenly spaced heights, from the site's
    elevation to its maximum expected height, and at the pad.

    Built as a flight builds it, so nothing is fetched: an atmosphere not
    fetched yet is a problem, and the lists are then empty. Gravity at the
    pad is given even then.
    """
    with tracer.start_as_current_span("get_environment_profile"):
        return environment_profile(request.environment, request.points)


@router.post("/fetch", status_code=202, response_model=JobSubmitted)
async def submit_atmosphere_fetch(
    request: AtmosphereFetchRequest, jobs: JobManagerDep
):
    """
    Fetch the environment's atmosphere (a Wyoming sounding, a forecast, a
    reanalysis or an ensemble) in a worker process.

    Never served from a cache: a forecast changes every few hours, and
    fetching again must fetch again. Poll ``GET /simulations/{job_id}`` or
    stream ``WS /simulations/{job_id}/ws``; fetch
    ``GET /cases/environment/fetch/{job_id}/result``.
    """
    with tracer.start_as_current_span("submit_atmosphere_fetch"):
        refused = _fetch_refused(request)
        if refused:
            return _refused(refused)
        view = jobs.submit(
            run_atmosphere_fetch, args=(request.model_dump(mode="json"),)
        )
        return JobSubmitted(
            message="Atmosphere fetch submitted",
            job_id=view.job_id,
            status=view.status,
            cached=view.cached,
        )


@router.get("/fetch/{job_id}/result")
async def get_atmosphere_fetch_result(
    job_id: str, jobs: JobManagerDep
) -> AtmosphereFetched:
    """
    The fetched atmosphere: its profile, to keep in the spec as the
    atmosphere's ``resolved``.

    One that could not be fetched is still a completed job: its result has
    status "failed" and one problem. Returns 404 if the job is unknown and
    409 if it has not completed.
    """
    with tracer.start_as_current_span("get_atmosphere_fetch_result"):
        view = jobs.get(job_id)
        if view is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Fetch job not found",
            )
        if view.status is not JobStatus.COMPLETED:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Result not available; job is {view.status.value}",
            )
        return AtmosphereFetched(**jobs.get_result(job_id))


@router.post("/elevation")
def get_elevation(request: ElevationRequest) -> ElevationFound:
    """
    The elevation of a point, in m above sea level, from Open-Elevation
    (through RocketPy). When it gives none, the answer has a problem on the
    elevation, to be typed instead.
    """
    with tracer.start_as_current_span("get_elevation"):
        return find_elevation(request.latitude, request.longitude)


def _fetch_refused(request: AtmosphereFetchRequest) -> list[Problem]:
    """A fetch refused before a job is queued: an atmosphere with nothing to
    fetch, and, outside the desktop application, a file on the engine's own
    disk, which is not the person's file."""
    kind = request.environment.atmosphere.kind
    if kind in ("standard", "custom"):
        return [
            problem(
                "environment",
                f"There is nothing to fetch for the {kind} atmosphere: it is "
                "flown as it is set here.",
                field="atmosphere",
            )
        ]
    file = request.file
    if (
        file is not None
        and urlparse(file).scheme not in ("http", "https")
        # The desktop sidecar, as for code (``code_allowed``).
        and os.getenv("SIDECAR_MODE") != "1"
    ):
        return [
            problem(
                "environment",
                "A file on this computer is read only by the desktop "
                "application: give the OPeNDAP address of the data instead.",
                field="file",
            )
        ]
    return []
