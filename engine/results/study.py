"""What the Monte Carlo routes return (``design/DECISIONS.md`` 7.9, 7.10):
what a case lets a study vary, what a study can record, and a study's
result.

Every position on the ground is east and north of the launch point, in m,
as RocketPy's ``x`` and ``y``. Results are in RocketPy's units, given with
each result.
"""

from __future__ import annotations

from typing import Literal, Optional, Union

from pydantic import BaseModel, Field

from engine.results.case import EngineInfo, engine_info
from engine.specs.common import Id, Problem, Stage
from engine.views.interface import ApiBaseView

# What a parameter drew, or a case has: a number, or a word (a parachute
# triggered at "apogee").
DrawnValue = Optional[Union[float, str]]


# What can be varied


class StudyParameter(BaseModel):
    """An argument RocketPy's stochastic class of an object can vary."""

    argument: str = Field(description="RocketPy's name of the argument.")
    label: str
    unit: Optional[str] = None
    value: DrawnValue = Field(
        None,
        description=(
            "The case's own value, as RocketPy built it; null when the "
            "case could not be built, or the object has none."
        ),
    )
    draws: Literal["number", "list"] = Field(
        "number",
        description=(
            "number: a named distribution, one of a list of numbers, or a "
            "custom sampler. list: one of a list only."
        ),
    )
    factor: bool = Field(
        False,
        description=(
            "A factor the object's own curve or value is multiplied by: its "
            "value is 1."
        ),
    )


class StudyObject(BaseModel):
    """An object of the case with a stochastic class in RocketPy."""

    stage: Stage
    part: Optional[Id] = Field(
        None, description="The id of the rocket's part, for a part."
    )
    name: str
    kind: str = Field(
        description=(
            "environment, motor, rocket, flight, or the part's kind: nose, "
            "fins, tail, rail_buttons, parachute, air_brakes."
        )
    )
    rocketpy: str = Field(description="RocketPy's stochastic class.")
    parameters: list[StudyParameter] = Field(default_factory=list)


class NotVaried(BaseModel):
    """Something of the case a study cannot vary, and why. It is flown as
    designed in every flight."""

    stage: Stage
    part: Optional[Id] = None
    name: str
    argument: Optional[str] = Field(
        None,
        description="RocketPy's argument; null for the object's own values.",
    )
    reason: str


class StudyParameters(ApiBaseView):
    """What a study of a case can vary."""

    message: str = "What a Monte Carlo study of the case can vary"
    objects: list[StudyObject] = Field(default_factory=list)
    cannot: list[NotVaried] = Field(default_factory=list)
    problems: list[Problem] = Field(
        default_factory=list,
        description=(
            "Why the case could not be built: the objects are listed, "
            "without their values."
        ),
    )
    recordable: list["RecordableResult"] = Field(
        default_factory=list, description="What a study can record."
    )


# What can be recorded


class RecordableResult(BaseModel):
    """A result of a flight a study can record."""

    name: str = Field(description="RocketPy's name, as export_list takes it.")
    label: str
    unit: Optional[str] = None
    default: bool = Field(
        False, description="One of RocketPy's fifteen default results."
    )


class RecordableResults(ApiBaseView):
    message: str = "What a Monte Carlo study can record"
    results: list[RecordableResult] = Field(default_factory=list)


# A study's result


class StudyProblem(BaseModel):
    """Something wrong with a study. ``varied`` is the id of a varied
    parameter; ``field`` a path in the study, such as ``draw.b``,
    ``recorded``, ``computed.0.code`` or ``run.stop.result``."""

    varied: Optional[Id] = None
    field: Optional[str] = None
    message: str


class StudyIteration(BaseModel):
    """One flight: what was drawn and what came out. A failed flight keeps
    what was drawn and its error; the study goes on."""

    index: int
    status: Literal["ok", "failed"]
    error: Optional[str] = None
    drawn: dict[str, DrawnValue] = Field(
        default_factory=dict,
        description="What was drawn, by the id of the varied parameter.",
    )
    results: dict[str, Optional[float]] = Field(
        default_factory=dict,
        description="Each recorded and computed result, by its name.",
    )


class NothingVaried(BaseModel):
    """The flight of the case as it is, with the same results, and where it
    went on the ground."""

    status: Literal["ok", "failed"]
    error: Optional[str] = None
    results: dict[str, Optional[float]] = Field(default_factory=dict)
    track: list[tuple[float, float]] = Field(
        default_factory=list,
        description="(east, north) in m, decimated, from liftoff on.",
    )
    landing: Optional[tuple[float, float]] = Field(
        None, description="(east, north) in m."
    )
    apogee: Optional[tuple[float, float]] = Field(
        None, description="(east, north) in m."
    )


class ResultStatistics(BaseModel):
    """A result over the flights that finished. Mean, median, standard
    deviation and the range of 95 % of flights are RocketPy's own
    (``MonteCarlo.processed_results``: the deviation of the flights, not of
    a sample). Null where there is no flight to count."""

    name: str
    label: str
    unit: Optional[str] = None
    flights: int = Field(description="Flights with a value of it.")
    mean: Optional[float] = None
    median: Optional[float] = None
    std: Optional[float] = None
    low_95: Optional[float] = Field(None, description="2.5th percentile.")
    high_95: Optional[float] = Field(None, description="97.5th percentile.")
    q1: Optional[float] = Field(None, description="25th percentile.")
    q3: Optional[float] = Field(None, description="75th percentile.")
    lowest: Optional[float] = None
    highest: Optional[float] = None
    mean_low: Optional[float] = Field(
        None,
        description=(
            "The confidence interval of the mean, from: RocketPy's bootstrap "
            "(estimate_confidence_interval), 1000 resamples."
        ),
    )
    mean_high: Optional[float] = None
    nothing_varied: Optional[float] = Field(
        None, description="The flight with nothing varied."
    )


class DispersionEllipse(BaseModel):
    """RocketPy's ellipse through ``sigma`` standard deviations of a cloud of
    points (``calculate_confidence_ellipse``)."""

    sigma: int
    center_east: float = Field(description="m east of the launch point.")
    center_north: float = Field(description="m north of the launch point.")
    semi_major: float = Field(description="m")
    semi_minor: float = Field(description="m")
    angle: float = Field(
        description=(
            "Of the semi-major axis, in degrees counterclockwise from east."
        )
    )


class StudyPoints(BaseModel):
    """Points on the ground of the flights that finished (landing: RocketPy's
    x_impact and y_impact; apogee: apogee_x and apogee_y), with their 1, 2
    and 3 sigma ellipses. No ellipse for fewer than three points."""

    index: list[int] = Field(default_factory=list)
    east: list[float] = Field(default_factory=list, description="m")
    north: list[float] = Field(default_factory=list, description="m")
    ellipses: list[DispersionEllipse] = Field(default_factory=list)
    nothing_varied: Optional[tuple[float, float]] = Field(
        None, description="(east, north) in m of the flight as designed."
    )


class ParameterSensitivity(BaseModel):
    """A varied parameter in RocketPy's sensitivity model of a result."""

    varied: Id
    share: float = Field(
        description="Its share of the result's variance, from 0 to 1."
    )
    effect: float = Field(
        description=(
            "How far one standard deviation of it moves the result, in the "
            "result's unit, signed."
        )
    )


class ResultSensitivity(BaseModel):
    """RocketPy's ``SensitivityModel`` of a result: a straight line fitted on
    the varied parameters. ``note`` says why there is none."""

    result: str
    flights: int = 0
    parameters: list[ParameterSensitivity] = Field(default_factory=list)
    unexplained: Optional[float] = Field(
        None,
        description=(
            "The share of the variance the line does not explain (the "
            "linear approximation error), from 0 to 1."
        ),
    )
    mean: Optional[float] = None
    std: Optional[float] = Field(
        None, description="The model's standard deviation of the result."
    )
    note: Optional[str] = None


class LeftOut(BaseModel):
    """A varied parameter left out of the sensitivity models, and why."""

    varied: Id
    reason: str


class StudySensitivity(BaseModel):
    results: list[ResultSensitivity] = Field(default_factory=list)
    left_out: list[LeftOut] = Field(default_factory=list)


class SettledWidth(BaseModel):
    flights: int
    width: Optional[float] = None


class StudySettled(BaseModel):
    """How a study stopped when a result had settled: the width of the
    confidence interval of its mean after each batch, as RocketPy's
    simulate_convergence gives it."""

    result: str
    confidence: float
    tolerance: float
    settled: bool
    widths: list[SettledWidth] = Field(default_factory=list)


class StudyFiles(BaseModel):
    """The text of RocketPy's three files, as ``MonteCarlo`` writes and reads
    them: one JSON object a line."""

    name: str
    inputs: str = ""
    outputs: str = ""
    errors: str = ""


class StudyResult(ApiBaseView):
    """Everything the Monte Carlo page shows of a study.

    A study that could not start (the case cannot be built, or the study
    has problems) is a result with status "failed" and its problems. One
    stopped by the user before its end has status "stopped" and what was
    flown until then.
    """

    message: str = "Monte Carlo study done"
    status: Literal["done", "stopped", "failed"] = "done"
    problems: list[Problem] = Field(default_factory=list)
    study_problems: list[StudyProblem] = Field(default_factory=list)
    engine: EngineInfo = Field(default_factory=engine_info)
    seed: Optional[int] = Field(None, description="The seed the draws used.")
    flights: int = Field(0, description="Flights in the study, kept ones too.")
    ok: int = 0
    failed: int = 0
    kept: int = Field(0, description="Flights kept from an earlier run.")
    workers: int = Field(1, description="Processes that flew them.")
    solve_time: Optional[float] = Field(
        None, description="Wall time of this run, s."
    )
    recorded: list[RecordableResult] = Field(
        default_factory=list,
        description="The results recorded, computed ones last, unit-less.",
    )
    nothing_varied: Optional[NothingVaried] = None
    iterations: list[StudyIteration] = Field(default_factory=list)
    statistics: list[ResultStatistics] = Field(default_factory=list)
    landing: Optional[StudyPoints] = None
    apogee: Optional[StudyPoints] = None
    sensitivity: StudySensitivity = Field(default_factory=StudySensitivity)
    settled: Optional[StudySettled] = None
    files: Optional[StudyFiles] = None


# The catalogue names the recordable results, defined after it.
StudyParameters.model_rebuild()
