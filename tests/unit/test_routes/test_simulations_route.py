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
    fake.get_result.return_value = {
        "summary": {"apogee": 100.0, "flight_time": 60.0},
        "trajectory": {"t": [0.0, 1.0], "z": [0.0, 100.0]},
        "curves": [],
    }
    _override_jobs(fake)
    resp = client.get("/simulations/j1/result")
    assert resp.status_code == 200
    body = resp.json()
    assert body["summary"]["apogee"] == 100.0
    assert body["trajectory"]["z"] == [0.0, 100.0]


def test_submit_stateless_simulation_queues_job():
    from tests.unit.flight_spec import MINIMAL_FLIGHT_SPEC

    fake = MagicMock()
    fake.submit.return_value = JobView(job_id="s1", status=JobStatus.QUEUED)
    _override_jobs(fake)
    resp = client.post("/simulations", json=MINIMAL_FLIGHT_SPEC)
    assert resp.status_code == 202
    assert resp.json()["job_id"] == "s1"
    fake.submit.assert_called_once()


def test_stateless_simulation_end_to_end():
    """Real 6-DOF flight through the stateless endpoint + job manager + WS."""
    from tests.unit.flight_spec import MINIMAL_FLIGHT_SPEC

    resp = client.post("/simulations", json=MINIMAL_FLIGHT_SPEC)
    assert resp.status_code == 202
    job_id = resp.json()["job_id"]

    # stream to completion over the websocket
    with client.websocket_connect(f"/simulations/{job_id}/ws") as ws:
        for _ in range(200):
            data = ws.receive_json()
            if data["status"] in ("completed", "failed", "cancelled"):
                break
    assert data["status"] == "completed"

    result = client.get(f"/simulations/{job_id}/result")
    assert result.status_code == 200
    body = result.json()
    assert body["summary"]["apogee"] > 1000
    assert body["trajectory"]["n_points"] > 0
    curve_names = {c["name"] for c in body["curves"]}
    # The result bundles the FULL curve catalog (not just the 4 starters) so
    # the client's attribute browser has everything without re-simulating.
    assert "altitude" in curve_names
    assert {"speed", "acceleration", "mach_number"} <= curve_names
    assert len(curve_names) >= 8
    # attitude quaternion is included for playback and is normalized
    att = body["attitude"]
    assert att["n_points"] > 0
    norm = (
        att["e0"][0] ** 2
        + att["e1"][0] ** 2
        + att["e2"][0] ** 2
        + att["e3"][0] ** 2
    )
    assert abs(norm - 1.0) < 1e-3


def test_submit_monte_carlo_queues_job():
    from tests.unit.flight_spec import MINIMAL_FLIGHT_SPEC

    fake = MagicMock()
    fake.submit.return_value = JobView(job_id="mc1", status=JobStatus.QUEUED)
    _override_jobs(fake)
    resp = client.post(
        "/monte-carlo",
        json={"flight": MINIMAL_FLIGHT_SPEC, "config": {"iterations": 8}},
    )
    assert resp.status_code == 202
    assert resp.json()["job_id"] == "mc1"
    fake.submit.assert_called_once()


def test_monte_carlo_result_conflict_when_not_completed():
    fake = MagicMock()
    fake.get.return_value = JobView(job_id="mc1", status=JobStatus.RUNNING)
    _override_jobs(fake)
    resp = client.get("/monte-carlo/mc1/result")
    assert resp.status_code == 409


def test_monte_carlo_result_not_found():
    fake = MagicMock()
    fake.get.return_value = None
    _override_jobs(fake)
    assert client.get("/monte-carlo/nope/result").status_code == 404


def test_monte_carlo_end_to_end():
    """Real dispersion study through the stateless endpoint + job + WS."""
    from tests.unit.flight_spec import MINIMAL_FLIGHT_SPEC

    resp = client.post(
        "/monte-carlo",
        json={
            "flight": MINIMAL_FLIGHT_SPEC,
            "config": {"iterations": 4, "seed": 1},
        },
    )
    assert resp.status_code == 202
    job_id = resp.json()["job_id"]

    with client.websocket_connect(f"/simulations/{job_id}/ws") as ws:
        for _ in range(400):
            data = ws.receive_json()
            if data["status"] in ("completed", "failed", "cancelled"):
                break
    assert data["status"] == "completed"

    result = client.get(f"/monte-carlo/{job_id}/result")
    assert result.status_code == 200
    body = result.json()
    assert body["iterations"] == 4
    assert body["completed"] + body["failed"] == 4
    assert body["seed"] == 1
    # Sample arrays are parallel and as long as the completed count.
    apogee = next(s for s in body["outputs"] if s["name"] == "apogee")
    assert len(apogee["values"]) == body["completed"]
    assert all(isinstance(v, (int, float)) for v in apogee["values"])
    # Stats cover every output; sensitivity has a row per (input, target).
    assert {s["name"] for s in body["stats"]} == {
        "apogee",
        "x_impact",
        "y_impact",
        "landing_distance",
        "max_speed",
        "flight_time",
    }
    assert len(body["sensitivity"]) == 4 * 2
    if body["completed"] >= 3:
        assert body["landing_ellipse"] is not None
        assert len(body["landing_ellipse"]["rings"]) == 3
    # Row-shaped per-iteration records cover EVERY draw, failures included.
    samples = body["samples"]
    assert [r["index"] for r in samples] == list(range(4))
    assert sum(r["status"] == "ok" for r in samples) == body["completed"]
    for rec in samples:
        assert set(rec["inputs"]) == {
            "inclination",
            "heading",
            "mass",
            "drag_mult",
        }
        if rec["status"] == "ok":
            assert set(rec["outputs"]) == {s["name"] for s in body["outputs"]}
        else:
            assert rec["outputs"] == {} and rec["error"]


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
