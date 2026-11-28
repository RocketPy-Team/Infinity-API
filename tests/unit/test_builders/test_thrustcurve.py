"""Motors from ThrustCurve.org, with the network replaced by a stub: no test
here reaches it. The catalogue is kept in a temporary directory."""

import base64
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import requests

import engine.builders.thrustcurve as thrustcurve
from engine.builders.thrustcurve import catalogue, download_motor
from engine.cache_dir import cache_dir
from tests.unit.test_builders.test_thrust_files import ENG, RSE

M1670 = {
    "motorId": "5f4294d20002310000000296",
    "manufacturer": "Cesaroni Technology",
    "manufacturerAbbrev": "Cesaroni",
    "designation": "6026M1670-P",
    "commonName": "M1670",
    "impulseClass": "M",
    "diameter": 75,
    "length": 757,
    "type": "reload",
    "avgThrustN": 1667.8,
    "maxThrustN": 2232.1,
    "totImpulseNs": 6041.7,
    "burnTimeS": 3.63,
    "totalWeightG": 5231,
    "propWeightG": 2130,
    "delays": "P",
    "dataFiles": 3,
    "availability": "regular",
    "propInfo": "Classic",
    "caseInfo": "Pro75-3G",
}


class _Answer:
    def __init__(self, body=None, status=200):
        self.body, self.status_code = body, status

    def json(self):
        if isinstance(self.body, Exception):
            raise self.body
        return self.body


class _Service:
    """Answers each GET with the next of ``answers`` (an exception is
    raised), and keeps what was asked."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.asked = []

    def __call__(self, url, params=None, timeout=None):
        self.asked.append((url.rsplit("/", 1)[-1], dict(params), timeout))
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("a test reached for the network")

    monkeypatch.setattr(thrustcurve.requests, "get", refuse)


@pytest.fixture(autouse=True)
def _cache(monkeypatch, tmp_path):
    monkeypatch.setenv("ROCKETPY_STUDIO_CACHE_DIR", str(tmp_path))
    thrustcurve.forget_catalogue()
    yield tmp_path
    thrustcurve.forget_catalogue()


def _serve(monkeypatch, *answers) -> _Service:
    service = _Service(*answers)
    monkeypatch.setattr(thrustcurve.requests, "get", service)
    return service


def _only_problem(found, field, severity="error"):
    (problem,) = found.problems
    assert (problem.stage, problem.field, problem.severity) == (
        "motor",
        field,
        severity,
    )
    return problem.message


# ---- the catalogue ----


def _all(*motors, matches=None):
    count = len(motors) if matches is None else matches
    return _Answer({"criteria": [], "matches": count, "results": list(motors)})


def _kept(tmp_path, days_old, motors=({"id": "kept"},), **changes):
    """A catalogue kept ``days_old`` days ago in the cache directory."""
    fetched = datetime.now(timezone.utc) - timedelta(days=days_old)
    data = {
        "version": 1,
        "fetched_at": fetched.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "motors": list(motors),
        **changes,
    }
    path = tmp_path / thrustcurve.CATALOGUE_FILE
    path.write_text(json.dumps(data), encoding="utf-8")
    return fetched


def _on_disk(tmp_path):
    path = tmp_path / thrustcurve.CATALOGUE_FILE
    return json.loads(path.read_text(encoding="utf-8"))


def test_a_motor_of_the_catalogue(monkeypatch):
    service = _serve(monkeypatch, _all(M1670))
    found = catalogue()
    assert found.problems == []
    (motor,) = found.motors
    assert motor.id == "5f4294d20002310000000296"
    assert motor.designation == "6026M1670-P"
    assert motor.common_name == "M1670"
    assert motor.manufacturer == "Cesaroni Technology"
    assert motor.manufacturer_abbreviation == "Cesaroni"
    assert motor.impulse_class == "M"
    assert motor.motor_type == "reload"
    assert motor.diameter == pytest.approx(0.075)
    assert motor.length == pytest.approx(0.757)
    assert motor.total_impulse == 6041.7
    assert motor.average_thrust == 1667.8
    assert motor.max_thrust == 2232.1
    assert motor.burn_time == 3.63
    assert motor.propellant_mass == pytest.approx(2.13)
    assert motor.total_mass == pytest.approx(5.231)
    assert motor.delays == "P"
    assert motor.data_files == 3
    assert motor.in_production is True
    assert motor.propellant == "Classic"
    assert motor.case == "Pro75-3G"
    ((path, params, timeout),) = service.asked
    assert path == "search.json"
    assert params == {"maxResults": thrustcurve.CATALOGUE_RESULTS}
    assert timeout == (10, 30)


@pytest.mark.parametrize(
    "availability, in_production",
    [("regular", True), ("occasional", True), ("OOP", False), (None, None)],
)
def test_whether_a_motor_is_made(monkeypatch, availability, in_production):
    _serve(monkeypatch, _all({**M1670, "availability": availability}))
    (motor,) = catalogue().motors
    assert motor.in_production is in_production


def test_values_the_service_does_not_give_are_left_empty(monkeypatch):
    _serve(monkeypatch, _all({"motorId": "x", "length": 0, "dataFiles": 0}))
    (motor,) = catalogue().motors
    assert motor.id == "x"
    assert motor.designation is None and motor.length is None
    assert motor.data_files == 0
    assert motor.in_production is None
    assert motor.propellant is None and motor.case is None


def test_motors_without_an_id_are_left_out(monkeypatch):
    no_file = {**M1670, "motorId": "empty", "dataFiles": 0}
    _serve(monkeypatch, _all(M1670, {"commonName": "A8"}, "x", no_file))
    found = catalogue()
    assert [m.id for m in found.motors] == [M1670["motorId"], "empty"]


def test_a_fetched_catalogue_is_kept(monkeypatch, tmp_path):
    _serve(monkeypatch, _all(M1670))
    before = datetime.now(timezone.utc).replace(microsecond=0)
    found = catalogue()
    assert found.message == "ThrustCurve.org catalogue fetched"
    fetched = datetime.fromisoformat(found.fetched_at)
    assert found.fetched_at.endswith("Z")
    assert before <= fetched <= datetime.now(timezone.utc)
    kept = _on_disk(tmp_path)
    assert kept["version"] == 1
    assert kept["fetched_at"] == found.fetched_at
    assert kept["motors"] == [m.model_dump() for m in found.motors]
    assert [p.name for p in tmp_path.iterdir()] == [
        "thrustcurve-catalogue.json"
    ]


def test_a_fresh_catalogue_is_not_asked_again(monkeypatch, tmp_path):
    fetched = _kept(tmp_path, days_old=6)
    found = catalogue()
    assert found.problems == []
    assert [m.id for m in found.motors] == ["kept"]
    assert found.fetched_at == fetched.strftime("%Y-%m-%dT%H:%M:%SZ")


def test_the_catalogue_is_kept_in_memory(monkeypatch, tmp_path):
    _serve(monkeypatch, _all(M1670))
    catalogue()
    # Not read again from the disk: what is there no longer counts.
    (tmp_path / thrustcurve.CATALOGUE_FILE).write_text("broken")
    assert [m.id for m in catalogue().motors] == [M1670["motorId"]]
    thrustcurve.forget_catalogue()
    _serve(monkeypatch, requests.ConnectionError("no"), requests.Timeout())
    assert catalogue().motors == []


def test_an_old_catalogue_is_fetched_again(monkeypatch, tmp_path):
    _kept(tmp_path, days_old=8)
    service = _serve(monkeypatch, _all(M1670))
    found = catalogue()
    assert found.problems == []
    assert [m.id for m in found.motors] == [M1670["motorId"]]
    assert len(service.asked) == 1
    assert [m["id"] for m in _on_disk(tmp_path)["motors"]] == [
        M1670["motorId"]
    ]


def test_an_old_catalogue_in_memory_is_fetched_again(monkeypatch, tmp_path):
    _serve(monkeypatch, _all({"motorId": "first"}))
    catalogue()
    later = datetime.now(timezone.utc) + timedelta(days=8)
    monkeypatch.setattr(thrustcurve, "_now", lambda: later)
    service = _serve(monkeypatch, _all({"motorId": "second"}))
    assert [m.id for m in catalogue().motors] == ["second"]
    assert len(service.asked) == 1


def test_a_refresh_asks_again(monkeypatch, tmp_path):
    _kept(tmp_path, days_old=0)
    service = _serve(monkeypatch, _all(M1670))
    found = catalogue(refresh=True)
    assert [m.id for m in found.motors] == [M1670["motorId"]]
    assert len(service.asked) == 1


@pytest.mark.parametrize("days_old", [1, 30])
def test_a_failure_shows_the_kept_catalogue(monkeypatch, tmp_path, days_old):
    fetched = _kept(tmp_path, days_old=days_old)
    failure = requests.ConnectionError("no route")
    _serve(monkeypatch, failure, failure)
    found = catalogue(refresh=True)
    assert [m.id for m in found.motors] == ["kept"]
    assert found.fetched_at == fetched.strftime("%Y-%m-%dT%H:%M:%SZ")
    message = _only_problem(found, "catalogue", "warning")
    months = thrustcurve._MONTHS
    date = f"{fetched.day} {months[fetched.month - 1]} {fetched.year}"
    assert message == (
        "Could not reach ThrustCurve.org: check the internet connection, "
        f"or try again later. The catalogue of {date} is shown instead."
    )
    # The kept one stays.
    assert _on_disk(tmp_path)["motors"] == [{"id": "kept"}]


def test_a_failure_with_nothing_kept(monkeypatch):
    failure = requests.Timeout("slow")
    service = _serve(monkeypatch, failure, failure)
    found = catalogue()
    assert found.motors == [] and found.fetched_at is None
    message = _only_problem(found, "catalogue")
    assert message == (
        "ThrustCurve.org did not answer the search for all motors within "
        "30 s: try again later. No copy of it is kept on this computer yet, "
        "so no motor can be shown."
    )
    assert len(service.asked) == 2


@pytest.mark.parametrize(
    "text",
    [
        "not JSON",
        "[1, 2]",
        json.dumps({"version": 2, "fetched_at": "2026-11-27T00:00:00Z"}),
        json.dumps({"version": 1, "fetched_at": "yesterday", "motors": []}),
        json.dumps({"version": 1, "fetched_at": "2026-11-27T00:00:00"}),
        json.dumps(
            {
                "version": 1,
                "fetched_at": "2026-11-27T00:00:00Z",
                "motors": [{"no": "id"}],
            }
        ),
    ],
)
def test_a_broken_kept_catalogue_counts_as_none(monkeypatch, tmp_path, text):
    (tmp_path / thrustcurve.CATALOGUE_FILE).write_text(text)
    _serve(monkeypatch, requests.ConnectionError(), requests.ConnectionError())
    found = catalogue()
    assert found.motors == []
    _only_problem(found, "catalogue")


def test_a_broken_kept_catalogue_is_replaced(monkeypatch, tmp_path):
    (tmp_path / thrustcurve.CATALOGUE_FILE).write_bytes(b"\xff\xfe")
    _serve(monkeypatch, _all(M1670))
    assert len(catalogue().motors) == 1
    assert _on_disk(tmp_path)["version"] == 1


def test_a_cache_that_cannot_be_written(monkeypatch, tmp_path):
    blocked = tmp_path / "file"
    blocked.write_text("not a directory")
    monkeypatch.setenv("ROCKETPY_STUDIO_CACHE_DIR", str(blocked / "cache"))
    _serve(monkeypatch, _all(M1670))
    found = catalogue()
    assert found.problems == []
    assert len(found.motors) == 1


def test_more_motors_than_asked_for_are_asked_again(monkeypatch):
    service = _serve(
        monkeypatch,
        _all(M1670, matches=3),
        _all(M1670, {"motorId": "b"}, {"motorId": "c"}),
    )
    found = catalogue()
    assert [m.id for m in found.motors] == [M1670["motorId"], "b", "c"]
    assert [p["maxResults"] for _, p, _ in service.asked] == [
        thrustcurve.CATALOGUE_RESULTS,
        3,
    ]


def test_an_empty_catalogue_is_not_kept(monkeypatch, tmp_path):
    _kept(tmp_path, days_old=8)
    _serve(monkeypatch, _all())
    found = catalogue()
    assert [m.id for m in found.motors] == ["kept"]
    message = _only_problem(found, "catalogue", "warning")
    assert message.startswith(
        "ThrustCurve.org gave no motor for the search for all motors"
    )


def test_a_retry_that_answers(monkeypatch):
    service = _serve(
        monkeypatch, requests.ConnectionError("refused"), _all(M1670)
    )
    assert len(catalogue().motors) == 1
    assert len(service.asked) == 2


def test_a_service_error_is_tried_once_more(monkeypatch):
    service = _serve(monkeypatch, _Answer(status=503), _Answer(status=502))
    message = _only_problem(catalogue(), "catalogue")
    assert "failed to answer the search for all motors (HTTP 502)" in message
    assert len(service.asked) == 2


def test_a_refused_request_is_not_tried_again(monkeypatch):
    service = _serve(monkeypatch, _Answer(status=400))
    message = _only_problem(catalogue(), "catalogue")
    assert "refused the search for all motors (HTTP 400)" in message
    assert len(service.asked) == 1


@pytest.mark.parametrize(
    "body", [ValueError("not JSON"), ["a list"], {"no": "results"}]
)
def test_an_answer_that_cannot_be_read(monkeypatch, body):
    _serve(monkeypatch, _Answer(body))
    message = _only_problem(catalogue(), "catalogue")
    assert "gave an answer to the search for all motors this app" in message


def test_an_error_the_service_gives(monkeypatch):
    _serve(monkeypatch, _Answer({"error": "Invalid search criteria."}))
    message = _only_problem(catalogue(), "catalogue")
    assert message.startswith(
        "ThrustCurve.org refused the search for all motors: Invalid search "
        "criteria. "
    )


# ---- the cache directory ----


def test_the_cache_directory_named_by_the_environment():
    environ = {"ROCKETPY_STUDIO_CACHE_DIR": "/data/cache"}
    for platform in ("linux", "darwin", "win32"):
        assert cache_dir(platform, environ) == Path("/data/cache")


@pytest.mark.parametrize(
    "platform, environ, expected",
    [
        ("linux", {}, "HOME/.cache/RocketPyStudio"),
        ("linux", {"XDG_CACHE_HOME": "/xdg"}, "/xdg/RocketPyStudio"),
        ("linux", {"XDG_CACHE_HOME": "rel"}, "HOME/.cache/RocketPyStudio"),
        ("darwin", {}, "HOME/Library/Caches/RocketPyStudio"),
        ("win32", {"LOCALAPPDATA": "/local"}, "/local/RocketPyStudio"),
        ("win32", {}, "HOME/AppData/Local/RocketPyStudio"),
    ],
)
def test_the_cache_directory_of_each_system(
    monkeypatch, tmp_path, platform, environ, expected
):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    found = cache_dir(platform, environ)
    assert found == Path(expected.replace("HOME", str(tmp_path)))


def test_the_cache_directory_of_this_process(monkeypatch, tmp_path):
    monkeypatch.setenv("ROCKETPY_STUDIO_CACHE_DIR", str(tmp_path / "here"))
    assert cache_dir() == tmp_path / "here"


# ---- download ----


def _file(fmt, text, source="cert"):
    return {
        "motorId": "m1",
        "format": fmt,
        "source": source,
        "data": base64.b64encode(text.encode()).decode(),
    }


def test_a_download_reads_the_rasp_file(monkeypatch):
    other = ENG.replace("RV\n", "RV\n0.005 99\n")
    service = _serve(
        monkeypatch,
        _Answer(
            {
                "results": [
                    _file("RockSim", RSE),
                    _file("RASP", other, source="user"),
                    _file("RASP", ENG, source="cert"),
                ]
            }
        ),
    )
    found = download_motor("m1")
    assert found.problems == []
    # The certified RASP file.
    assert found.thrust_source == [(0, 0), (0.01, 20), (0.5, 30), (1.0, 0)]
    assert found.header.designation == "F32"
    assert found.header.diameter == pytest.approx(0.024)
    assert found.thrust_from.model_dump() == {
        "kind": "thrustcurve",
        "id": "m1",
        "designation": "F32",
    }
    ((path, params, timeout),) = service.asked
    assert path == "download.json"
    assert params == {"motorIds": "m1", "data": "file"}
    assert timeout == 10


def test_a_download_with_only_a_rocksim_file(monkeypatch):
    _serve(monkeypatch, _Answer({"results": [_file("RockSim", RSE)]}))
    found = download_motor("m1")
    assert found.thrust_source == [(0, 0), (0.5, 30), (1.0, 0)]
    assert found.header.total_mass == pytest.approx(0.0695)


def test_a_download_with_no_file_this_app_reads(monkeypatch):
    _serve(monkeypatch, _Answer({"results": [_file("other", "x")]}))
    message = _only_problem(download_motor("m1"), "id")
    assert "has no thrust curve this app reads" in message


def test_a_download_that_cannot_be_decoded(monkeypatch):
    broken = {**_file("RASP", ENG), "data": "not base64!"}
    _serve(monkeypatch, _Answer({"results": [broken]}))
    message = _only_problem(download_motor("m1"), "id")
    assert "cannot be decoded" in message


def test_a_downloaded_file_that_cannot_be_read(monkeypatch):
    _serve(monkeypatch, _Answer({"results": [_file("RASP", "0.5 30\n")]}))
    found = download_motor("m1")
    message = _only_problem(found, "id")
    assert "has no RASP header line" in message
    assert found.thrust_source == [] and found.thrust_from is None


def test_a_download_not_reached(monkeypatch):
    failure = requests.Timeout("slow")
    service = _serve(monkeypatch, failure, failure)
    message = _only_problem(download_motor("m1"), "id")
    assert "did not answer the download within 10 s" in message
    assert len(service.asked) == 2
