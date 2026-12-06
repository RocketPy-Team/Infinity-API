"""The Flight page's route: the profile of a flight configuration on the
pad, and the bodies it refuses. Only the rail phase is flown."""

import copy

import pytest
from fastapi.testclient import TestClient

from src import app
from src.api import rest_app
from tests.unit.test_specs.calisto import CALISTO_CASE

client = TestClient(app)


def _post(**changes):
    """The Calisto's case with some of its specs changed: each change is
    merged into that spec, ``None`` leaves the spec out."""
    body = copy.deepcopy(CALISTO_CASE)
    for name, change in changes.items():
        if change is None:
            body.pop(name)
        elif isinstance(body.get(name), dict) and isinstance(change, dict):
            body[name] = {**body[name], **change}
        else:
            body[name] = change
    return client.post("/cases/flight/profile", json=body)


def test_the_profile_of_the_calisto():
    resp = _post()
    assert resp.status_code == 200
    body = resp.json()
    assert body["message"] == "Flight profile"
    assert body["problems"] == []
    assert (
        body["environment_assumed"],
        body["start"],
        body["rail_phase"],
        body["exact"],
    ) == (False, "rail", True, True)
    assert set(body["rail"]) == {
        "length",
        "inclination",
        "heading",
        "has_rail_buttons",
        "upper_button_travel",
        "lower_button_travel",
        "nozzle_to_upper_button",
        "nozzle_to_lower_button",
        "initial_roll",
    }
    assert set(body["launch"]) == {
        "mass",
        "gravity",
        "weight",
        "weight_along_rail",
        "thrust_at_ignition",
        "average_thrust",
        "max_thrust",
        "thrust_to_weight",
        "static_margin",
    }
    assert set(body["rail_exit"]) == {
        "time",
        "velocity",
        "acceleration",
        "thrust",
        "static_margin",
        "stability_margin",
        "travel",
        "wind_along",
        "wind_across",
        "angle_of_attack",
    }
    assert body["rail"]["upper_button_travel"] == pytest.approx(3.8632)
    assert body["rail"]["initial_roll"] == pytest.approx(45)
    assert body["rail_exit"]["time"] == pytest.approx(0.2708, abs=1e-4)
    assert body["rail_exit"]["velocity"] == pytest.approx(28.55, abs=0.01)
    assert body["launch"]["thrust_to_weight"] == pytest.approx(11.70, abs=0.01)
    curves = body["curves"]
    assert set(curves) == {
        "time",
        "travel",
        "velocity",
        "acceleration",
        "thrust",
    }
    assert all(len(values) == 200 for values in curves.values())
    assert set(body["wind"]) == {
        "speed",
        "direction",
        "heading",
        "east",
        "north",
    }
    assert set(body["rocket_outline"]) == {
        "length",
        "radius",
        "nozzle_from_nose",
        "upper_button_from_nose",
        "lower_button_from_nose",
        "center_of_mass_from_nose",
    }
    assert len(body["exit_against_rail_length"]) == 25
    assert len(body["speed_against_travel"]) == 100
    assert len(body["wind_profile"]) == 60
    assert body["rocket_outline"]["length"] == pytest.approx(2.533)


def test_the_wind_from_the_west_on_a_rail_leaning_east():
    atmosphere = {"kind": "custom", "wind_u": 5.0}
    resp = _post(
        environment={"atmosphere": atmosphere}, flight={"heading": 90}
    )
    assert resp.status_code == 200
    body = resp.json()
    assert (
        body["wind"]["direction"],
        body["wind"]["heading"],
        body["wind"]["east"],
    ) == (270, 90, 5)
    assert body["rail_exit"]["wind_along"] == pytest.approx(5)
    assert body["rail_exit"]["wind_across"] == pytest.approx(0, abs=1e-12)
    assert body["rail_exit"]["angle_of_attack"] > 0
    assert body["wind_profile"][0] == pytest.approx([1400, 5, 0])


def test_without_an_environment():
    resp = _post(environment=None)
    assert resp.status_code == 200
    body = resp.json()
    assert body["environment_assumed"] is True
    assert body["launch"]["gravity"] == 9.80665
    assert body["exact"] is True
    assert (body["wind"], body["wind_profile"]) == (None, None)


def test_a_start_in_free_flight():
    start = {
        "kind": "state",
        "time": 1.0,
        "position": [0.0, 10.0, 100.0],
        "velocity": [0.0, 5.0, 100.0],
        "attitude": {"inclination": 85, "heading": 0, "roll": 0},
        "rates": [0.0, 0.0, 0.0],
    }
    resp = _post(flight={"start": start})
    assert resp.status_code == 200
    body = resp.json()
    assert (body["start"], body["rail_phase"]) == ("free_flight", False)
    assert (body["rail_exit"], body["curves"]) == (None, None)
    assert body["rail"]["initial_roll"] is None
    assert (
        body["exit_against_rail_length"],
        body["speed_against_travel"],
    ) == (None, None)


def test_problems_come_in_the_answer():
    resp = _post(flight={"rail_length": 1.0})
    assert resp.status_code == 200
    (found,) = resp.json()["problems"]
    assert (found["stage"], found["field"], found["severity"]) == (
        "flight",
        "rail_length",
        "error",
    )


@pytest.mark.parametrize(
    "body, stage, part, field",
    [
        ({"flight": {"rail_length": 0}}, "flight", None, "rail_length"),
        ({"flight": {"inclination": 95}}, "flight", None, "inclination"),
        (
            {
                "flight": {
                    "events": [
                        {"id": "e", "name": "E", "code": "", "priority": 9}
                    ]
                }
            },
            "flight",
            "e",
            "priority",
        ),
        ({"colour": "red"}, "flight", None, "colour"),
        ({"flight": None}, "flight", None, None),
        ({"motor": None}, "motor", None, None),
        ({"motor": {"nozzle_radius": 0}}, "motor", None, "nozzle_radius"),
        ({"rocket": {"radius": -1.0}}, "rocket", None, "radius"),
        (
            {"environment": {"latitude": 100}},
            "environment",
            None,
            "latitude",
        ),
    ],
    ids=[
        "a rail of no length",
        "an inclination past the vertical",
        "a field of an event",
        "an unknown field",
        "no flight",
        "no motor",
        "a motor field",
        "a rocket field",
        "an environment field",
    ],
)
def test_a_body_that_does_not_validate(body, stage, part, field):
    resp = _post(**body)
    assert resp.status_code == 422
    (found,) = resp.json()["problems"]
    assert (found["stage"], found["part"], found["field"]) == (
        stage,
        part,
        field,
    )
    assert found["severity"] == "error"


def test_what_cannot_be_built_is_refused_with_the_problems_of_its_stage():
    resp = _post(
        environment={"gravity": [[0, 9.8]]},
        motor={"grain_initial_inner_radius": 0.033},
    )
    assert resp.status_code == 422
    found = [(p["stage"], p["field"]) for p in resp.json()["problems"]]
    assert found == [
        ("environment", "gravity"),
        ("motor", "grain_initial_inner_radius"),
    ]


def test_the_api_description_has_the_flight_profile():
    schema = rest_app.openapi()
    assert "/cases/flight/profile" in schema["paths"]
    assert {
        "FlightProfile",
        "FlightProfileRequest",
        "RailGeometry",
        "LaunchFigures",
        "RailExit",
        "RailCurves",
        "PadWind",
        "RocketOutline",
    } <= set(schema["components"]["schemas"])
    route = schema["paths"]["/cases/flight/profile"]["post"]
    assert "422" in route["responses"]
    assert route["tags"] == ["FLIGHT TOOLS"]


def test_the_sidecar_has_the_flight_profile():
    from sidecar.run_sidecar import build_sidecar_app

    sidecar = TestClient(build_sidecar_app())
    resp = sidecar.post("/cases/flight/profile", json=CALISTO_CASE)
    assert resp.status_code == 200
    assert resp.json()["exact"] is True
