"""The Rocket page's route: the profile of a rocket with its motor, and the
bodies and rockets it refuses. No rocket here is flown."""

import copy

import pytest
from fastapi.testclient import TestClient

from src import app
from src.api import rest_app
from tests.unit.test_builders.test_rocket import (
    BAD_FINS,
    DROGUE,
    FINS,
    NOSE,
    TAIL,
)
from tests.unit.test_specs.calisto import CALISTO_CASE

client = TestClient(app)

ROCKET = CALISTO_CASE["rocket"]
MOTOR = CALISTO_CASE["motor"]


def _rocket(*parts, **changes):
    return {**copy.deepcopy(ROCKET), "parts": list(parts), **changes}


def _post(rocket=None, motor=None, **body):
    return client.post(
        "/cases/rocket/profile",
        json={
            "rocket": copy.deepcopy(ROCKET) if rocket is None else rocket,
            "motor": copy.deepcopy(MOTOR) if motor is None else motor,
            **body,
        },
    )


def test_the_profile_of_the_calisto():
    resp = _post(points=9)
    assert resp.status_code == 200
    body = resp.json()
    assert body["message"] == "Rocket profile"
    assert body["problems"] == []
    assert set(body) >= {
        "figures",
        "curves",
        "aerodynamics",
        "surfaces",
        "drawing",
    }
    assert len(body["curves"]["time"]) == 9
    assert len(body["curves"]["static_margin"]) == 9
    assert len(body["aerodynamics"]["mach"]) == 9
    assert body["aerodynamics"]["mach"][-1] == 2.0
    figures = body["figures"]
    assert figures["static_margin_at_ignition"] == pytest.approx(
        2.13, abs=0.01
    )
    assert figures["length"] == pytest.approx(2.533)
    assert [s["id"] for s in body["surfaces"]] == ["nose", "fins", "tail"]
    assert body["drawing"]["nozzle_exit"] == -1.255


def test_the_profile_has_two_hundred_points_unless_asked():
    body = _post().json()
    assert len(body["curves"]["time"]) == 200
    assert len(body["aerodynamics"]["mach"]) == 200


def test_a_rocket_with_no_parts():
    resp = _post(_rocket())
    assert resp.status_code == 200
    body = resp.json()
    assert body["surfaces"] == []
    assert body["figures"]["center_of_pressure"] is None
    assert body["curves"]["static_margin"] is None
    (found,) = body["problems"]
    assert (found["stage"], found["severity"]) == ("rocket", "warning")
    assert found["message"].startswith("Nothing on the rocket makes lift")


def test_an_unstable_rocket_is_a_warning():
    resp = _post(_rocket(NOSE, FINS, TAIL, center_of_mass_without_motor=-1.2))
    assert resp.status_code == 200
    (found,) = resp.json()["problems"]
    assert (found["stage"], found["part"], found["severity"]) == (
        "rocket",
        None,
        "warning",
    )
    assert found["message"].startswith(
        "The rocket is unstable at ignition and at burnout"
    )


def test_a_warning_on_a_part():
    resp = _post(_rocket(NOSE, {**FINS, "position": 1.5}, TAIL))
    assert resp.status_code == 200
    ahead = [
        p for p in resp.json()["problems"] if p["part"] == "fins"
    ]  # the rocket is unstable too
    (found,) = ahead
    assert (found["field"], found["severity"]) == ("position", "warning")


def test_a_rocket_with_code_in_the_sidecar(monkeypatch):
    monkeypatch.setenv("SIDECAR_MODE", "1")
    drogue = {
        **DROGUE,
        "trigger": {
            "kind": "code",
            "code": "def trigger(context):\n    return False\n",
        },
    }
    resp = _post(_rocket(NOSE, FINS, TAIL, drogue))
    assert resp.status_code == 200
    assert resp.json()["problems"] == []


def test_code_is_refused_outside_the_sidecar(monkeypatch):
    monkeypatch.delenv("SIDECAR_MODE", raising=False)
    drogue = {
        **DROGUE,
        "trigger": {
            "kind": "code",
            "code": "def trigger(context):\n    return False\n",
        },
    }
    resp = _post(_rocket(NOSE, FINS, TAIL, drogue))
    assert resp.status_code == 422
    (found,) = resp.json()["problems"]
    assert (found["stage"], found["part"], found["field"]) == (
        "rocket",
        "drogue",
        "code",
    )


@pytest.mark.parametrize(
    "body, stage, part, field",
    [
        ({"points": 1}, "rocket", None, "points"),
        ({"points": 5000}, "rocket", None, "points"),
        ({"colour": "red"}, "rocket", None, "colour"),
        ({"motor": None}, "motor", None, None),
        ({"rocket": None}, "rocket", None, None),
        (
            {"motor": {**MOTOR, "nozzle_radius": 0}},
            "motor",
            None,
            "nozzle_radius",
        ),
        ({"rocket": _rocket(radius=-1.0)}, "rocket", None, "radius"),
        (
            {"rocket": _rocket(NOSE, {**FINS, "n": 2})},
            "rocket",
            "fins",
            "n",
        ),
    ],
    ids=[
        "too few points",
        "too many points",
        "an unknown field",
        "no motor",
        "no rocket",
        "a motor field",
        "a rocket field",
        "a part field",
    ],
)
def test_a_body_that_does_not_validate(body, stage, part, field):
    full = {"rocket": copy.deepcopy(ROCKET), "motor": copy.deepcopy(MOTOR)}
    full.update(body)
    full = {key: value for key, value in full.items() if value is not None}
    resp = client.post("/cases/rocket/profile", json=full)
    assert resp.status_code == 422
    (found,) = resp.json()["problems"]
    assert (found["stage"], found["part"], found["field"]) == (
        stage,
        part,
        field,
    )
    assert found["severity"] == "error"


def test_a_motor_that_cannot_be_built_is_refused():
    resp = _post(motor={**MOTOR, "grain_initial_inner_radius": 0.033})
    assert resp.status_code == 422
    (found,) = resp.json()["problems"]
    assert (found["stage"], found["part"], found["field"]) == (
        "motor",
        None,
        "grain_initial_inner_radius",
    )


def test_a_part_rocketpy_refuses_is_refused_on_that_part():
    resp = _post(_rocket(NOSE, BAD_FINS))
    assert resp.status_code == 422
    (found,) = resp.json()["problems"]
    assert (found["stage"], found["part"], found["field"]) == (
        "rocket",
        "fins",
        "shape_points",
    )
    assert found["message"].startswith("Fins: ")


def test_a_rocket_rocketpy_refuses_is_refused_on_the_rocket():
    resp = _post(
        _rocket(NOSE, FINS, power_off_drag={"points": [[0, 0.5], [0, 0.6]]})
    )
    assert resp.status_code == 422
    (found,) = resp.json()["problems"]
    assert (found["stage"], found["part"], found["field"]) == (
        "rocket",
        None,
        "power_off_drag",
    )


def test_the_api_description_has_the_rocket_profile():
    schema = rest_app.openapi()
    assert "/cases/rocket/profile" in schema["paths"]
    names = set(schema["components"]["schemas"])
    assert {
        "RocketProfile",
        "RocketProfileRequest",
        "RocketFigures",
        "RocketCurves",
        "RocketAerodynamics",
        "SurfaceProfile",
        "RocketDrawing",
    } <= names
    route = schema["paths"]["/cases/rocket/profile"]["post"]
    assert "422" in route["responses"]
    assert route["tags"] == ["ROCKET TOOLS"]


def test_the_sidecar_has_the_rocket_profile():
    from sidecar.run_sidecar import build_sidecar_app

    sidecar = TestClient(build_sidecar_app())
    resp = sidecar.post(
        "/cases/rocket/profile",
        json={"rocket": ROCKET, "motor": MOTOR, "points": 3},
    )
    assert resp.status_code == 200
    assert len(resp.json()["curves"]["time"]) == 3
