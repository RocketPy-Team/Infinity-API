"""In-process tests of the Monte Carlo runner's per-iteration records.

``run_monte_carlo_dispersion`` is a plain function — calling it directly (no
worker process) with a stubbed FlightService exercises the record-keeping,
seed materialization, and both failure branches fast, without RocketPy.
"""

from types import SimpleNamespace

import numpy as np
import pytest

from engine.jobs.runner import run_monte_carlo_dispersion
from engine.services import montecarlo as mc
from engine.services.flight import FlightService
from tests.unit.flight_spec import MINIMAL_FLIGHT_SPEC


def _summary(**over):
    base = dict(
        apogee=1000.0,
        x_impact=30.0,
        y_impact=40.0,
        max_speed=250.0,
        flight_time=90.0,
    )
    base.update(over)
    return SimpleNamespace(**base)


def _noop_report(*args, **kwargs):
    pass


def _stub_flights(monkeypatch, summaries):
    """Each call to get_flight_summary pops the next entry; callables raise."""
    queue = list(summaries)

    class _Stub:
        def get_flight_summary(self):
            item = queue.pop(0)
            if isinstance(item, Exception):
                raise item
            return item

    monkeypatch.setattr(
        FlightService,
        "from_flight_model",
        classmethod(lambda cls, model: _Stub()),
    )


def test_success_records_and_materialized_seed(monkeypatch):
    _stub_flights(monkeypatch, [_summary(), _summary(), _summary()])
    result = run_monte_carlo_dispersion(
        MINIMAL_FLIGHT_SPEC, {"iterations": 3}, report=_noop_report
    )
    # A None seed is materialized into a concrete, reportable value.
    assert isinstance(result["seed"], int)
    assert result["completed"] == 3 and result["failed"] == 0

    samples = result["samples"]
    assert [r["index"] for r in samples] == [0, 1, 2]
    assert all(r["status"] == "ok" for r in samples)
    for rec in samples:
        assert set(rec["inputs"]) == set(mc.INPUT_KEYS)
        assert set(rec["outputs"]) == set(mc.OUTPUT_KEYS)
        assert rec["outputs"]["landing_distance"] == pytest.approx(
            np.hypot(rec["outputs"]["x_impact"], rec["outputs"]["y_impact"])
        )
    # Columnar series stay parallel to the completed count.
    apogee = next(s for s in result["outputs"] if s["name"] == "apogee")
    assert len(apogee["values"]) == 3


def test_failure_branches_recorded(monkeypatch):
    _stub_flights(
        monkeypatch,
        [
            _summary(),
            RuntimeError("boom"),
            _summary(apogee=None),
        ],
    )
    result = run_monte_carlo_dispersion(
        MINIMAL_FLIGHT_SPEC, {"iterations": 3, "seed": 42}, report=_noop_report
    )
    assert result["seed"] == 42
    assert result["completed"] == 1 and result["failed"] == 2

    ok, exc, missing = result["samples"]
    assert ok["status"] == "ok"
    assert exc["status"] == "failed"
    assert "RuntimeError: boom" in exc["error"]
    assert missing["status"] == "failed"
    assert (
        "missing outputs" in missing["error"] and "apogee" in missing["error"]
    )
    # Failed draws still carry their realized inputs, never outputs.
    for rec in (exc, missing):
        assert set(rec["inputs"]) == set(mc.INPUT_KEYS)
        assert rec["outputs"] == {}
    # Series columns exclude the failures.
    apogee = next(s for s in result["outputs"] if s["name"] == "apogee")
    assert len(apogee["values"]) == 1
