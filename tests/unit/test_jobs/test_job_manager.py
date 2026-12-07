"""Unit tests for the worker-process JobManager, driven by a fast dummy job."""

import asyncio
import time

import pytest

from engine.jobs import JobManager, JobStatus, spec_hash
from engine.jobs.runner import dummy_flight_job


def test_submit_progress_and_result():
    mgr = JobManager()
    view = mgr.submit(dummy_flight_job, kwargs={"steps": 4, "delay": 0.01})
    assert view.status in (JobStatus.QUEUED, JobStatus.RUNNING)

    final = mgr.wait(view.job_id, timeout=30)
    assert final.status is JobStatus.COMPLETED
    assert final.progress.fraction == pytest.approx(1.0)

    result = mgr.get_result(view.job_id)
    assert result == {"ok": True, "steps": 4, "apogee": 1234.5}


def test_subscribe_streams_events_to_terminal():
    mgr = JobManager()
    view = mgr.submit(dummy_flight_job, kwargs={"steps": 5, "delay": 0.01})

    async def collect():
        events = []
        async for v in mgr.subscribe(view.job_id):
            events.append(v)
        return events

    events = asyncio.run(collect())
    assert events, "expected at least one streamed event"
    assert events[-1].status is JobStatus.COMPLETED
    assert any(e.status is JobStatus.RUNNING for e in events)
    # progress is monotonically non-decreasing
    fractions = [e.progress.fraction for e in events]
    assert fractions == sorted(fractions)


def test_spec_hash_result_cache():
    mgr = JobManager()
    key = spec_hash({"rocket": "abc", "rail_length": 5})

    first = mgr.submit(
        dummy_flight_job, kwargs={"steps": 3, "delay": 0.01}, hash_key=key
    )
    done = mgr.wait(first.job_id, timeout=30)
    assert done.status is JobStatus.COMPLETED
    assert done.cached is False

    # Same hash -> served straight from cache, no new process, same result.
    second = mgr.submit(
        dummy_flight_job, kwargs={"steps": 999, "delay": 5}, hash_key=key
    )
    assert second.status is JobStatus.COMPLETED
    assert second.cached is True
    assert mgr.get_result(second.job_id) == mgr.get_result(first.job_id)


def test_cancel_running_job():
    mgr = JobManager()
    view = mgr.submit(dummy_flight_job, kwargs={"steps": 200, "delay": 0.05})
    time.sleep(0.3)  # let the worker start and report some progress
    cancelled = mgr.cancel(view.job_id)
    assert cancelled is not None

    final = mgr.wait(view.job_id, timeout=30)
    assert final.status is JobStatus.CANCELLED
    assert mgr.get_result(view.job_id) is None


def test_failed_job_surfaces_error():
    mgr = JobManager()
    view = mgr.submit(
        dummy_flight_job, kwargs={"steps": 2, "delay": 0.01, "fail": True}
    )
    final = mgr.wait(view.job_id, timeout=30)
    assert final.status is JobStatus.FAILED
    assert final.error and "dummy job asked to fail" in final.error


def _study(flights: int, **run) -> dict:
    """A Monte Carlo study of the Calisto, flown to its apogee only."""
    import copy

    from tests.unit.test_specs.calisto import CALISTO_CASE

    case = copy.deepcopy(CALISTO_CASE)
    case["flight"]["terminate_on_apogee"] = True
    return {
        "case": case,
        "study": {
            "varied": [
                {
                    "id": "mass",
                    "of": {"stage": "rocket", "argument": "mass"},
                    "draw": {"kind": "normal", "b": 0.5},
                }
            ],
            "recorded": ["apogee"],
            "run": {
                "stop": {"kind": "count", "flights": flights},
                "seed": 3,
                **run,
            },
        },
    }


def test_a_study_reports_its_flights():
    from engine.jobs.runner import run_monte_carlo_study

    mgr = JobManager()
    view = mgr.submit(
        run_monte_carlo_study, args=(_study(2),), stoppable=True
    )
    final = mgr.wait(view.job_id, timeout=120)
    assert final.status is JobStatus.COMPLETED
    assert (final.progress.done, final.progress.total) == (2, 2)
    assert final.progress.failed == 0
    assert mgr.get_result(view.job_id)["status"] == "done"


def test_a_stopped_study_completes_with_what_it_flew():
    """Its cancel asks it to stop: the job completes, its result holds the
    flights flown, and it is not cached."""
    from engine.jobs.runner import run_monte_carlo_study

    mgr = JobManager()
    for parallel in (False, True):
        key = spec_hash({"study": parallel})
        view = mgr.submit(
            run_monte_carlo_study,
            args=(_study(200, parallel=parallel, workers=2),),
            hash_key=key,
            stoppable=True,
        )
        deadline = time.monotonic() + 120
        while (mgr.get(view.job_id).progress.done or 0) < 1:
            assert time.monotonic() < deadline
            time.sleep(0.1)
        mgr.cancel(view.job_id)
        final = mgr.wait(view.job_id, timeout=120)
        assert final.status is JobStatus.COMPLETED
        result = mgr.get_result(view.job_id)
        assert result["status"] == "stopped"
        assert 1 <= result["flights"] < 200
        again = mgr.submit(run_monte_carlo_study, args=({},), hash_key=key)
        assert again.cached is False
        mgr.cancel(again.job_id)
