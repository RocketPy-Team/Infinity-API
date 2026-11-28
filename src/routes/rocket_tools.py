"""What the Rocket page asks of the engine, beside a flight case:

    POST   /cases/rocket/profile   figures, curves, aerodynamics, the drawing

The rocket is built with its motor as a flight builds them, without the
environment and without flying. A body that does not validate, a motor
that cannot be built and a rocket that cannot be built are refused with
problems placed as for a flight case: those of the motor on the motor
stage, the others on the rocket stage, on the part and the field they are
about.
"""

from fastapi import APIRouter
from fastapi.exceptions import RequestValidationError
from opentelemetry import trace

from engine.results.rocket import (
    RocketProfile,
    RocketProfileRequest,
    rocket_profile,
)
from engine.specs.case import problems_from_validation
from engine.specs.common import BuildError, Problem
from src.routes.cases import (
    CaseProblems,
    ProblemsRoute,
    _Errors,
    _Listed,
    _refused,
)

# The specs of the body, each the stage of its own problems.
_SPECS = ("rocket", "motor")


class RocketProblemsRoute(ProblemsRoute):
    """Problems placed as for a flight case: an error inside the rocket or
    the motor on that stage, on its part and field; one beside them
    (``points``, a field the body does not know) on that field of the
    rocket."""

    def problems(self, error: RequestValidationError) -> list[Problem]:
        errors = _Errors(error.errors()).errors()
        inside = [e for e in errors if e["loc"][:1] in [(s,) for s in _SPECS]]
        beside = [
            {**e, "loc": ("rocket", *e["loc"])}
            for e in errors
            if e["loc"][:1] not in [(s,) for s in _SPECS]
        ]
        return problems_from_validation(
            _Listed(inside), error.body
        ) + problems_from_validation(_Listed(beside), {"rocket": error.body})


router = APIRouter(
    prefix="/cases/rocket",
    tags=["ROCKET TOOLS"],
    route_class=RocketProblemsRoute,
    responses={
        422: {"model": CaseProblems, "description": "The body has problems"},
        500: {"description": "Internal Server Error"},
    },
)

tracer = trace.get_tracer(__name__)


@router.post("/profile")
def get_rocket_profile(request: RocketProfileRequest) -> RocketProfile:
    """
    The rocket's figures with its motor, its curves against time from burn
    start to burn out (``points`` times), its aerodynamics against Mach
    number from 0 to 2 (``points`` values), the centre of pressure and the
    lift of each part that makes lift, and what the app needs to draw it
    to scale with its motor. Positions are in the rocket's coordinates, as
    the spec gives them.

    Built as a flight builds it, without flying: a motor or a rocket that
    cannot be built is refused with 422 and its problems. Its ``problems``
    are warnings on the rocket stage about what does not keep it from being
    built: an unstable rocket, a part ahead of the nose cone's tip.
    """
    with tracer.start_as_current_span("get_rocket_profile"):
        try:
            return rocket_profile(
                request.rocket, request.motor, request.points
            )
        except BuildError as error:
            return _refused(error.problems)
