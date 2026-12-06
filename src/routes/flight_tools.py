"""What the Flight page asks of the engine, beside a flight case:

    POST   /cases/flight/profile   the rail, the rocket at launch, the rail
                                   exit, the rail phase, the exit speed
                                   against the rail's length, the wind

The body is a flight case whose environment may be left out. A body that
does not validate is refused with problems placed as for a flight case; an
environment, a motor or a rocket that cannot be built is refused with the
problems the environment, the motor and the rocket profiles give, on their
own stages.
"""

from fastapi import APIRouter
from opentelemetry import trace

from engine.results.flight import (
    FlightProfile,
    FlightProfileRequest,
    flight_profile,
)
from engine.specs.common import BuildError
from src.routes.cases import CaseProblems, ProblemsRoute, _refused

router = APIRouter(
    prefix="/cases/flight",
    tags=["FLIGHT TOOLS"],
    route_class=ProblemsRoute,
    responses={
        422: {"model": CaseProblems, "description": "The body has problems"},
        500: {"description": "Internal Server Error"},
    },
)

tracer = trace.get_tracer(__name__)


@router.post("/profile")
def get_flight_profile(request: FlightProfileRequest) -> FlightProfile:
    """
    What the flight configuration comes to on the pad, before any flight is
    solved: the rail and how far the rocket travels on it before each rail
    button leaves it, the rocket at ignition (mass, weight, thrust, static
    margin), the rail exit with the wind along and across the rail and the
    angle of attack, the rail phase against time (up to 200 times) and
    against the travel, the exit speed against the rail's length, the wind
    at the pad and along and across the rail up to 12 000 m above it, and
    the rocket's outline on the rail. SI units, angles in degrees.

    RocketPy flies the rail phase alone and stops as soon as the rocket is
    off the rail, so the rail exit is RocketPy's own. The flight's events
    and the rocket's parachutes are left out: they do not act on the rail.
    Without an environment the pad is at sea level in the standard
    atmosphere, with standard gravity, and ``environment_assumed`` says so.
    A start from a given state past the rail's end has no rail phase.

    Its ``problems`` are on the flight stage: a rail shorter than the
    distance from the nozzle exit to the upper rail button, a rocket that
    does not leave the rail, a slow rail exit (a warning), the solid
    propulsion equations for a motor that is not solid.
    """
    with tracer.start_as_current_span("get_flight_profile"):
        try:
            return flight_profile(
                request.flight,
                request.rocket,
                request.motor,
                request.environment,
            )
        except BuildError as error:
            return _refused(error.problems)
