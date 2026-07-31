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
