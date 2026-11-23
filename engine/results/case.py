"""What solving, or checking, a flight case returns."""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field

from engine.results.outputs import OutputInfo
from engine.results.summary import CaseSummary
from engine.rocketpy_info import ROCKETPY_COMMIT, ROCKETPY_VERSION
from engine.specs.common import Id, Problem
from engine.views.interface import ApiBaseView
from engine.views.summary import AttitudeCurve, Curve, TrajectoryCurve


class EngineInfo(BaseModel):
    """The RocketPy that solved a case. A result is only the same for the same
    setup *and* the same RocketPy."""

    rocketpy: str = Field(description="RocketPy's version.")
    rocketpy_commit: Optional[str] = Field(
        description="Its commit, when it was installed from a repository."
    )


def engine_info() -> EngineInfo:
    return EngineInfo(
        rocketpy=ROCKETPY_VERSION, rocketpy_commit=ROCKETPY_COMMIT
    )


class CodeName(BaseModel):
    """The name a part of the rocket or a flight event goes by in code."""

    id: Id
    code_name: str


class CaseCheck(ApiBaseView):
    """A case built without being solved."""

    message: str = "Case checked"
    problems: list[Problem] = Field(default_factory=list)
    # The app shows these beside the code editor: it does not work them out
    # itself, so there is one naming rule, RocketPy's.
    parts: list[CodeName] = Field(default_factory=list)
    events: list[CodeName] = Field(default_factory=list)


class FlightCaseResult(ApiBaseView):
    """Everything the app needs from one solved case.

    A case that could not be built or solved has ``status`` "failed" and its
    problems; the rest is empty. A solved one may carry warnings.
    """

    message: str = "Flight case solved"
    status: Literal["solved", "failed"] = "solved"
    problems: list[Problem] = Field(default_factory=list)
    engine: EngineInfo = Field(default_factory=engine_info)
    solve_time: Optional[float] = Field(
        default=None, description="Time the solve took, s."
    )
    summary: Optional[CaseSummary] = None
    trajectory: Optional[TrajectoryCurve] = None
    attitude: Optional[AttitudeCurve] = None
    # Every output, and each of them decimated. The worker that solved the
    # case is gone once it returns, so nothing can be asked of it later.
    outputs: list[OutputInfo] = Field(default_factory=list)
    curves: list[Curve] = Field(default_factory=list)
