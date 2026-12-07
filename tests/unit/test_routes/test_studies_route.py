"""The Monte Carlo routes: what a case can vary, what a study can record, a
study queued, its result fetched, and a study read from its files."""

import copy
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from engine.builders.study import run_study
from engine.jobs import JobStatus, JobView
from engine.jobs.runner import run_monte_carlo_study
from engine.specs.study import StudyRequest
from src import app
from src.api import rest_app
from src.dependencies import get_job_manager
from tests.unit.test_specs.calisto import CALISTO_CASE

client = TestClient(app)

STUDY = {
    "varied": [
        {
            "id": "mass",
            "of": {"stage": "rocket", "argument": "mass"},
            "draw": {"kind": "normal", "b": 0.5},
        }
    ],
    "recorded": ["apogee", "x_impact"],
    "run": {"stop": {"kind": "count", "flights": 3}, "seed": 5},
}


def _body(study=None, case=None, **extra):
    return {
        "case": case or CALISTO_CASE,
        "study": copy.deepcopy(STUDY) if study is None else study,
        **extra,
    }


@pytest.fixture(autouse=True)
def _clear_overrides():
    yield
    rest_app.dependency_overrides.clear()


@pytest.fixture
def jobs():
    fake = MagicMock()
    fake.submit.return_value = JobView(job_id="m1", status=JobStatus.QUEUED)
    rest_app.dependency_overrides[get_job_manager] = lambda: fake
    return fake


# ---- what can be varied and recorded ----


def test_the_parameters_of_a_case():
    resp = client.post("/cases/monte-carlo/parameters", json=CALISTO_CASE)
    assert resp.status_code == 200
    body = resp.json()
    assert body["problems"] == []
    assert [o["stage"] for o in body["objects"]][:3] == [
        "environment",
        "motor",
        "rocket",
    ]
    rocket = body["objects"][2]
    mass = next(p for p in rocket["parameters"] if p["argument"] == "mass")
    assert mass == {
        "argument": "mass",
        "label": "Mass without motor",
        "unit": "kg",
        "value": 14.426,
        "draws": "number",
        "factor": False,
    }
    assert body["cannot"]
    assert sum(r["default"] for r in body["recordable"]) == 15


def test_the_parameters_of_a_case_that_does_not_validate():
    case = copy.deepcopy(CALISTO_CASE)
    del case["rocket"]["radius"]
    resp = client.post("/cases/monte-carlo/parameters", json=case)
    assert resp.status_code == 422
    (found,) = resp.json()["problems"]
    assert (found["stage"], found["field"]) == ("rocket", "radius")


def test_what_a_study_can_record():
    resp = client.get("/cases/monte-carlo/recordable")
    assert resp.status_code == 200
    results = {r["name"]: r for r in resp.json()["results"]}
    assert results["apogee"]["default"] and results["apogee"]["unit"] == "m"
    assert not results["max_speed"]["default"]
    assert results["initial_stability_margin"]["unit"] == "cal"


# ---- submitted ----


def test_submit_queues_a_stoppable_job_keyed_by_its_seed(jobs):
    resp = client.post("/cases/monte-carlo", json=_body())
    assert resp.status_code == 202
    assert resp.json()["job_id"] == "m1"
    (function, *_) = jobs.submit.call_args.args
    assert function is run_monte_carlo_study
    assert jobs.submit.call_args.kwargs["stoppable"] is True
    assert jobs.submit.call_args.kwargs["hash_key"]


def test_a_study_without_a_seed_is_not_cached(jobs):
    study = copy.deepcopy(STUDY)
    del study["run"]["seed"]
    client.post("/cases/monte-carlo", json=_body(study))
    assert jobs.submit.call_args.kwargs["hash_key"] is None


def test_submit_refuses_what_a_case_cannot_vary(jobs):
    study = copy.deepcopy(STUDY)
    study["varied"][0]["of"]["argument"] = "wings"
    resp = client.post("/cases/monte-carlo", json=_body(study))
    assert resp.status_code == 422
    (found,) = resp.json()["study_problems"]
    assert (found["varied"], found["field"]) == ("mass", "of.argument")
    jobs.submit.assert_not_called()


def test_a_draw_that_does_not_validate_is_placed_on_its_parameter(jobs):
    study = copy.deepcopy(STUDY)
    study["varied"][0]["draw"]["b"] = -1
    resp = client.post("/cases/monte-carlo", json=_body(study))
    assert resp.status_code == 422
    body = resp.json()
    assert body["problems"] == []
    (found,) = body["study_problems"]
    assert (found["varied"], found["field"]) == ("mass", "draw")
    assert "below zero" in found["message"]


def test_a_case_that_does_not_validate_is_refused_with_placed_problems(jobs):
    case = copy.deepcopy(CALISTO_CASE)
    del case["rocket"]["radius"]
    resp = client.post("/cases/monte-carlo", json=_body(case=case))
    assert resp.status_code == 422
    (found,) = resp.json()["problems"]
    assert (found["stage"], found["field"]) == ("rocket", "radius")


def test_adding_to_kept_flights_needs_their_files(jobs):
    study = copy.deepcopy(STUDY)
    study["run"]["keep"] = "add"
    resp = client.post("/cases/monte-carlo", json=_body(study))
    assert resp.status_code == 422
    (found,) = resp.json()["study_problems"]
    assert "kept" in found["message"]


def test_python_in_a_study_is_refused_outside_the_sidecar(monkeypatch, jobs):
    monkeypatch.delenv("SIDECAR_MODE", raising=False)
    study = copy.deepcopy(STUDY)
    study["computed"] = [
        {"name": "twice", "code": "def value(flight):\n    return 2\n"}
    ]
    resp = client.post("/cases/monte-carlo", json=_body(study))
    assert resp.status_code == 422
    assert "Python" in resp.json()["study_problems"][0]["message"]
    jobs.submit.assert_not_called()


# ---- the result ----


def test_result_of_an_unknown_job_is_404(jobs):
    jobs.get.return_value = None
    assert client.get("/cases/monte-carlo/nope/result").status_code == 404


def test_result_of_a_running_job_is_409(jobs):
    jobs.get.return_value = JobView(job_id="m1", status=JobStatus.RUNNING)
    assert client.get("/cases/monte-carlo/m1/result").status_code == 409


@pytest.fixture(scope="module")
def studied():
    request = StudyRequest.model_validate(_body())
    request.case.flight.terminate_on_apogee = True
    return run_study(request, report=lambda *_, **__: None)


def test_the_result_route_returns_the_study(jobs, studied):
    jobs.get.return_value = JobView(job_id="m1", status=JobStatus.COMPLETED)
    jobs.get_result.return_value = studied.model_dump(mode="json")
    resp = client.get("/cases/monte-carlo/m1/result")
    assert resp.status_code == 200
    body = resp.json()
    assert (body["status"], body["flights"], body["seed"]) == ("done", 3, 5)
    assert [it["index"] for it in body["iterations"]] == [0, 1, 2]
    assert set(body["landing"]) == {
        "index",
        "east",
        "north",
        "ellipses",
        "nothing_varied",
    }


def test_a_study_read_from_its_files(studied):
    case = copy.deepcopy(CALISTO_CASE)
    case["flight"]["terminate_on_apogee"] = True
    kept = studied.files.model_dump(exclude={"name"})
    resp = client.post(
        "/cases/monte-carlo/read", json=_body(case=case, kept=kept)
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["kept"] == 3 and body["flights"] == 3
    assert body["iterations"] == studied.model_dump(mode="json")["iterations"]


def test_reading_files_that_are_not_rocketpys_is_refused():
    kept = {"inputs": "not json\n", "outputs": "", "errors": ""}
    resp = client.post("/cases/monte-carlo/read", json=_body(kept=kept))
    assert resp.status_code == 422
    (found,) = resp.json()["study_problems"]
    assert found["field"] == "kept.inputs"


def test_reading_needs_the_files():
    resp = client.post("/cases/monte-carlo/read", json=_body())
    assert resp.status_code == 422
    assert resp.json()["study_problems"][0]["field"] == "kept"


def test_the_api_description_has_the_monte_carlo_routes():
    paths = rest_app.openapi()["paths"]
    for path in (
        "/cases/monte-carlo/parameters",
        "/cases/monte-carlo/recordable",
        "/cases/monte-carlo",
        "/cases/monte-carlo/{job_id}/result",
        "/cases/monte-carlo/read",
    ):
        assert path in paths


def test_the_desktop_sidecar_has_the_study_routes():
    """The sidecar builds an application of its own (sidecar/run_sidecar.py):
    a route added to the hosted one alone is not there for the desktop."""
    import os

    os.environ.setdefault("SIDECAR_MODE", "1")
    os.environ.setdefault(
        "MONGODB_CONNECTION_STRING", "mongodb://localhost:27017/unused"
    )
    from fastapi.testclient import TestClient

    from sidecar.run_sidecar import build_sidecar_app

    sidecar = TestClient(build_sidecar_app())
    resp = sidecar.get("/cases/monte-carlo/recordable")
    assert resp.status_code == 200
    assert any(r["name"] == "apogee" for r in resp.json()["results"])
    # A body that is not a case is refused, not unknown.
    for path in (
        "/cases/monte-carlo/parameters",
        "/cases/monte-carlo",
        "/cases/monte-carlo/read",
    ):
        assert sidecar.post(path, json={}).status_code == 422
