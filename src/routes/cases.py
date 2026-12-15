"""Flight cases: the GUI's models, checked and solved.

A flight case is an environment, a motor, a rocket and a flight configuration
sent side by side (``engine.specs``). These routes stand beside the older
``/simulations`` ones, which take the nested ``FlightModel``:

    POST   /cases/check                        build without solving
    POST   /cases/python                       the case as RocketPy code
    POST   /cases/simulations                  submit -> job id
    GET    /cases/simulations/{job_id}/result  the solved case

Status, cancel and the WebSocket of a job are the ``/simulations/{job_id}``
routes: a job is a job, whatever it solves.

Whatever is wrong with a case comes back as *problems*, each placed on its
stage, part and field, with status 422 when the case cannot be built.
"""

from typing import Callable

from fastapi import APIRouter, HTTPException, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from opentelemetry import trace
from pydantic import BaseModel, Field

from engine.builders.case import build_case
from engine.builders.code import code_allowed
from engine.jobs import JobStatus, JobSubmitted, spec_hash
from engine.jobs.runner import run_flight_case
from engine.results.case import CaseCheck, CodeName, FlightCaseResult
from engine.script import CasePython, CasePythonRequest, case_python
from engine.specs.case import (
    FlightCase,
    case_has_code,
    problems_from_validation,
)
from engine.specs.common import (
    BuildError,
    Problem,
    Stage,
    code_name,
    problem,
)
from src.dependencies import JobManagerDep


class CaseProblems(BaseModel):
    """The body of a 422 from these routes."""

    message: str = "The flight case has problems"
    problems: list[Problem] = Field(default_factory=list)


def _refused(problems: list[Problem]) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        content=CaseProblems(problems=problems).model_dump(mode="json"),
    )


class _Errors:
    """A request's validation errors in the shape of a pydantic error, with
    the leading "body" taken off their locations."""

    def __init__(self, errors):
        self._errors = [
            {**error, "loc": tuple(error["loc"])[1:]}
            for error in errors
            if error.get("loc") and error["loc"][0] == "body"
        ]

    def errors(self):
        return self._errors


class ProblemsRoute(APIRoute):
    """A case that does not validate is refused with problems placed on its
    stage, part and field, not with FastAPI's list of locations."""

    def get_route_handler(self) -> Callable:
        original = super().get_route_handler()

        async def handler(request: Request):
            try:
                return await original(request)
            except RequestValidationError as error:
                found = self.problems(error)
                if not found:  # not about the body: leave it to FastAPI
                    raise
                return _refused(found)

        return handler

    def problems(self, error: RequestValidationError) -> list[Problem]:
        """The problems of a body that does not validate. A route whose body
        is not a flight case places them its own way."""
        return problems_from_validation(_Errors(error.errors()), error.body)


class _Listed:
    """Validation errors already taken out of a request, in the shape
    ``problems_from_validation`` reads."""

    def __init__(self, errors):
        self._errors = errors

    def errors(self):
        return self._errors


class StageProblemsRoute(ProblemsRoute):
    """Problems of a body about one spec, all placed on that spec's stage:
    an error inside the spec (the body's field named as the stage) on its
    field, one beside it (``points``, ``file``, ``id``) on that field of
    the stage. A subclass names its stage."""

    stage: Stage = "flight"

    def problems(self, error: RequestValidationError) -> list[Problem]:
        stage = self.stage
        errors = _Errors(error.errors()).errors()
        inside = [e for e in errors if e["loc"][:1] == (stage,)]
        beside = [
            {**e, "loc": (stage, *e["loc"])}
            for e in errors
            if e["loc"][:1] != (stage,)
        ]
        return problems_from_validation(
            _Listed(inside), error.body
        ) + problems_from_validation(_Listed(beside), {stage: error.body})


router = APIRouter(
    prefix="/cases",
    tags=["CASE"],
    route_class=ProblemsRoute,
    responses={
        404: {"description": "Not found"},
        409: {"description": "Result not ready"},
        422: {"model": CaseProblems, "description": "The case has problems"},
        500: {"description": "Internal Server Error"},
    },
)

tracer = trace.get_tracer(__name__)


def _code_refused(case: FlightCase) -> list[Problem]:
    """Code is run only by the desktop sidecar: elsewhere a case that carries
    any is refused before anything is built."""
    if case_has_code(case) and not code_allowed():
        return [
            problem(
                "rocket",
                "This case carries Python (a controller, a trigger or a "
                "flight event), which this engine does not run. Code runs "
                "only in the desktop application.",
            )
        ]
    return []


@router.post("/check")
async def check_case(case: FlightCase) -> CaseCheck:
    """
    Build a flight case without solving it.

    Returns its problems (none when it can be flown) and the name each part
    of the rocket and each flight event goes by in code.
    """
    with tracer.start_as_current_span("check_case"):
        problems = _code_refused(case)
        if not problems:
            try:
                build_case(case, solve=False)
            except BuildError as error:
                problems = error.problems
        return CaseCheck(
            problems=problems,
            parts=[
                CodeName(id=part.id, code_name=code_name(part.name))
                for part in case.rocket.parts
            ],
            events=[
                CodeName(id=event.id, code_name=code_name(event.name))
                for event in case.flight.events
            ],
        )


@router.post("/python")
async def write_case_python(request: CasePythonRequest) -> CasePython:
    """
    Write a flight case as RocketPy code, one cell per stage.

    Each stage is the spec its field of a flight case takes, or null for a
    stage not finished, and is validated and written on its own. The cells
    are always, in order: the imports, the environment, the motor, the
    rocket and the flight; a stage absent has no code, and one that does
    not validate, or cannot be written, has its problems instead. Nothing
    is built or run, so a case that carries Python is written here too.
    """
    with tracer.start_as_current_span("write_case_python"):
        return case_python(request)


@router.post("/simulations", status_code=202, response_model=JobSubmitted)
async def submit_case(case: FlightCase, jobs: JobManagerDep):
    """
    Submit a flight case to be solved in a worker process.

    The case is hashed and either served from cache or queued. Poll
    ``GET /simulations/{job_id}`` or stream ``WS /simulations/{job_id}/ws``;
    fetch ``GET /cases/simulations/{job_id}/result``.
    """
    with tracer.start_as_current_span("submit_case"):
        refused = _code_refused(case)
        if refused:
            return _refused(refused)
        spec = case.model_dump(mode="json")
        view = jobs.submit(
            run_flight_case,
            args=(spec,),
            hash_key=spec_hash({"case": spec}),
        )
        return JobSubmitted(
            job_id=view.job_id, status=view.status, cached=view.cached
        )


@router.get("/simulations/{job_id}/result")
async def get_case_result(
    job_id: str,
    jobs: JobManagerDep,
) -> FlightCaseResult:
    """
    Fetch a solved flight case: summary, trajectory, attitude, every output.

    A case that could not be built or solved is still a completed job: its
    result has status "failed" and its problems. Returns 404 if the job is
    unknown and 409 if it has not completed.
    """
    with tracer.start_as_current_span("get_case_result"):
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
        return FlightCaseResult(**jobs.get_result(job_id))
