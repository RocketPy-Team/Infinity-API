"""Monte Carlo studies of flight cases, flown by RocketPy's stochastic
classes (``design/DECISIONS.md`` 7.9, 7.10 and 13.8):

    POST   /cases/monte-carlo/parameters       what a case lets a study vary
    GET    /cases/monte-carlo/recordable       what a study can record
    POST   /cases/monte-carlo                  submit a study -> job id
    GET    /cases/monte-carlo/{job_id}/result  the study's result
    POST   /cases/monte-carlo/read             a study from its kept files

Status, progress (flights done of the flights asked, and failures) and the
WebSocket of a study's job are the ``/simulations/{job_id}`` routes. Its
cancel, ``POST /simulations/{job_id}/cancel``, stops the study after the
flights in progress: the job completes and its result, with status
"stopped", holds the flights flown. Asked a second time, the job is
cancelled outright.

A request that does not validate is refused with 422: the case's problems
placed on its stage, part and field, as the ``/cases`` routes place them,
and the study's on its varied parameter and field.
"""

from typing import Callable, get_args

from fastapi import APIRouter, HTTPException, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from opentelemetry import trace
from pydantic import BaseModel, Field

from engine.builders.code import code_allowed
from engine.jobs import JobStatus, JobSubmitted, spec_hash
from engine.jobs.runner import run_monte_carlo_study
from engine.results.study import (
    RecordableResults,
    StudyParameters,
    StudyProblem,
    StudyResult,
)
from engine.specs.case import FlightCase, problems_from_validation
from engine.specs.common import Problem
from engine.specs.study import Distribution, StudyRequest, study_has_code
from src.dependencies import JobManagerDep
from src.routes.cases import (
    CaseProblems,
    ProblemsRoute,
    _code_refused,
    _Errors,
    _Listed,
)


class StudyProblems(BaseModel):
    """The body of a 422 from these routes."""

    message: str = "The Monte Carlo study has problems"
    problems: list[Problem] = Field(
        default_factory=list, description="The case's."
    )
    study_problems: list[StudyProblem] = Field(
        default_factory=list, description="The study's."
    )


def _refused(problems=(), study_problems=()) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        content=StudyProblems(
            problems=list(problems), study_problems=list(study_problems)
        ).model_dump(mode="json"),
    )


# The kinds of a draw and of a stop, which pydantic puts in an error's
# location.
_KINDS = frozenset(
    (*get_args(Distribution), "list", "custom", "count", "settled")
)


def _study_problems(errors: list[dict], body) -> list[StudyProblem]:
    """Validation errors of the study, or beside it, as problems on the
    varied parameter they are about and the path of their field."""
    found = []
    varied = []
    if isinstance(body, dict) and isinstance(body.get("study"), dict):
        varied = body["study"].get("varied") or []
    for error in errors:
        loc = [str(step) for step in error["loc"]]
        varied_id = None
        if loc[:2] == ["study", "varied"] and len(loc) > 2:
            place = error["loc"][2]
            if isinstance(place, int) and place < len(varied):
                item = varied[place]
                if isinstance(item, dict) and isinstance(item.get("id"), str):
                    varied_id = item["id"]
            loc = loc[3:]
        elif loc[:1] == ["study"]:
            loc = loc[1:]
        # A tagged union names the kind it tried: not a field of the body.
        loc = [step for step in loc if step not in _KINDS]
        message = error.get("msg", "Invalid value")
        if message.startswith("Value error, "):
            message = message[len("Value error, ") :]
        found.append(
            StudyProblem(
                varied=varied_id,
                field=".".join(loc) or None,
                message=message,
            )
        )
    return found


class StudyProblemsRoute(ProblemsRoute):
    """A study that does not validate: the case's errors as the case's
    problems, the others as the study's."""

    def get_route_handler(self) -> Callable:
        original = super(ProblemsRoute, self).get_route_handler()

        async def handler(request: Request):
            try:
                return await original(request)
            except RequestValidationError as error:
                errors = _Errors(error.errors()).errors()
                if not errors:
                    raise
                body = error.body if isinstance(error.body, dict) else {}
                in_case = [
                    {**e, "loc": e["loc"][1:]}
                    for e in errors
                    if e["loc"][:1] == ("case",) and len(e["loc"]) > 1
                ]
                others = [
                    e
                    for e in errors
                    if not (e["loc"][:1] == ("case",) and len(e["loc"]) > 1)
                ]
                return _refused(
                    problems_from_validation(
                        _Listed(in_case), body.get("case")
                    ),
                    _study_problems(others, body),
                )

        return handler


router = APIRouter(
    prefix="/cases/monte-carlo",
    tags=["MONTE CARLO"],
    route_class=StudyProblemsRoute,
    responses={
        404: {"description": "Not found"},
        409: {"description": "Result not ready"},
        422: {
            "model": StudyProblems,
            "description": "The case or the study has problems",
        },
        500: {"description": "Internal Server Error"},
    },
)

# The catalogue's body is a flight case, refused as the /cases routes do.
case_router = APIRouter(
    prefix="/cases/monte-carlo",
    tags=["MONTE CARLO"],
    route_class=ProblemsRoute,
)

tracer = trace.get_tracer(__name__)


def _code_refused_study(request: StudyRequest):
    """Code is run only by the desktop sidecar: a study that carries any, or
    whose case does, is refused before anything is built."""
    problems = _code_refused(request.case)
    study_problems = []
    if study_has_code(request.study) and not code_allowed():
        study_problems.append(
            StudyProblem(
                message=(
                    "This study carries Python (a custom sampler or a "
                    "computed result), which this engine does not run. Code "
                    "runs only in the desktop application."
                )
            )
        )
    if problems or study_problems:
        return _refused(problems, study_problems)
    return None


@case_router.post(
    "/parameters",
    responses={
        422: {"model": CaseProblems, "description": "The case has problems"},
    },
)
def study_parameters(case: FlightCase) -> StudyParameters:
    """
    What a Monte Carlo study of a flight case can vary.

    For each object of the case with a stochastic class in RocketPy, in the
    order environment, motor, rocket, the rocket's parts, flight: the
    arguments it can vary, with the case's value of each as RocketPy built
    it. Then what cannot be varied, and why, and what a study can record.
    A case that cannot be built lists its objects without values, and its
    problems.
    """
    from engine.builders.study import study_parameters as parameters

    with tracer.start_as_current_span("study_parameters"):
        return parameters(case)


@router.get("/recordable")
async def recordable_results() -> RecordableResults:
    """What a Monte Carlo study can record of each flight: RocketPy's names
    and units, RocketPy's fifteen defaults marked."""
    from engine.builders.study import recordable_results as recordable

    return RecordableResults(results=recordable())


@router.post("", status_code=202, response_model=JobSubmitted)
async def submit_study(request: StudyRequest, jobs: JobManagerDep):
    """
    Submit a Monte Carlo study of a flight case, flown in a worker process.

    Refused with 422 when the study has problems that need nothing built
    (an argument the case cannot vary, a result RocketPy cannot record). A
    case that cannot be built is a completed job whose result has status
    "failed" and its problems. A study with a seed is served from the cache
    when the same request was flown before.
    """
    from engine.builders.study import study_problems

    with tracer.start_as_current_span("submit_study"):
        refused = _code_refused_study(request)
        if refused is not None:
            return refused
        problems = study_problems(request.case, request.study)
        if problems:
            return _refused(study_problems=problems)
        spec = request.model_dump(mode="json")
        view = jobs.submit(
            run_monte_carlo_study,
            args=(spec,),
            hash_key=(
                spec_hash({"monte_carlo": spec})
                if request.study.run.seed is not None
                else None
            ),
            stoppable=True,
        )
        return JobSubmitted(
            job_id=view.job_id, status=view.status, cached=view.cached
        )


@router.get("/{job_id}/result")
async def get_study_result(job_id: str, jobs: JobManagerDep) -> StudyResult:
    """
    Fetch the result of a Monte Carlo study.

    A study that could not start is still a completed job: its result has
    status "failed" and its problems. One stopped by its cancel has status
    "stopped". Returns 404 if the job is unknown and 409 if it has not
    completed.
    """
    with tracer.start_as_current_span("get_study_result"):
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
        return StudyResult(**jobs.get_result(job_id))


@router.post("/read", response_model=StudyResult)
def read_study(request: StudyRequest):
    """
    A Monte Carlo study as its kept files hold it (``kept``, the text of
    RocketPy's three files), as a project opened again shows it: the same
    result as a study's, with nothing flown but the flight with nothing
    varied. Refused with 422 without ``kept``.
    """
    from engine.builders.study import read_study as read

    with tracer.start_as_current_span("read_study"):
        refused = _code_refused_study(request)
        if refused is not None:
            return refused
        if request.kept is None:
            return _refused(
                study_problems=[
                    StudyProblem(
                        field="kept",
                        message=(
                            "Reading a study needs the text of its three "
                            "files (kept)."
                        ),
                    )
                ]
            )
        result = read(request)
        if result.status == "failed" and result.study_problems:
            return _refused(result.problems, result.study_problems)
        return result
