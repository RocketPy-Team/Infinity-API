"""A Monte Carlo study of a flight case (``design/DECISIONS.md`` 7.9, 7.10
and 13.8): what is varied and how it is drawn, what is recorded for each
flight, and how the study is run.

The arguments a study varies are RocketPy's, as its stochastic classes take
them (``rocketpy.stochastic``), on the objects the case builds: the
environment, the motor, the rocket and each of its parts, and the flight
configuration. A part is named by its id in the case.
"""

from __future__ import annotations

import keyword
import re
from typing import Annotated, Literal, Optional, Union

from pydantic import Field, field_validator, model_validator

from engine.specs.case import FlightCase
from engine.specs.common import Id, SpecModel, Stage

# The named distributions of ``numpy.random`` that take two numbers. RocketPy
# calls the one named with the two numbers given, whatever they mean to it
# (7.9): the mean and the standard deviation of a normal, the lowest and the
# highest of a uniform, the shape and the scale of a gamma.
Distribution = Literal[
    "normal",
    "uniform",
    "gamma",
    "gumbel",
    "laplace",
    "logistic",
    "wald",
    "binomial",
]

# RocketPy's fifteen results recorded for each flight when it is given no
# list of its own (``MonteCarlo``'s ``export_list``).
ROCKETPY_DEFAULT_RECORDED = (
    "apogee",
    "apogee_time",
    "apogee_x",
    "apogee_y",
    "t_final",
    "x_impact",
    "y_impact",
    "impact_velocity",
    "initial_stability_margin",
    "out_of_rail_stability_margin",
    "out_of_rail_time",
    "out_of_rail_velocity",
    "max_mach_number",
    "frontal_surface_wind",
    "lateral_surface_wind",
)

# A file name RocketPy's three files can be given: no folders.
_FILE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.\- ]{0,63}$")


class DistributionDraw(SpecModel):
    """A number drawn from a named distribution, called with ``a`` and ``b``.
    ``a`` left out is the model's own value, as RocketPy takes a standard
    deviation alone."""

    kind: Distribution
    a: Optional[float] = None
    b: float

    @model_validator(mode="after")
    def _numbers_the_distribution_takes(self):
        a, b = self.a, self.b
        if self.kind in ("normal", "gumbel", "laplace", "logistic") and b < 0:
            raise ValueError(
                f"The scale of a {self.kind} distribution (b) cannot be "
                "below zero."
            )
        if self.kind in ("gamma", "wald"):
            if b <= 0 or (a is not None and a <= 0):
                raise ValueError(
                    f"Both numbers of a {self.kind} distribution must be "
                    "greater than zero."
                )
        if self.kind == "binomial":
            if a is not None and (a < 0 or a != int(a)):
                raise ValueError(
                    "The trials of a binomial distribution (a) must be a "
                    "whole number, zero or more."
                )
            if not 0 <= b <= 1:
                raise ValueError(
                    "The probability of a binomial distribution (b) must be "
                    "from 0 to 1."
                )
        return self


class ListDraw(SpecModel):
    """One of the values, each as likely as the others, picked for each
    flight."""

    kind: Literal["list"] = "list"
    values: list[Union[float, str]] = Field(min_length=1)


class CustomDraw(SpecModel):
    """A sampler written in Python, as RocketPy's ``CustomSampler``: the code
    defines ``sample(n_samples)``, returning a list of that many values, and
    ``reset_seed(seed)``. It runs only in the desktop sidecar."""

    kind: Literal["custom"] = "custom"
    code: str


Draw = Annotated[
    Union[DistributionDraw, ListDraw, CustomDraw],
    Field(discriminator="kind"),
]


class VariedOf(SpecModel):
    """What is varied: RocketPy's argument of the object of ``stage``, or of
    the rocket's part ``part``."""

    stage: Stage
    part: Optional[Id] = None
    argument: str = Field(min_length=1)


class Varied(SpecModel):
    """A parameter varied in every flight."""

    id: Id
    of: VariedOf
    draw: Draw


class StopAfter(SpecModel):
    """Stop after a number of flights."""

    kind: Literal["count"] = "count"
    flights: int = Field(ge=1, le=100_000)


class StopWhenSettled(SpecModel):
    """Add flights in batches until the confidence interval of the mean of
    ``result`` is no wider than ``tolerance`` (in the result's unit), as
    RocketPy's ``simulate_convergence`` does, or until ``at_most`` flights
    have been flown in all."""

    kind: Literal["settled"] = "settled"
    result: str
    tolerance: float = Field(gt=0)
    confidence: float = Field(0.95, gt=0, lt=1)
    batch: int = Field(50, ge=2, le=100_000)
    at_most: int = Field(1000, ge=2, le=100_000)


Stop = Annotated[
    Union[StopAfter, StopWhenSettled], Field(discriminator="kind")
]


class RunSettings(SpecModel):
    """How the study is run."""

    stop: Stop = Field(default_factory=lambda: StopAfter(flights=100))
    # Start again, or add to the flights kept (the request's ``kept``).
    keep: Literal["new", "add"] = "new"
    parallel: bool = False
    # Worker processes when parallel; left out, one per processor.
    workers: Optional[int] = Field(None, ge=1, le=256)
    # The same seed draws the same values again. Left out, one is chosen
    # and given back with the result.
    seed: Optional[int] = Field(None, ge=0, lt=2**63)
    # The name RocketPy gives its three files (``<name>.inputs.txt``, ...).
    file_name: str = "monte_carlo"

    @field_validator("file_name")
    @classmethod
    def _a_plain_file_name(cls, value: str) -> str:
        if not _FILE_NAME.match(value):
            raise ValueError(
                "The file name must be letters, digits, spaces, dots, "
                "dashes and underscores, without folders."
            )
        return value


class ComputedResult(SpecModel):
    """A value worked out from each flight in Python, RocketPy's
    ``data_collector``: the code defines ``value(flight)``, given RocketPy's
    ``Flight``, returning a number. It runs only in the desktop sidecar."""

    name: str
    code: str

    @field_validator("name")
    @classmethod
    def _a_name_for_code(cls, value: str) -> str:
        if not value.isidentifier() or keyword.iskeyword(value):
            raise ValueError(
                f"'{value}' cannot name a result: use letters, digits and "
                "underscores, starting with a letter."
            )
        return value


class Study(SpecModel):
    """What is varied, what is recorded, and how the study is run."""

    varied: list[Varied] = Field(default_factory=list)
    # RocketPy's names of the results recorded for each flight. A list given
    # to RocketPy replaces its defaults, so the list is given in full.
    recorded: list[str] = Field(
        default_factory=lambda: list(ROCKETPY_DEFAULT_RECORDED)
    )
    computed: list[ComputedResult] = Field(default_factory=list)
    run: RunSettings = Field(default_factory=RunSettings)


class KeptFiles(SpecModel):
    """The text of RocketPy's three files of the flights kept, which a study
    whose ``keep`` is "add" continues from."""

    inputs: str
    outputs: str
    errors: str = ""


class StudyRequest(SpecModel):
    """A study of a flight case: the case, the study, and the flights kept
    from the last run, when adding to them."""

    case: FlightCase
    study: Study
    kept: Optional[KeptFiles] = None

    @model_validator(mode="after")
    def _kept_when_adding(self):
        if self.study.run.keep == "add" and self.kept is None:
            raise ValueError(
                "Adding to the flights kept needs the text of their three "
                "files (kept)."
            )
        return self


def study_has_code(study: Study) -> bool:
    """Whether the study carries Python written by the user: a custom
    sampler or a computed result."""
    return bool(study.computed) or any(
        isinstance(varied.draw, CustomDraw) for varied in study.varied
    )
