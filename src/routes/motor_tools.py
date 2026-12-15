"""What the Motor page asks of the engine, beside a flight case:

    POST   /cases/motor/profile                figures, curves, the drawing
    POST   /cases/motor/thrust-file            thrust points of a motor file
    POST   /cases/motor/table-file             rows of a table file
    POST   /cases/motor/expression-points      an expression read at points
    POST   /cases/motor/thrustcurve/catalogue  ThrustCurve.org's motors
    POST   /cases/motor/thrustcurve/download   one motor's thrust points

The profile is built as a flight builds the motor. A body that does not
validate, and a motor that cannot be built, are refused with problems on
the motor stage, as for a flight case. A file that cannot be read, an
expression that cannot be read (its writer may be typing it still) and a
ThrustCurve.org that cannot be asked are problems in the answer, not
errors; ThrustCurve.org is asked directly, with a short timeout, not in a
job. Its catalogue is kept on this computer for a week, so the app searches
and filters it itself.
"""

from fastapi import APIRouter
from opentelemetry import trace

from engine.builders.expression_points import expression_points
from engine.builders.table_files import read_table_file
from engine.builders.thrust_files import read_thrust_file
from engine.builders.thrustcurve import catalogue, download_motor
from engine.results.motor import (
    ExpressionPoints,
    ExpressionPointsRequest,
    MotorProfile,
    MotorProfileRequest,
    TableFileRequest,
    TablePoints,
    ThrustCurveCatalogue,
    ThrustCurveCatalogueRequest,
    ThrustCurveDownloadRequest,
    ThrustFileRequest,
    ThrustPoints,
    motor_profile,
)
from engine.specs.common import BuildError
from src.routes.cases import CaseProblems, StageProblemsRoute, _refused


class MotorProblemsRoute(StageProblemsRoute):
    """Problems placed as for a flight case, all on the motor stage: an
    error inside the spec on its field, one beside it (``points``,
    ``text``, ``catalogue``, ``id``) on that field of the motor."""

    stage = "motor"


router = APIRouter(
    prefix="/cases/motor",
    tags=["MOTOR TOOLS"],
    route_class=MotorProblemsRoute,
    responses={
        422: {"model": CaseProblems, "description": "The body has problems"},
        500: {"description": "Internal Server Error"},
    },
)

tracer = trace.get_tracer(__name__)


@router.post("/profile")
def get_motor_profile(request: MotorProfileRequest) -> MotorProfile:
    """
    The motor's figures, its curves against time from burn start to burn
    out (``points`` times evenly spaced, and the times of the thrust
    curve's own points between them), its grains and tanks, and a to-scale
    cut of it at ignition.

    Built as a flight builds it: a motor that cannot be built is refused
    with 422 and its problems. Its ``problems`` are warnings, each on its
    field, about what does not keep it from being built.
    """
    with tracer.start_as_current_span("get_motor_profile"):
        try:
            return motor_profile(request.motor, request.points)
        except BuildError as error:
            return _refused(error.problems)


@router.post("/thrust-file")
def read_motor_file(request: ThrustFileRequest) -> ThrustPoints:
    """
    The thrust points of a motor file the app read (.eng, .rse, or .csv of
    time and thrust), its header when it has one (SI), and ``thrust_from``
    naming the file. A file that cannot be read has a problem on ``text``
    and no points.
    """
    with tracer.start_as_current_span("read_motor_file"):
        return read_thrust_file(request.name, request.text)


@router.post("/thrustcurve/catalogue")
def thrustcurve_catalogue(
    request: ThrustCurveCatalogueRequest,
) -> ThrustCurveCatalogue:
    """
    Every motor ThrustCurve.org knows, with ``fetched_at``. The copy kept
    on this computer is the answer while it is younger than a week, unless
    ``refresh`` asks the service again; a new one is kept. The service not
    reached is a warning on ``catalogue`` when an older copy is shown, an
    error with no motors when there is none.
    """
    with tracer.start_as_current_span("thrustcurve_catalogue"):
        return catalogue(request.refresh)


@router.post("/thrustcurve/download")
def download_thrustcurve(request: ThrustCurveDownloadRequest) -> ThrustPoints:
    """
    The thrust points and header of a ThrustCurve.org motor, by its id,
    with ``thrust_from`` naming it. The service not reached, or no curve
    to read, is a problem on ``id``.
    """
    with tracer.start_as_current_span("download_thrustcurve"):
        return download_motor(request.id)


@router.post("/table-file")
def read_table_file_route(request: TableFileRequest) -> TablePoints:
    """
    The rows of a table file the app read (.csv: rows of numbers separated
    by commas, one header line at most), each of ``columns`` numbers: 2 for
    a value against time or a profile, 3 for a density against temperature
    and pressure, up to 12 for a coefficient against several variables.
    Left out, every row holds as many numbers as the first, 2 at least. For
    2 columns the first must grow. ``header`` has the names of the columns
    when the first line is one of names, else None. A file that cannot be
    read has a problem on ``text`` naming the line, and no rows.
    """
    with tracer.start_as_current_span("read_table_file"):
        return read_table_file(request.name, request.text, request.columns)


@router.post("/expression-points")
def read_expression_points(
    request: ExpressionPointsRequest,
) -> ExpressionPoints:
    """
    An expression a person typed, read at points for a small plot of it,
    as the rows of the table a tank would take instead. ``of: "time"``: an
    expression of t, read at ``points`` times evenly spaced from ``start``
    to ``end``, as (t, value) rows. ``of: "state"``: an expression of T and
    p, read at every one of ``temperatures`` at every one of
    ``pressures``, as (T, p, value) rows, all the temperatures at the first
    pressure, then at the next.

    An expression that cannot be read has the evaluator's words as an
    error on ``text``, and no rows. A point where it has no finite value is
    left out, and a warning on ``text`` names the first; with no value at
    any point that is an error, and there are no rows. Nothing is cached.
    """
    with tracer.start_as_current_span("read_expression_points"):
        return expression_points(request)
