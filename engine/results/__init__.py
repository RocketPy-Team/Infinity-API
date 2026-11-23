"""What a solved flight case returns (DECISIONS.md 12.7, 14.6): the Summary
of every single number, and every output as a named, decimated curve."""

from engine.results.outputs import (
    OutputGroup,
    OutputInfo,
    get_output,
    list_outputs,
)
from engine.results.summary import CaseSummary, EventState, summarize

__all__ = [
    "CaseSummary",
    "EventState",
    "OutputGroup",
    "OutputInfo",
    "get_output",
    "list_outputs",
    "summarize",
]
