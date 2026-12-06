"""What the Rocket page asks of the engine, beside a flight case:

    POST   /cases/rocket/profile             figures, curves, aerodynamics,
                                             the drawing
    POST   /cases/rocket/code                code names, and help with code
                                             being written, for the rocket
                                             and the flight's events
    POST   /cases/rocket/coefficient-points  a coefficient's expression read
                                             at points

The rocket is built with its motor as a flight builds them, without the
environment and without flying. A body that does not validate, a motor
that cannot be built and a rocket that cannot be built are refused with
problems placed as for a flight case: those of the motor on the motor
stage, the others on the rocket stage, on the part and the field they are
about.

The code route takes the parts as far as they are known, not a rocket
spec, since code is written while the rocket is unfinished. It reads the
code without running it, so it answers outside the desktop application too.
The coefficient route reads an expression as the rocket's coefficients are
read, never as code; an expression that cannot be read (its writer may be
typing it still) is a problem in the answer, not an error.
"""

from fastapi import APIRouter
from fastapi.exceptions import RequestValidationError
from opentelemetry import trace

from engine.builders.coefficient_points import coefficient_points
from engine.results.code import CodeHelp, CodeRequest, code_help
from engine.results.rocket import (
    CoefficientPoints,
    CoefficientPointsRequest,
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
    number from 0 to 2 (``points`` values), the center of pressure and the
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


@router.post("/code")
def check_rocket_code(request: CodeRequest) -> CodeHelp:
    """
    Each part's code name by its id (RocketPy's rule, the name in
    snake_case; None for a part with no name yet) and the code names two
    parts share, which a rocket refuses.

    With ``events``, the flight's events as far as they are known: each
    event's code name by its id in ``event_names``, and the code names two
    events, or an event and a controller, share. Code of either kind then
    lists the events' outputs and has ``events.<code name>`` checked.

    With ``part`` (the id of a controller, a parachute or an effector) and
    ``what`` (which of its pieces of code: ``controller``, ``trigger``,
    ``thrust_effector``, ``force_effector``, ``enable_on``, ``disable_on``;
    left out, the part's own), or with ``event`` (the id of a flight event)
    and ``what`` (``event``, its own, or ``enable_on``, ``disable_on``):
    the functions the code defines, a template that uses this rocket's
    names, the names it can use in groups, and the problems of ``code`` by
    line. The code is read, never run. A ``part`` or an ``event`` that is
    not given, or holds no such code, is refused with 422.
    """
    with tracer.start_as_current_span("check_rocket_code"):
        return code_help(request)


@router.post("/coefficient-points")
def read_coefficient_points(
    request: CoefficientPointsRequest,
) -> CoefficientPoints:
    """
    A coefficient's expression a person typed, such as ``0.4 + 0.1 *
    mach**2``, read at points for a plot of it, on a surface with
    ``controls`` (none for the model of the whole rocket). Each of
    ``points`` (0 to 2000) gives the value of each of ``variables`` in
    order; each row of the answer is that point followed by the
    expression's value. A variable the expression uses that is not among
    ``variables`` is taken as 0. ``used`` is what the expression uses:
    RocketPy's variables in RocketPy's order, then the controls. With no
    points the answer is ``used`` alone.

    An expression that cannot be read has the evaluator's words as an
    error on ``text``, and no rows and nothing used. A point where it has
    no finite value is left out, and a warning on ``text`` names the
    first; with no value at any point that is an error, and there are no
    rows. Nothing is cached.
    """
    with tracer.start_as_current_span("read_coefficient_points"):
        return coefficient_points(request)
