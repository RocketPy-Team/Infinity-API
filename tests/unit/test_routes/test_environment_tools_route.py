"""The Environment page's routes: the profile drawn, a fetch queued and its
result, the elevation of a site. Nothing here reaches the network."""

from unittest.mock import MagicMock

import pytest
import rocketpy.environment.environment as rocketpy_environment
import rocketpy.environment.fetchers as rocketpy_fetchers
from fastapi.testclient import TestClient

from engine.jobs import JobStatus, JobView
from engine.jobs.runner import run_atmosphere_fetch
from src import app
from src.api import rest_app
from src.dependencies import get_job_manager
from tests.unit.test_builders.test_atmosphere_fetch import (
    SOUNDING_PAGE,
    SOUNDING_URL,
)

client = TestClient(app)

SPACEPORT = {"latitude": 32.99, "longitude": -106.97, "elevation": 1400.0}
SOUNDING = {
    **SPACEPORT,
    "atmosphere": {"kind": "sounding", "url": SOUNDING_URL},
}


@pytest.fixture(autouse=True)
def _clear_overrides():
    yield
    rest_app.dependency_overrides.clear()


def _override_jobs(fake):
    rest_app.dependency_overrides[get_job_manager] = lambda: fake


def _queued():
    fake = MagicMock()
    fake.submit.return_value = JobView(job_id="f1", status=JobStatus.QUEUED)
    _override_jobs(fake)
    return fake


# ---- profile ----


def test_the_profile_of_the_standard_atmosphere():
    resp = client.post(
        "/cases/environment/profile",
        json={"environment": SPACEPORT, "points": 4},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["problems"] == []
    assert len(body["heights"]) == len(body["pressure"]) == 4
    assert body["heights"][0] == 1400 and body["heights"][-1] == 80000
    assert body["wind_direction"] == [None] * 4
    assert body["pad"]["gravity"] == body["gravity"] > 9.7


def test_the_profile_of_an_atmosphere_not_fetched_has_its_problem():
    resp = client.post(
        "/cases/environment/profile", json={"environment": SOUNDING}
    )
    assert resp.status_code == 200
    body = resp.json()
    (found,) = body["problems"]
    assert found["field"] == "atmosphere"
    assert body["heights"] == [] and body["pad"] is None
    assert body["gravity"] > 9.7


@pytest.mark.parametrize(
    "body, field",
    [
        ({"environment": {**SPACEPORT, "latitude": 100}}, "latitude"),
        ({"environment": SPACEPORT, "points": 1}, "points"),
        ({"environment": SPACEPORT, "colour": "red"}, "colour"),
        # The environment as a whole: on the stage, on no field
        ({"points": 10}, None),
    ],
)
def test_a_body_that_does_not_validate_is_placed_on_the_environment(
    body, field
):
    resp = client.post("/cases/environment/profile", json=body)
    assert resp.status_code == 422
    (found,) = resp.json()["problems"]
    assert (found["stage"], found["field"]) == ("environment", field)


# ---- fetch ----


def test_a_fetch_is_queued_without_a_cache_key():
    fake = _queued()
    resp = client.post(
        "/cases/environment/fetch",
        json={"environment": SOUNDING},
    )
    assert resp.status_code == 202
    assert resp.json()["job_id"] == "f1"
    (function,) = fake.submit.call_args.args
    assert function is run_atmosphere_fetch
    # Fetching again must fetch again: never served from a cache
    assert fake.submit.call_args.kwargs.get("hash_key") is None
    (request,) = fake.submit.call_args.kwargs["args"]
    assert request["environment"]["atmosphere"]["url"] == SOUNDING_URL
    assert request["file"] is None


@pytest.mark.parametrize("kind", ["standard", "custom"])
def test_nothing_to_fetch_is_refused(kind):
    fake = _queued()
    resp = client.post(
        "/cases/environment/fetch",
        json={"environment": {**SPACEPORT, "atmosphere": {"kind": kind}}},
    )
    assert resp.status_code == 422
    (found,) = resp.json()["problems"]
    assert (found["stage"], found["field"]) == ("environment", "atmosphere")
    fake.submit.assert_not_called()


REANALYSIS = {
    **SPACEPORT,
    "date": "2026-11-26T09:00:00Z",
    "atmosphere": {
        "kind": "reanalysis",
        "file": {"name": "era5.nc"},
        "dictionary": "ECMWF",
    },
}


def test_a_file_on_disk_is_read_only_by_the_desktop(monkeypatch):
    monkeypatch.delenv("SIDECAR_MODE", raising=False)
    fake = _queued()
    resp = client.post(
        "/cases/environment/fetch",
        json={"environment": REANALYSIS, "file": "/data/era5.nc"},
    )
    assert resp.status_code == 422
    (found,) = resp.json()["problems"]
    assert (found["stage"], found["field"]) == ("environment", "file")
    fake.submit.assert_not_called()

    resp = client.post(
        "/cases/environment/fetch",
        json={
            "environment": REANALYSIS,
            "file": "https://example.org/thredds/dodsC/era5",
        },
    )
    assert resp.status_code == 202


def test_the_desktop_reads_a_file_on_disk(monkeypatch):
    monkeypatch.setenv("SIDECAR_MODE", "1")
    fake = _queued()
    resp = client.post(
        "/cases/environment/fetch",
        json={"environment": REANALYSIS, "file": "/data/era5.nc"},
    )
    assert resp.status_code == 202
    (request,) = fake.submit.call_args.kwargs["args"]
    assert request["file"] == "/data/era5.nc"


def test_the_result_of_an_unknown_fetch_is_404():
    fake = MagicMock()
    fake.get.return_value = None
    _override_jobs(fake)
    assert client.get("/cases/environment/fetch/x/result").status_code == 404


def test_the_result_of_a_running_fetch_is_409():
    fake = MagicMock()
    fake.get.return_value = JobView(job_id="f1", status=JobStatus.RUNNING)
    _override_jobs(fake)
    assert client.get("/cases/environment/fetch/f1/result").status_code == 409


def test_the_result_of_a_fetch_is_the_profile(monkeypatch):
    from types import SimpleNamespace

    monkeypatch.setattr(
        rocketpy_environment,
        "fetch_wyoming_sounding",
        lambda url: SimpleNamespace(text=SOUNDING_PAGE),
    )
    result = run_atmosphere_fetch(
        {"environment": SOUNDING}, report=lambda *a: None
    )
    fake = MagicMock()
    fake.get.return_value = JobView(job_id="f1", status=JobStatus.COMPLETED)
    fake.get_result.return_value = result
    _override_jobs(fake)
    resp = client.get("/cases/environment/fetch/f1/result")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "fetched"
    profile = body["profile"]
    assert len(profile["pressure"]) == 3
    assert profile["source"]["kind"] == "sounding"
    assert profile["source"]["url"] == SOUNDING_URL

    # What comes back is kept in the spec and flown
    flown = {
        **SOUNDING,
        "atmosphere": {**SOUNDING["atmosphere"], "resolved": profile},
    }
    resp = client.post(
        "/cases/environment/profile", json={"environment": flown}
    )
    body = resp.json()
    assert body["problems"] == []
    assert body["levels"]


# ---- elevation ----


def test_the_elevation_of_a_site(monkeypatch):
    monkeypatch.setattr(
        rocketpy_fetchers, "fetch_open_elevation", lambda lat, lon: 1401
    )
    resp = client.post(
        "/cases/environment/elevation",
        json={"latitude": 32.99, "longitude": -106.97},
    )
    assert resp.status_code == 200
    assert resp.json()["elevation"] == 1401
    assert resp.json()["problems"] == []


def test_an_elevation_not_found_is_a_problem(monkeypatch):
    def refuse(lat, lon):
        raise RuntimeError("Unable to reach Open-Elevation API servers.")

    monkeypatch.setattr(rocketpy_fetchers, "fetch_open_elevation", refuse)
    resp = client.post(
        "/cases/environment/elevation",
        json={"latitude": 32.99, "longitude": -106.97},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["elevation"] is None
    (found,) = body["problems"]
    assert (found["stage"], found["field"]) == ("environment", "elevation")


def test_an_elevation_out_of_range_is_placed():
    resp = client.post(
        "/cases/environment/elevation",
        json={"latitude": 95, "longitude": -106.97},
    )
    assert resp.status_code == 422
    (found,) = resp.json()["problems"]
    assert (found["stage"], found["field"]) == ("environment", "latitude")


def test_the_api_description_has_the_environment_tools():
    schema = rest_app.openapi()
    for path in (
        "/cases/environment/profile",
        "/cases/environment/fetch",
        "/cases/environment/fetch/{job_id}/result",
        "/cases/environment/elevation",
    ):
        assert path in schema["paths"]
    names = set(schema["components"]["schemas"])
    assert {
        "EnvironmentProfile",
        "AtmosphereFetched",
        "ElevationFound",
        "ProfileSource",
    } <= names
