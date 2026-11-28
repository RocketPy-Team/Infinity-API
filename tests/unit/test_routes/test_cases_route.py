"""The flight case routes: checked, queued, and its result fetched."""

import copy
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from engine.jobs import JobStatus, JobView
from engine.jobs.runner import run_flight_case
from src import app
from src.api import rest_app
from src.dependencies import get_job_manager
from tests.unit.test_specs.calisto import CALISTO_CASE

client = TestClient(app)


@pytest.fixture(autouse=True)
def _clear_overrides():
    yield
    rest_app.dependency_overrides.clear()


@pytest.fixture
def sidecar(monkeypatch):
    monkeypatch.setenv("SIDECAR_MODE", "1")


def _override_jobs(fake):
    rest_app.dependency_overrides[get_job_manager] = lambda: fake


def _with_event(code="def callback(context):\n    pass\n"):
    case = copy.deepcopy(CALISTO_CASE)
    case["flight"]["events"] = [{"id": "ev-1", "name": "Marker", "code": code}]
    return case


def _report(*_):
    return None


# ---- check ----


def test_check_a_good_case_has_no_problems_and_names_its_parts():
    resp = client.post("/cases/check", json=CALISTO_CASE)
    assert resp.status_code == 200
    body = resp.json()
    assert body["problems"] == []
    names = {part["id"]: part["code_name"] for part in body["parts"]}
    assert names["nose"] == "nose_cone"
    assert names["rail-buttons"] == "rail_buttons"
    assert body["events"] == []


def test_check_a_case_whose_thrust_is_an_expression():
    """Built as a flight builds it, without solving the flight: the empty
    points beside the expression are not used."""
    case = copy.deepcopy(CALISTO_CASE)
    case["motor"]["thrust_source"] = []
    case["motor"]["thrust_from"] = {
        "kind": "expression",
        "text": "2200 if t < 3.5 else 2200 * (3.9 - t) / 0.4",
    }
    resp = client.post("/cases/check", json=case)
    assert resp.status_code == 200
    assert resp.json()["problems"] == []


def test_check_places_a_thrust_expression_that_cannot_be_flown():
    case = copy.deepcopy(CALISTO_CASE)
    case["motor"]["thrust_source"] = []
    case["motor"]["thrust_from"] = {"kind": "expression", "text": "1 / t"}
    resp = client.post("/cases/check", json=case)
    assert resp.status_code == 200
    (found,) = resp.json()["problems"]
    assert (found["stage"], found["field"]) == ("motor", "thrust_from.text")
    assert found["message"] == (
        "The thrust expression has no value at t = 0 s: division by zero."
    )


def test_check_places_a_bad_thrust_expression_on_its_text():
    case = copy.deepcopy(CALISTO_CASE)
    case["motor"]["thrust_from"] = {"kind": "expression", "text": "2 t"}
    resp = client.post("/cases/check", json=case)
    assert resp.status_code == 422
    (found,) = resp.json()["problems"]
    assert (found["stage"], found["field"]) == ("motor", "thrust_from.text")
    assert found["message"].startswith(
        "The thrust expression cannot be read at character 3"
    )


def test_check_places_a_problem_found_while_building():
    case = copy.deepcopy(CALISTO_CASE)
    case["environment"]["atmosphere"] = {"kind": "forecast", "model": "GFS"}
    resp = client.post("/cases/check", json=case)
    assert resp.status_code == 200
    (found,) = resp.json()["problems"]
    assert (found["stage"], found["field"]) == ("environment", "atmosphere")
    assert found["severity"] == "error"


def test_a_case_that_does_not_validate_is_refused_with_placed_problems():
    case = copy.deepcopy(CALISTO_CASE)
    case["rocket"]["parts"][1]["span"] = -1
    resp = client.post("/cases/check", json=case)
    assert resp.status_code == 422
    body = resp.json()
    assert "detail" not in body
    (found,) = body["problems"]
    assert (found["stage"], found["part"], found["field"]) == (
        "rocket",
        "fins",
        "span",
    )


def test_check_refuses_code_outside_the_sidecar(monkeypatch):
    monkeypatch.delenv("SIDECAR_MODE", raising=False)
    resp = client.post("/cases/check", json=_with_event())
    assert resp.status_code == 200
    (found,) = resp.json()["problems"]
    assert "does not run" in found["message"]


def test_check_reports_code_names_of_events(sidecar):
    resp = client.post("/cases/check", json=_with_event())
    body = resp.json()
    assert body["problems"] == []
    assert body["events"] == [{"id": "ev-1", "code_name": "marker"}]


# ---- submit ----


def test_submit_queues_a_job_keyed_by_the_case():
    fake = MagicMock()
    fake.submit.return_value = JobView(job_id="c1", status=JobStatus.QUEUED)
    _override_jobs(fake)
    resp = client.post("/cases/simulations", json=CALISTO_CASE)
    assert resp.status_code == 202
    assert resp.json()["job_id"] == "c1"
    (function,) = fake.submit.call_args.args
    assert function is run_flight_case
    assert fake.submit.call_args.kwargs["hash_key"]


def test_the_same_case_gives_the_same_key_and_a_changed_one_another():
    fake = MagicMock()
    fake.submit.return_value = JobView(job_id="c1", status=JobStatus.QUEUED)
    _override_jobs(fake)
    client.post("/cases/simulations", json=CALISTO_CASE)
    client.post("/cases/simulations", json=CALISTO_CASE)
    changed = copy.deepcopy(CALISTO_CASE)
    changed["flight"]["heading"] = 30
    client.post("/cases/simulations", json=changed)
    keys = [call.kwargs["hash_key"] for call in fake.submit.call_args_list]
    assert keys[0] == keys[1] != keys[2]


def test_submit_refuses_code_outside_the_sidecar(monkeypatch):
    monkeypatch.delenv("SIDECAR_MODE", raising=False)
    fake = MagicMock()
    _override_jobs(fake)
    resp = client.post("/cases/simulations", json=_with_event())
    assert resp.status_code == 422
    assert resp.json()["problems"][0]["stage"] == "rocket"
    fake.submit.assert_not_called()


def test_submit_refuses_a_case_that_does_not_validate():
    case = copy.deepcopy(CALISTO_CASE)
    del case["rocket"]["radius"]
    resp = client.post("/cases/simulations", json=case)
    assert resp.status_code == 422
    (found,) = resp.json()["problems"]
    assert (found["stage"], found["field"]) == ("rocket", "radius")


# ---- result ----


def test_result_of_an_unknown_job_is_404():
    fake = MagicMock()
    fake.get.return_value = None
    _override_jobs(fake)
    assert client.get("/cases/simulations/nope/result").status_code == 404


def test_result_of_a_running_job_is_409():
    fake = MagicMock()
    fake.get.return_value = JobView(job_id="c1", status=JobStatus.RUNNING)
    _override_jobs(fake)
    assert client.get("/cases/simulations/c1/result").status_code == 409


@pytest.fixture(scope="module")
def solved():
    """The Calisto solved by the job function itself, in this process."""
    return run_flight_case(copy.deepcopy(CALISTO_CASE), report=_report)


def test_the_job_solves_the_calisto(solved):
    assert solved["status"] == "solved" and solved["problems"] == []
    assert solved["solve_time"] > 0
    assert solved["engine"]["rocketpy"] != "unknown"
    keys = [event["key"] for event in solved["summary"]["events"]]
    assert keys == [
        "rail_departure",
        "burnout",
        "apogee",
        "parachute:Drogue",
        "parachute:Main",
        "impact",
    ]
    assert len(solved["outputs"]) == len(solved["curves"]) >= 90
    assert {o["name"] for o in solved["outputs"]} == {
        c["name"] for c in solved["curves"]
    }
    assert solved["trajectory"]["n_points"] > 10


def test_the_result_route_returns_the_solved_case(solved):
    fake = MagicMock()
    fake.get.return_value = JobView(job_id="c1", status=JobStatus.COMPLETED)
    fake.get_result.return_value = solved
    _override_jobs(fake)
    resp = client.get("/cases/simulations/c1/result")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "solved"
    apogee = next(
        event
        for event in body["summary"]["events"]
        if event["key"] == "apogee"
    )
    assert apogee["height_agl"] > 1000
    # Every event carries every quantity, with null where it does not apply
    assert "stability_margin" in body["summary"]["events"][-1]
    assert body["summary"]["events"][-1]["stability_margin"] is None


def test_a_case_that_fails_is_a_completed_job_with_its_problems(sidecar):
    case = _with_event("def callback(context):\n    return 1 / 0\n")
    case["flight"]["events"][0]["trigger"] = {"kind": "time", "time": 1.0}
    result = run_flight_case(case, report=_report)
    assert result["status"] == "failed" and result.get("summary") is None
    (found,) = result["problems"]
    assert (found["stage"], found["part"], found["field"]) == (
        "flight",
        "ev-1",
        "code",
    )
    assert "line 2" in found["message"]


def test_the_api_description_has_the_case_and_its_result():
    schema = rest_app.openapi()
    assert "/cases/check" in schema["paths"]
    assert "/cases/simulations" in schema["paths"]
    names = set(schema["components"]["schemas"])
    assert {"FlightCase", "FlightCaseResult", "CaseCheck", "CaseSummary"} <= (
        names
    )
