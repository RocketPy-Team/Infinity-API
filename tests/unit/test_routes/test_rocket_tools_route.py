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
            {"rocket": _rocket(NOSE, {**FINS, "n": 0})},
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


# ---- code ----

CODE_PARTS = [
    {"id": "nose", "name": "Nose cone", "kind": "nose"},
    {"id": "brakes", "name": "Air brakes", "kind": "air_brakes"},
    {
        "id": "baro",
        "name": "Barometer",
        "kind": "sensor",
        "sensor_kind": "barometer",
        "sampling_rate": 50,
    },
    {
        "id": "ctrl",
        "name": "Apogee controller",
        "kind": "controller",
        "controller_kind": "sampled",
        "sampling_rate": 10,
    },
]


def _code(**body):
    return client.post(
        "/cases/rocket/code", json={"parts": CODE_PARTS, **body}
    )


def test_the_code_names_alone():
    resp = _code()
    assert resp.status_code == 200
    body = resp.json()
    assert body["code_names"] == {
        "nose": "nose_cone",
        "brakes": "air_brakes",
        "baro": "barometer",
        "ctrl": "apogee_controller",
    }
    assert (body["clashes"], body["functions"], body["template"]) == (
        [],
        [],
        None,
    )


def test_help_with_a_controller(monkeypatch):
    """Answered outside the desktop application too: the code is read, not
    run."""
    monkeypatch.delenv("SIDECAR_MODE", raising=False)
    code = (
        "def controller(context):\n"
        "    p = context.sensors.barometer.presure\n"
        "    context.controls.air_brakes.deployment_level = 1\n"
    )
    resp = _code(part="ctrl", code=code)
    assert resp.status_code == 200
    body = resp.json()
    assert (body["part"], body["what"]) == ("ctrl", "controller")
    assert [f["signature"] for f in body["functions"]] == [
        "controller(context)"
    ]
    assert "context.sensors.barometer.pressure" in body["template"]
    names = {n["insert"]: n for n in body["names"]}
    assert names["context.sensors.barometer.pressure"]["unit"] == "Pa"
    assert names["context.controls.air_brakes.deployment_level"]["group"] == (
        "Controls it can set"
    )
    assert body["problems"] == [
        {
            "line": 2,
            "column": 35,
            "end_line": 2,
            "end_column": 42,
            "message": "The sensor 'barometer' has no reading named "
            "'presure'. Did you mean 'pressure'? Its readings are: "
            "pressure.",
            "severity": "error",
        }
    ]
    again = _code(part="ctrl", code=body["template"]).json()
    assert again["problems"] == []


def test_help_with_a_flight_event():
    events = [
        {"id": "coast", "name": "Coast phase", "trigger": {"kind": "burnout"}},
        {
            "id": "ground",
            "name": "Ground proximity",
            "trigger": {"kind": "condition"},
            "exact_time": {"solver": "brentq", "target": 0},
            "unknown": 1,
        },
    ]
    resp = _code(events=events, event="ground")
    assert resp.status_code == 200
    body = resp.json()
    assert (body["event"], body["part"], body["what"]) == (
        "ground",
        None,
        "event",
    )
    assert body["event_names"] == {
        "coast": "coast_phase",
        "ground": "ground_proximity",
    }
    assert [f["signature"] for f in body["functions"]] == [
        "trigger(context)",
        "crossing(context)",
        "callback(context)",
    ]
    assert "def crossing(context):" in body["template"]
    names = {n["insert"]: n["group"] for n in body["names"]}
    assert names["context.commands.enable_event(events.coast_phase)"] == (
        "Other events and controllers"
    )
    again = _code(events=events, event="ground", code=body["template"])
    assert again.json()["problems"] == []


def test_code_parts_are_loose():
    parts = [
        {"id": "ctrl", "kind": "controller", "future_field": [1, 2]},
        {"id": "half", "name": None, "kind": None},
    ]
    resp = client.post(
        "/cases/rocket/code",
        json={"parts": parts, "part": "ctrl", "unknown": True},
    )
    assert resp.status_code == 200
    assert resp.json()["code_names"] == {"ctrl": None, "half": None}


@pytest.mark.parametrize(
    "body, field",
    [
        ({"part": "nothing"}, "part"),
        ({"part": "nose"}, "part"),
        ({"part": "ctrl", "what": "trigger"}, "what"),
        ({"part": "ctrl", "code": 3}, "code"),
        ({"events": [], "event": "nothing"}, "event"),
    ],
)
def test_code_that_is_not_there_is_refused(body, field):
    resp = _code(**body)
    assert resp.status_code == 422
    (found,) = resp.json()["problems"]
    assert (found["stage"], found["field"]) == ("rocket", field)


def test_a_part_of_the_code_body_that_does_not_validate_is_placed():
    resp = client.post(
        "/cases/rocket/code",
        json={"parts": [{"id": "ctrl", "controls": "pitch"}]},
    )
    assert resp.status_code == 422
    (found,) = resp.json()["problems"]
    assert (found["stage"], found["part"], found["field"]) == (
        "rocket",
        "ctrl",
        "controls",
    )


def test_the_api_description_has_the_code_route():
    schema = rest_app.openapi()
    assert "/cases/rocket/code" in schema["paths"]
    assert {
        "CodeRequest",
        "CodePart",
        "CodeHelp",
        "CodeFunction",
        "CodeSymbol",
        "CodeProblem",
        "CodeClash",
    } <= set(schema["components"]["schemas"])


def test_the_sidecar_has_the_code_route():
    from sidecar.run_sidecar import build_sidecar_app

    sidecar = TestClient(build_sidecar_app())
    resp = sidecar.post("/cases/rocket/code", json={"parts": CODE_PARTS})
    assert resp.status_code == 200


# ---- a coefficient's expression read at points ----


def _coefficient(**body):
    return client.post("/cases/rocket/coefficient-points", json=body)


def test_a_coefficient_read_at_points():
    resp = _coefficient(
        text="0.4 + 0.1 * mach**2",
        variables=["alpha", "mach"],
        points=[[0.0, 0.5], [0.1, 0.5], [0.1, 2.0]],
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["message"] == "Expression read"
    assert body["problems"] == []
    assert body["used"] == ["mach"]
    assert [row[:2] for row in body["rows"]] == [
        [0.0, 0.5],
        [0.1, 0.5],
        [0.1, 2.0],
    ]
    assert [row[2] for row in body["rows"]] == pytest.approx(
        [0.425, 0.425, 0.8]
    )


def test_a_coefficient_uses_rocketpys_order_and_the_controls_last():
    body = _coefficient(
        text="deflection * mach + 2 * alpha",
        controls=["deflection"],
        variables=["deflection", "mach", "alpha"],
        points=[[0.5, 2.0, 0.1]],
    ).json()
    assert body["used"] == ["alpha", "mach", "deflection"]
    assert body["rows"] == [[0.5, 2.0, 0.1, pytest.approx(1.2)]]


def test_a_variable_the_points_do_not_give_is_taken_as_0():
    body = _coefficient(
        text="1 + alpha + mach",
        variables=["mach"],
        points=[[0.5], [1.0]],
    ).json()
    assert body["used"] == ["alpha", "mach"]
    assert body["rows"] == [[0.5, 1.5], [1.0, 2.0]]


def test_with_no_points_the_answer_is_what_the_expression_uses():
    body = _coefficient(
        text="2 * alpha if mach < 1 else 1.5 * alpha",
        controls=["flap"],
    ).json()
    assert (body["used"], body["rows"], body["problems"]) == (
        ["alpha", "mach"],
        [],
        [],
    )


def test_a_point_with_no_value_is_left_out_with_a_warning():
    body = _coefficient(
        text="1 / alpha",
        variables=["alpha"],
        points=[[0.0], [0.5], [1.0]],
    ).json()
    assert body["rows"] == [[0.5, 2.0], [1.0, 1.0]]
    (found,) = body["problems"]
    assert (found["stage"], found["field"], found["severity"]) == (
        "rocket",
        "text",
        "warning",
    )
    assert found["message"] == (
        "The expression has no value at alpha = 0 rad: division by zero. "
        "That point is left out."
    )


def test_an_expression_with_no_value_anywhere_is_an_error():
    body = _coefficient(
        text="sqrt(-1 - mach)", variables=["mach"], points=[[0.0], [1.0]]
    ).json()
    assert (body["rows"], body["used"]) == ([], ["mach"])
    (found,) = body["problems"]
    assert (found["field"], found["severity"]) == ("text", "error")
    assert found["message"] == (
        "The expression has no value at mach = 0: sqrt(-1) is not defined, "
        "nor at any of the other 1 points."
    )


@pytest.mark.parametrize(
    "text, controls, said",
    [
        ("2 * alpha +", [], "cannot be read at its end"),
        ("2 * x", [], "uses 'x', which is not known."),
        ("2 * alpha", ["e"], "the control 'e' is named like the constant e"),
    ],
    ids=["a syntax error", "an unknown name", "a control named like e"],
)
def test_an_unreadable_expression_is_a_problem_on_its_text(
    text, controls, said
):
    resp = _coefficient(
        text=text, controls=controls, variables=["alpha"], points=[[0.1]]
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["message"] == "The expression could not be read"
    assert (body["rows"], body["used"]) == ([], [])
    (found,) = body["problems"]
    assert (found["stage"], found["field"], found["severity"]) == (
        "rocket",
        "text",
        "error",
    )
    assert found["message"].startswith("The expression ")
    assert said in found["message"]


@pytest.mark.parametrize(
    "body, field",
    [
        ({"variables": ["gamma"], "points": [[0.1]]}, "variables"),
        ({"variables": ["mach", "mach"], "points": []}, "variables"),
        ({"variables": ["mach"], "points": [[0.1, 0.2]]}, "points"),
        ({"variables": ["mach"], "points": [[0.1]] * 2001}, "points"),
        ({"controls": ["2flap"]}, "controls"),
        ({"text": 3}, "text"),
    ],
    ids=[
        "an unknown variable",
        "a variable twice",
        "a point of the wrong length",
        "too many points",
        "a control that cannot be a name",
        "a text that is not text",
    ],
)
def test_a_coefficient_body_that_does_not_validate(body, field):
    resp = _coefficient(**{"text": "mach", **body})
    assert resp.status_code == 422
    (found,) = resp.json()["problems"]
    assert (found["stage"], found["field"]) == ("rocket", field)


def test_the_api_description_has_the_coefficient_route():
    schema = rest_app.openapi()
    route = schema["paths"]["/cases/rocket/coefficient-points"]["post"]
    assert route["tags"] == ["ROCKET TOOLS"]
    names = set(schema["components"]["schemas"])
    assert {
        "CoefficientPoints",
        "CoefficientPointsRequest",
        "CoefficientExpression",
    } <= names
