"""Route + WebSocket tests for the async simulation-job flow."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from engine.jobs import JobProgress, JobStatus, JobView
from engine.jobs.runner import dummy_flight_job
from src.dependencies import get_flight_controller, get_job_manager

from src import app
from src.api import rest_app

client = TestClient(app)


@pytest.fixture(autouse=True)
def _clear_overrides():
    yield
    # The routes live on the mounted rest_app, so overrides must go there.
    rest_app.dependency_overrides.clear()


def _override_jobs(fake):
    rest_app.dependency_overrides[get_job_manager] = lambda: fake


def test_submit_flight_simulation_queues_job():
    with patch("src.dependencies.FlightController") as mock_cls:
        controller = AsyncMock()
        retrieved = MagicMock()
        retrieved.flight.model_dump.return_value = {"rail_length": 5}
        controller.get_flight_by_id = AsyncMock(return_value=retrieved)
        mock_cls.return_value = controller
        get_flight_controller.cache_clear()

        fake = MagicMock()
        fake.submit.return_value = JobView(
            job_id="j1", status=JobStatus.QUEUED
        )
        _override_jobs(fake)

        resp = client.post("/flights/f1/simulations")
        assert resp.status_code == 202
        body = resp.json()
        assert body["job_id"] == "j1"
        assert body["status"] == "queued"
        fake.submit.assert_called_once()
        get_flight_controller.cache_clear()


def test_submit_flight_simulation_cache_hit():
    with patch("src.dependencies.FlightController") as mock_cls:
        controller = AsyncMock()
        retrieved = MagicMock()
        retrieved.flight.model_dump.return_value = {"rail_length": 5}
        controller.get_flight_by_id = AsyncMock(return_value=retrieved)
        mock_cls.return_value = controller
        get_flight_controller.cache_clear()

        fake = MagicMock()
        fake.submit.return_value = JobView(
            job_id="j2", status=JobStatus.COMPLETED, cached=True
        )
        _override_jobs(fake)

        resp = client.post("/flights/f1/simulations")
        assert resp.status_code == 202
        assert resp.json()["cached"] is True
        get_flight_controller.cache_clear()


def test_get_simulation_status_found():
    fake = MagicMock()
    fake.get.return_value = JobView(
        job_id="j1",
        status=JobStatus.RUNNING,
        progress=JobProgress(fraction=0.5, stage="integrating"),
    )
    _override_jobs(fake)
    resp = client.get("/simulations/j1")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "running"
    assert body["progress"]["fraction"] == 0.5


def test_get_simulation_status_not_found():
    fake = MagicMock()
    fake.get.return_value = None
    _override_jobs(fake)
    assert client.get("/simulations/nope").status_code == 404


def test_cancel_simulation():
    fake = MagicMock()
    fake.cancel.return_value = JobView(job_id="j1", status=JobStatus.CANCELLED)
    _override_jobs(fake)
    resp = client.post("/simulations/j1/cancel")
    assert resp.status_code == 200
    assert resp.json()["status"] == "cancelled"


def test_cancel_simulation_not_found():
    fake = MagicMock()
    fake.cancel.return_value = None
    _override_jobs(fake)
    assert client.post("/simulations/nope/cancel").status_code == 404


def test_result_conflict_when_not_completed():
    fake = MagicMock()
    fake.get.return_value = JobView(job_id="j1", status=JobStatus.RUNNING)
    _override_jobs(fake)
    resp = client.get("/simulations/j1/result")
    assert resp.status_code == 409


def test_result_returns_payload_when_completed():
    fake = MagicMock()
    fake.get.return_value = JobView(job_id="j1", status=JobStatus.COMPLETED)
    fake.get_result.return_value = {"apogee": 100.0, "flight_time": 60.0}
    _override_jobs(fake)
    resp = client.get("/simulations/j1/result")
    assert resp.status_code == 200
    body = resp.json()
    assert body["apogee"] == 100.0
    assert body["flight_time"] == 60.0


def test_websocket_streams_progress_to_completion():
    # Use the real singleton manager (the WS route reads it directly) and
    # drive it with the fast dummy job for a genuine end-to-end stream.
    mgr = get_job_manager()
    view = mgr.submit(dummy_flight_job, kwargs={"steps": 3, "delay": 0.01})
    with client.websocket_connect(f"/simulations/{view.job_id}/ws") as ws:
        statuses = []
        for _ in range(50):
            data = ws.receive_json()
            statuses.append(data["status"])
            if data["status"] in ("completed", "failed", "cancelled"):
                break
    assert statuses[-1] == "completed"


def test_websocket_unknown_job():
    with client.websocket_connect("/simulations/does-not-exist/ws") as ws:
        data = ws.receive_json()
        assert "error" in data
