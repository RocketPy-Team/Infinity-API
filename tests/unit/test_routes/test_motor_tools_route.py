"""The Motor page's routes: the profile, a thrust file read, ThrustCurve.org's
catalogue and a download from it. Nothing here reaches the network."""

import base64
import math
import copy

import pytest
import requests
from fastapi.testclient import TestClient

import engine.builders.thrustcurve as thrustcurve
from src import app
from src.api import rest_app
from tests.unit.test_builders.test_motor import (
    GENERIC,
    GRID,
    HYBRID,
    LIQUID,
    MASS_TANK,
    SOLID,
    SPHERE,
)
from tests.unit.test_builders.test_table_files import DENSITY, LEVEL
from tests.unit.test_builders.test_thrust_files import CSV, ENG, RSE
from tests.unit.test_builders.test_thrustcurve import M1670

client = TestClient(app)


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


def _motor(data, **changes):
    return {**copy.deepcopy(data), **changes}


def _post_profile(motor, **body):
    return client.post("/cases/motor/profile", json={"motor": motor, **body})


# ---- profile ----

# How many times each kind is read at with 9 points: SOLID's thrust curve
# has no point between burn start and burn out; the others' has two, 0.2 s
# and 2.5 s, between the 9 times 0.375 s apart.
TIMES_OF_NINE = {"SOLID": 9, "HYBRID": 11, "LIQUID": 11, "GENERIC": 11}


@pytest.mark.parametrize(
    "data", [SOLID, HYBRID, LIQUID, GENERIC], ids=lambda d: d["motor_kind"]
)
def test_the_profile_of_each_kind(data):
    resp = _post_profile(data, points=9)
    assert resp.status_code == 200
    body = resp.json()
    assert body["problems"] == []
    assert body["motor_kind"] == data["motor_kind"]
    times = TIMES_OF_NINE[data["motor_kind"]]
    assert len(body["curves"]["time"]) == times
    assert len(body["curves"]["thrust"]) == times
    has_grains = data["motor_kind"] in ("SOLID", "HYBRID")
    assert (body["grains"] is not None) == has_grains
    has_tanks = data["motor_kind"] in ("LIQUID", "HYBRID")
    assert bool(body["tanks"]) == has_tanks
    assert bool(body["drawing"]["tanks"]) == has_tanks
    assert (body["drawing"]["chamber"] is not None) == (
        data["motor_kind"] == "GENERIC"
    )


def test_the_profile_has_two_hundred_points_unless_asked():
    # SOLID's thrust curve adds no time between burn start and burn out.
    body = _post_profile(SOLID).json()
    assert len(body["curves"]["time"]) == 200
    assert body["figures"]["impulse_class"] == "M"
    assert body["figures"]["total_impulse"] == pytest.approx(8580.0)


def test_grains_that_hold_no_propellant_are_refused():
    resp = _post_profile(_motor(SOLID, grain_initial_inner_radius=0.033))
    assert resp.status_code == 422
    (found,) = resp.json()["problems"]
    assert (found["stage"], found["field"], found["severity"]) == (
        "motor",
        "grain_initial_inner_radius",
        "error",
    )


@pytest.mark.parametrize(
    "changes, field",
    [
        ({"throat_radius": 0.05}, "throat_radius"),
        ({"burn_time": [0.5, 10.0]}, "burn_time"),
    ],
)
def test_warnings_are_placed(changes, field):
    resp = _post_profile(_motor(SOLID, **changes))
    assert resp.status_code == 200
    (found,) = resp.json()["problems"]
    assert (found["stage"], found["field"], found["severity"]) == (
        "motor",
        field,
        "warning",
    )


@pytest.mark.parametrize(
    "motor, field",
    [
        # What MotorSpec refuses
        (_motor(SOLID, burn_time=[2.0, 1.0]), "burn_time"),
        (_motor(SOLID, nozzle_radius=0), "nozzle_radius"),
        (_motor(SOLID, colour="red"), "colour"),
        # Without tanks: on the motor, which names what it needs
        (_motor(LIQUID, tanks=[]), None),
        (_motor(HYBRID, tanks=None), None),
        # What the builder refuses
        (
            _motor(SOLID, thrust_source=[[1.0, 5.0], [1.0, 9.0]]),
            "thrust_source",
        ),
        (
            _motor(HYBRID, grain_initial_inner_radius=0.0),
            "grain_initial_inner_radius",
        ),
        # What RocketPy refuses
        (_motor(LIQUID, tanks=[{**MASS_TANK, "liquid_mass": 50.0}]), "tanks"),
    ],
)
def test_a_motor_that_cannot_be_built_is_refused(motor, field):
    resp = _post_profile(motor)
    assert resp.status_code == 422
    problems = resp.json()["problems"]
    assert problems
    assert {(p["stage"], p["field"]) for p in problems} == {("motor", field)}


def test_the_needed_tanks_are_named():
    (found,) = _post_profile(_motor(LIQUID, tanks=[])).json()["problems"]
    assert found["message"] == "A LIQUID motor needs tanks."


@pytest.mark.parametrize(
    "body, field",
    [
        ({"motor": SOLID, "points": 1}, "points"),
        ({"motor": SOLID, "points": 5000}, "points"),
        ({"points": 10}, None),
    ],
)
def test_a_body_that_does_not_validate_is_placed_on_the_motor(body, field):
    resp = client.post("/cases/motor/profile", json=body)
    assert resp.status_code == 422
    (found,) = resp.json()["problems"]
    assert (found["stage"], found["field"]) == ("motor", field)


def _expression_motor(data, text="2000 * exp(-t / 3)", **changes):
    return _motor(
        data,
        thrust_source=[],
        thrust_from={"kind": "expression", "text": text},
        burn_time=3.0,
        **changes,
    )


@pytest.mark.parametrize(
    "data", [SOLID, HYBRID, LIQUID, GENERIC], ids=lambda d: d["motor_kind"]
)
def test_the_profile_of_a_thrust_expression(data):
    resp = _post_profile(_expression_motor(data), points=9)
    assert resp.status_code == 200
    body = resp.json()
    assert body["problems"] == []
    # 9 times 0.375 s apart, and the 48 between burn start and burn out of
    # the 50 evenly spaced times RocketPy holds the expression at.
    assert len(body["curves"]["time"]) == 9 + 48
    assert len(body["curves"]["thrust"]) == 9 + 48
    assert body["curves"]["thrust"][0] == pytest.approx(2000.0)
    assert body["figures"]["burn_out_time"] == 3.0
    assert body["figures"]["impulse_class"] == "L"


@pytest.mark.parametrize(
    "motor, field, severity, words",
    [
        # What MotorSpec refuses
        (
            _expression_motor(SOLID, text="x"),
            "thrust_from.text",
            "error",
            "uses 'x', which is not known",
        ),
        (
            {
                k: v
                for k, v in _expression_motor(SOLID).items()
                if k != "burn_time"
            },
            "burn_time",
            "error",
            "needs a burn time",
        ),
        (_motor(SOLID, thrust_source=[]), "thrust_source", "error", "few"),
        # What the builder refuses
        (
            _expression_motor(SOLID, text="1 / t"),
            "thrust_from.text",
            "error",
            "division by zero",
        ),
        (
            _expression_motor(SOLID, text="0"),
            "thrust_from.text",
            "error",
            "no impulse",
        ),
    ],
)
def test_a_thrust_expression_problem_is_placed(motor, field, severity, words):
    resp = _post_profile(motor)
    assert resp.status_code == 422
    (found,) = resp.json()["problems"]
    assert (found["stage"], found["field"], found["severity"]) == (
        "motor",
        field,
        severity,
    )
    assert words in found["message"]


def test_a_thrust_expression_below_zero_is_a_placed_warning():
    resp = _post_profile(_expression_motor(SOLID, text="1000 - 600 * t"))
    assert resp.status_code == 200
    (found,) = resp.json()["problems"]
    assert (found["stage"], found["field"], found["severity"]) == (
        "motor",
        "thrust_from.text",
        "warning",
    )


# ---- thrust file ----


@pytest.mark.parametrize(
    "name, text, points",
    [
        ("F32.eng", ENG, 4),
        ("F32.rse", RSE, 3),
        ("curve.csv", CSV, 3),
    ],
)
def test_a_thrust_file(name, text, points):
    resp = client.post(
        "/cases/motor/thrust-file", json={"name": name, "text": text}
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["problems"] == []
    assert len(body["thrust_source"]) == points
    assert body["thrust_from"] == {"kind": "file", "name": name}
    if name.endswith(".csv"):
        assert body["header"] is None
    else:
        assert body["header"]["designation"] == "F32"
        assert body["header"]["diameter"] == pytest.approx(0.024)


def test_what_comes_back_is_flown():
    body = client.post(
        "/cases/motor/thrust-file", json={"name": "F32.eng", "text": ENG}
    ).json()
    motor = _motor(
        GENERIC,
        thrust_source=body["thrust_source"],
        thrust_from=body["thrust_from"],
        burn_time=1.0,
    )
    resp = _post_profile(motor, points=3)
    assert resp.status_code == 200
    # The trapezoids of the file's points.
    impulse = 0.01 * 20 / 2 + 0.49 * 50 / 2 + 0.5 * 30 / 2
    assert resp.json()["figures"]["total_impulse"] == pytest.approx(impulse)


def test_a_broken_thrust_file_is_a_problem():
    resp = client.post(
        "/cases/motor/thrust-file",
        json={"name": "F32.eng", "text": "F32 24 124 P 1 2 RV\n0.5 x\n"},
    )
    assert resp.status_code == 200
    body = resp.json()
    (found,) = body["problems"]
    assert (found["stage"], found["field"]) == ("motor", "text")
    assert found["message"].startswith("Line 2 of 'F32.eng'")
    assert body["thrust_source"] == []


def test_a_thrust_file_without_a_name_is_placed():
    resp = client.post(
        "/cases/motor/thrust-file", json={"name": "", "text": ENG}
    )
    assert resp.status_code == 422
    (found,) = resp.json()["problems"]
    assert (found["stage"], found["field"]) == ("motor", "name")


# ---- table file ----


@pytest.mark.parametrize(
    "text, columns, first",
    [(LEVEL, 2, [0.0, 0.2]), (DENSITY, 3, [250.0, 1e5, 1100.0])],
)
def test_a_table_file(text, columns, first):
    resp = client.post(
        "/cases/motor/table-file",
        json={"name": "t.csv", "text": text, "columns": columns},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["problems"] == []
    assert body["rows"][0] == first
    assert all(len(row) == columns for row in body["rows"])


def test_a_broken_table_file_is_a_problem():
    resp = client.post(
        "/cases/motor/table-file",
        json={"name": "t.csv", "text": "t,v\n0,1\n1\n", "columns": 2},
    )
    assert resp.status_code == 200
    body = resp.json()
    (found,) = body["problems"]
    assert (found["stage"], found["field"]) == ("motor", "text")
    assert found["message"].startswith("Line 3 of 't.csv'")
    assert body["rows"] == []


@pytest.mark.parametrize(
    "body, field",
    [
        ({"name": "t.csv", "text": LEVEL, "columns": 13}, "columns"),
        ({"name": "t.csv", "text": LEVEL, "columns": 1}, "columns"),
        ({"name": "", "text": LEVEL, "columns": 2}, "name"),
    ],
)
def test_a_table_file_body_that_does_not_validate(body, field):
    resp = client.post("/cases/motor/table-file", json=body)
    assert resp.status_code == 422
    (found,) = resp.json()["problems"]
    assert (found["stage"], found["field"]) == ("motor", field)


def test_a_table_file_of_any_width_with_its_header():
    text = "alpha,mach,beta,cN\n0,0,0,0\n0.1,0,0,0.2\n0,1,0,0\n0,0,1,0\n"
    for columns in (4, None):
        body = {"name": "cn.csv", "text": text}
        if columns is not None:
            body["columns"] = columns
        resp = client.post("/cases/motor/table-file", json=body)
        assert resp.status_code == 200
        found = resp.json()
        assert found["problems"] == []
        assert found["header"] == ["alpha", "mach", "beta", "cN"]
        assert found["rows"][1] == [0.1, 0.0, 0.0, 0.2]


def test_a_table_file_without_a_header_has_none():
    resp = client.post(
        "/cases/motor/table-file",
        json={"name": "t.csv", "text": "0,1\n1,2\n", "columns": 2},
    )
    assert resp.json()["header"] is None


def test_rows_read_from_a_file_are_flown():
    rows = client.post(
        "/cases/motor/table-file",
        json={"name": "n2o.csv", "text": DENSITY, "columns": 3},
    ).json()["rows"]
    tank = {
        **SPHERE,
        "liquid": {"name": "n2o", "density": rows},
        "temperature": 290.0,
        "pressure": 3e6,
        "tables_from": {"liquid.density": "n2o.csv"},
    }
    resp = _post_profile(_motor(LIQUID, tanks=[tank]), points=3)
    assert resp.status_code == 200
    assert resp.json()["problems"] == []
    (curves,) = resp.json()["tanks"]
    # Linear on the file's grid, at 290 K and 3e6 Pa.
    p = (3e6 - 1e5) / (6e6 - 1e5)
    density = (1100 + 6 * p) + ((860 + 6 * p) - (1100 + 6 * p)) / 2
    # Three times 1.5 s apart, and the thrust curve's own 0.2 s and 2.5 s.
    assert resp.json()["curves"]["time"] == [0.0, 0.2, 1.5, 2.5, 3.0]
    assert curves["liquid_density"] == pytest.approx([density] * 5)


# ---- tanks ----


def test_the_profile_of_a_tank_of_every_shape_and_table():
    tank = {
        **SPHERE,
        "liquid": {"name": "n2o", "density": GRID},
        "temperature": [[0.0, 280.0], [3.0, 300.0]],
        "pressure": 5e6,
        "liquid_mass": [[0.0, 2.0], [3.0, 1.0]],
    }
    resp = _post_profile(_motor(LIQUID, tanks=[tank]), points=5)
    assert resp.status_code == 200
    body = resp.json()
    assert body["problems"] == []
    (curves,) = body["tanks"]
    assert curves["bottom"] == -0.1 and curves["top"] == 0.1
    assert curves["volume"] == pytest.approx(4 / 3 * 3.141592653589793e-3)
    # Five times 0.75 s apart, and the thrust curve's own 0.2 s and 2.5 s.
    times = [0.0, 0.2, 0.75, 1.5, 2.25, 2.5, 3.0]
    assert body["curves"]["time"] == times
    assert curves["liquid_mass"] == pytest.approx([2.0 - t / 3 for t in times])
    for name in ("gas_volume", "liquid_density", "gas_density"):
        assert len(curves[name]) == len(times)


@pytest.mark.parametrize(
    "changes, field, message",
    [
        # What MotorTank refuses
        (
            {"radius": -1.0},
            "tanks.1.radius",
            "Tank 2: the radius should be greater than 0.",
        ),
        (
            {"liquid": {"name": "n2o", "density": [[1.0, 2.0]]}},
            "tanks.1.liquid.density",
            "Tank 2: the liquid's density must be a number in kg/m^3, a "
            "table of (temperature in K, pressure in Pa, density in kg/m^3) "
            "rows, or an expression of T (the temperature in K) and p (the "
            "pressure in Pa).",
        ),
        (
            {"liquid_mass": [[0.0, 1.0, 2.0]]},
            "tanks.1.liquid_mass",
            "Tank 2: the liquid mass must be a number, a table of (time in "
            "s, value) rows, or an expression of t (the time in s).",
        ),
        (
            {"tank_shape": "CUBE"},
            "tanks.1.tank_shape",
            "Tank 2: the tank shape should be 'CYLINDER', 'SPHERE' or "
            "'PROFILE'.",
        ),
        (
            {"profile": [[0.0, "wide"]]},
            "tanks.1.profile",
            "Tank 2: the profile must be (height in m, radius in m) rows.",
        ),
        (
            {"gas": None},
            "tanks.1.gas",
            "Tank 2: the gas should be a valid dictionary or object to "
            "extract fields from.",
        ),
        # What the builder refuses
        (
            {"radius": None},
            "tanks.1.radius",
            "Tank 2: a sphere needs its radius.",
        ),
        (
            {"liquid_mass": [[1.0, 1.5]]},
            "tanks.1.liquid_mass",
            "Tank 2: the table of its liquid mass needs at least two rows of "
            "time and value.",
        ),
    ],
)
def test_a_tank_problem_is_placed_on_its_field(changes, field, message):
    motor = _motor(LIQUID, tanks=[MASS_TANK, {**SPHERE, **changes}])
    resp = _post_profile(motor)
    assert resp.status_code == 422
    (found,) = resp.json()["problems"]
    assert (found["stage"], found["field"], found["message"]) == (
        "motor",
        field,
        message,
    )


def test_a_missing_tank_field_is_placed_on_it():
    tank = {key: value for key, value in SPHERE.items() if key != "gas"}
    (found,) = _post_profile(_motor(LIQUID, tanks=[tank])).json()["problems"]
    assert (found["field"], found["message"]) == (
        "tanks.0.gas",
        "Tank 1: the gas is required.",
    )


def test_a_tank_that_is_not_one_is_placed_on_the_tanks():
    (found,) = _post_profile(_motor(LIQUID, tanks=[5])).json()["problems"]
    assert (found["field"], found["message"]) == (
        "tanks",
        "Tank 1: it must be a tank, with its fields.",
    )


def test_tank_warnings_are_placed():
    tank = {**SPHERE, "liquid": {"name": "n2o", "density": GRID}}
    resp = _post_profile(_motor(LIQUID, tanks=[tank]))
    assert resp.status_code == 200
    assert {(p["field"], p["severity"]) for p in resp.json()["problems"]} == {
        ("tanks.0.temperature", "warning"),
        ("tanks.0.pressure", "warning"),
    }


# ---- ThrustCurve.org ----


class _Answer:
    status_code = 200

    def __init__(self, body):
        self.body = body

    def json(self):
        return self.body


def test_the_thrustcurve_catalogue(monkeypatch, tmp_path):
    asked = []

    def answer(url, params, timeout):
        asked.append(params)
        return _Answer({"matches": 1, "results": [M1670]})

    monkeypatch.setattr(thrustcurve.requests, "get", answer)
    resp = client.post("/cases/motor/thrustcurve/catalogue", json={})
    assert resp.status_code == 200
    body = resp.json()
    assert body["problems"] == []
    assert body["fetched_at"].endswith("Z")
    (motor,) = body["motors"]
    assert motor["id"] == M1670["motorId"]
    assert motor["diameter"] == pytest.approx(0.075)
    assert (motor["data_files"], motor["in_production"]) == (3, True)
    assert (motor["propellant"], motor["case"]) == ("Classic", "Pro75-3G")
    assert (tmp_path / "thrustcurve-catalogue.json").is_file()
    # Kept: not asked again, unless asked to refresh.
    again = client.post("/cases/motor/thrustcurve/catalogue", json={})
    assert again.json()["motors"] == body["motors"]
    assert len(asked) == 1
    client.post("/cases/motor/thrustcurve/catalogue", json={"refresh": True})
    assert len(asked) == 2


def test_the_thrustcurve_catalogue_not_reached(monkeypatch):
    def refuse(url, params, timeout):
        raise requests.ConnectionError("no route")

    monkeypatch.setattr(thrustcurve.requests, "get", refuse)
    resp = client.post("/cases/motor/thrustcurve/catalogue", json={})
    assert resp.status_code == 200
    body = resp.json()
    assert body["motors"] == []
    assert body.get("fetched_at") is None
    (found,) = body["problems"]
    assert (found["field"], found["severity"]) == ("catalogue", "error")
    assert found["message"].startswith("Could not reach ThrustCurve.org")


def test_a_thrustcurve_download(monkeypatch):
    data = base64.b64encode(ENG.encode()).decode()
    monkeypatch.setattr(
        thrustcurve.requests,
        "get",
        lambda url, params, timeout: _Answer(
            {"results": [{"format": "RASP", "source": "cert", "data": data}]}
        ),
    )
    resp = client.post("/cases/motor/thrustcurve/download", json={"id": "m1"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["problems"] == []
    assert len(body["thrust_source"]) == 4
    assert body["thrust_from"] == {
        "kind": "thrustcurve",
        "id": "m1",
        "designation": "F32",
    }


@pytest.mark.parametrize(
    "path, body, field",
    [
        ("/cases/motor/thrustcurve/catalogue", {"refresh": "x"}, "refresh"),
        ("/cases/motor/thrustcurve/catalogue", {"query": "M"}, "query"),
        ("/cases/motor/thrustcurve/download", {}, "id"),
    ],
)
def test_a_thrustcurve_body_that_does_not_validate(path, body, field):
    resp = client.post(path, json=body)
    assert resp.status_code == 422
    (found,) = resp.json()["problems"]
    assert (found["stage"], found["field"]) == ("motor", field)


def test_the_api_description_has_the_motor_tools():
    schema = rest_app.openapi()
    for path in (
        "/cases/motor/profile",
        "/cases/motor/thrust-file",
        "/cases/motor/table-file",
        "/cases/motor/thrustcurve/catalogue",
        "/cases/motor/thrustcurve/download",
    ):
        assert path in schema["paths"]
    names = set(schema["components"]["schemas"])
    assert {
        "MotorProfile",
        "MotorFigures",
        "MotorCurves",
        "MotorDrawing",
        "ThrustPoints",
        "ThrustCurveCatalogue",
        "ThrustCurveCatalogueRequest",
        "TablePoints",
        "TableFileRequest",
        "TankCurves",
    } <= names
    assert "/cases/motor/thrustcurve/search" not in schema["paths"]
    rows = schema["components"]["schemas"]["TablePoints"]["properties"]
    assert rows["rows"]["items"]["items"] == {"type": "number"}


def test_the_sidecar_has_the_motor_tools():
    from sidecar.run_sidecar import build_sidecar_app

    sidecar = TestClient(build_sidecar_app())
    resp = sidecar.post(
        "/cases/motor/thrust-file", json={"name": "c.csv", "text": CSV}
    )
    assert resp.status_code == 200
    assert len(resp.json()["thrust_source"]) == 3
    resp = sidecar.post("/cases/motor/profile", json={"motor": SOLID})
    assert resp.status_code == 200


# ---- tanks given as formulas ----


def _sampled(text: str, times) -> list:
    from engine.builders.expressions import expression_function

    f = expression_function(text)
    return [[float(t), f(float(t))] for t in times]


@pytest.mark.parametrize("data", [LIQUID, HYBRID], ids=["LIQUID", "HYBRID"])
def test_the_profile_of_a_motor_whose_tanks_are_formulas(data):
    """Its tank curves come from RocketPy, as those of the same tank given
    as tables sampled where RocketPy reads the formulas."""
    import numpy as np

    times = np.linspace(0.0, 3.0, 100)
    temperature = "290 - 5 * t"
    flow = "0.6 * exp(-t / 2)"
    density = "1200 - 1.5 * (T - 273.15)"
    if data["motor_kind"] == "LIQUID":
        fields = {"liquid_mass_flow_rate_out": flow}
    else:
        fields = {"liquid_mass": "1.5 - 0.4 * t"}
    tank = data["tanks"][0]
    formulas = {
        **tank,
        **{name: {"expression": text} for name, text in fields.items()},
        "temperature": {"expression": temperature},
        "liquid": {"name": "n2o", "density": {"expression": density}},
    }
    tables = {
        **tank,
        **{name: _sampled(text, times) for name, text in fields.items()},
        "temperature": _sampled(temperature, times),
        "liquid": {
            "name": "n2o",
            "density": [
                [T, p, 1200 - 1.5 * (T - 273.15)]
                for T in (250.0, 300.0)
                for p in (1e5, 2e5)
            ],
        },
    }
    resp = _post_profile(_motor(data, tanks=[formulas]), points=9)
    assert resp.status_code == 200
    body = resp.json()
    # The density does not use the pressure, so none is asked for.
    assert body["problems"] == []
    (curves,) = body["tanks"]
    (expected,) = _post_profile(_motor(data, tanks=[tables]), points=9).json()[
        "tanks"
    ]
    for name in (
        "liquid_mass",
        "gas_mass",
        "liquid_height",
        "liquid_volume",
        "liquid_density",
    ):
        assert curves[name] == pytest.approx(expected[name]), name
    assert curves["liquid_density"][0] == pytest.approx(
        1200 - 1.5 * (290 - 273.15)
    )
    assert body["drawing"]["tanks"][0]["liquid_level_at_ignition"] is not None


def test_a_tank_formula_problem_is_placed_on_its_field():
    tank = {
        **LIQUID["tanks"][0],
        "liquid_mass_flow_rate_out": {"expression": "0.4 + T"},
    }
    resp = _post_profile(_motor(LIQUID, tanks=[tank]))
    assert resp.status_code == 422
    (found,) = resp.json()["problems"]
    assert found["field"] == "tanks.0.liquid_mass_flow_rate_out"
    assert found["message"].startswith(
        "Tank 1: the expression of the liquid mass flow rate out uses 'T' "
        "(the temperature in K), which it cannot depend on."
    )

    tank = {
        **LIQUID["tanks"][0],
        "liquid": {"name": "n2o", "density": {"expression": "1000 - p"}},
    }
    resp = _post_profile(_motor(LIQUID, tanks=[tank]))
    assert resp.status_code == 422
    (found,) = resp.json()["problems"]
    assert found["field"] == "tanks.0.liquid.density"
    assert found["message"].startswith(
        "Tank 1: the expression of the liquid's density gives -100325 "
        "kg/m^3 at 273.15 K and 101325 Pa"
    )


# ---- an expression read at points ----


def _points(**body):
    resp = client.post("/cases/motor/expression-points", json=body)
    assert resp.status_code == 200, resp.json()
    return resp.json()


def _time(text: str, start=0.0, end=1.0, **body):
    return _points(text=text, of="time", start=start, end=end, **body)


def _state(text: str, temperatures, pressures):
    return _points(
        text=text, of="state", temperatures=temperatures, pressures=pressures
    )


def test_an_expression_of_the_time_at_its_points():
    body = _time("2 * t + 1", 0.0, 2.0, points=5)
    assert body["problems"] == []
    assert body["rows"] == [
        [0.0, 1.0],
        [0.5, 2.0],
        [1.0, 3.0],
        [1.5, 4.0],
        [2.0, 5.0],
    ]


def test_an_expression_of_the_time_is_read_at_a_hundred_points():
    rows = _time("t", 0.5, 3.5)["rows"]
    assert len(rows) == 100
    assert (rows[0][0], rows[-1][0]) == (0.5, 3.5)
    assert all(t == value for t, value in rows)


def test_an_expression_of_the_state_at_every_temperature_and_pressure():
    body = _state("T + p / 1e5", [250.0, 300.0, 350.0], [1e5, 2e5])
    assert body["problems"] == []
    # Every temperature at the first pressure, then at the next.
    assert body["rows"] == [
        [250.0, 1e5, 251.0],
        [300.0, 1e5, 301.0],
        [350.0, 1e5, 351.0],
        [250.0, 2e5, 252.0],
        [300.0, 2e5, 302.0],
        [350.0, 2e5, 352.0],
    ]


@pytest.mark.parametrize("points", [2, 500])
def test_the_fewest_and_the_most_points(points):
    assert len(_time("t", points=points)["rows"]) == points


def test_the_most_temperatures_and_pressures():
    temperatures = [200.0 + k for k in range(60)]
    pressures = [1e5 * (k + 1) for k in range(6)]
    rows = _state("T * p", temperatures, pressures)["rows"]
    assert len(rows) == 360
    assert rows[0] == [200.0, 1e5, 2e7]
    assert rows[-1] == [259.0, 6e5, 259.0 * 6e5]


@pytest.mark.parametrize(
    "of, text",
    [
        ("time", "2 *"),
        ("time", ""),
        ("time", "T + 1"),
        ("time", "__import__('os')"),
        ("state", "t * T"),
        ("state", "1000 - 0.5 * (T - 273.15"),
    ],
)
def test_an_expression_that_cannot_be_read_is_a_problem(of, text):
    from engine.builders.expressions import (
        OF_STATE,
        OF_TIME,
        expression_problems,
    )

    if of == "time":
        body = _time(text)
        variables = OF_TIME
    else:
        body = _state(text, [300.0], [1e5])
        variables = OF_STATE
    (found,) = body["problems"]
    assert (found["stage"], found["field"], found["severity"]) == (
        "motor",
        "text",
        "error",
    )
    # The evaluator's own words.
    assert (
        found["message"]
        == expression_problems(text, variables, "The expression")[0]
    )
    assert body["rows"] == []
    assert body["message"] == "The expression could not be read"


def test_a_variable_of_the_other_kind_is_named():
    (found,) = _time("1000 - 0.5 * T")["problems"]
    assert found["message"].startswith(
        "The expression uses 'T' (the temperature in K), which it cannot "
        "depend on. It can use t (the time in s)"
    )
    (found,) = _state("2 * t", [300.0], [1e5])["problems"]
    assert found["message"].startswith(
        "The expression uses 't' (the time in s), which it cannot depend "
        "on. It can use T (the temperature in K) and p (the pressure in Pa)"
    )


def test_a_time_with_no_value_is_left_out_with_a_warning():
    body = _time("1 / t", 0.0, 1.0, points=3)
    assert body["rows"] == [[0.5, 2.0], [1.0, 1.0]]
    (found,) = body["problems"]
    assert (found["field"], found["severity"]) == ("text", "warning")
    assert found["message"] == (
        "The expression has no value at t = 0 s: division by zero. That "
        "point is left out."
    )


def test_the_first_of_many_points_with_no_value_is_named():
    body = _time("log(t)", -1.0, 1.0, points=5)
    assert body["rows"] == [[0.5, math.log(0.5)], [1.0, 0.0]]
    (found,) = body["problems"]
    assert found["message"] == (
        "The expression has no value at t = -1 s: log(-1) is not defined. "
        "That point and 2 others of the 5 are left out."
    )


def test_a_state_with_no_value_is_left_out_with_a_warning():
    body = _state("1000 / (T - 300)", [250.0, 300.0], [1e5, 2e5])
    assert body["rows"] == [[250.0, 1e5, -20.0], [250.0, 2e5, -20.0]]
    (found,) = body["problems"]
    assert (found["field"], found["severity"]) == ("text", "warning")
    assert found["message"] == (
        "The expression has no value at T = 300 K and p = 100000 Pa: "
        "division by zero. That point and 1 other of the 4 are left out."
    )


@pytest.mark.parametrize(
    "body, said",
    [
        (
            {"text": "sqrt(-1 - t)", "of": "time", "start": 0, "end": 1},
            "The expression has no value at t = 0 s: sqrt(-1) is not "
            "defined, nor at any of the other 99 points.",
        ),
        (
            {
                "text": "1e308 * T * 10",
                "of": "state",
                "temperatures": [300.0],
                "pressures": [1e5],
            },
            "The expression has no value at T = 300 K and p = 100000 Pa: it "
            "is infinite.",
        ),
    ],
)
def test_an_expression_with_no_value_anywhere_is_an_error(body, said):
    body = _points(**body)
    assert body["rows"] == []
    (found,) = body["problems"]
    assert (found["field"], found["severity"]) == ("text", "error")
    assert found["message"] == said
    assert body["message"] == "The expression has no value"


@pytest.mark.parametrize(
    "body, field, said",
    [
        ({"text": "t"}, "of", 'Say what the expression is of: "time"'),
        ({"text": "t", "of": "speed"}, "of", "Say what the expression is of"),
        (
            {"text": "t", "of": "time", "end": 1.0},
            "start",
            "An expression of the time needs the start",
        ),
        (
            {"text": "t", "of": "time", "start": 1.0, "end": 1.0},
            "end",
            "The end (1 s) must come after the start (1 s).",
        ),
        (
            {"text": "t", "of": "time", "start": 0, "end": "Infinity"},
            "end",
            "The end should be a finite number.",
        ),
        (
            {"text": "t", "of": "time", "start": 0, "end": 1, "points": 1},
            "points",
            "Give from 2 to 500 points to read the expression at: 1 is too "
            "few.",
        ),
        (
            {"text": "t", "of": "time", "start": 0, "end": 1, "points": 501},
            "points",
            "Give from 2 to 500 points to read the expression at: 501 are "
            "too many.",
        ),
        (
            {
                "text": "t",
                "of": "time",
                "start": 0,
                "end": 1,
                "temperatures": [300.0],
            },
            "temperatures",
            "An expression of the time is not read at temperatures",
        ),
        (
            {"text": "T", "of": "state", "pressures": [1e5]},
            "temperatures",
            "An expression of the temperature and the pressure needs the "
            "temperatures to read it at, in K.",
        ),
        (
            {"text": "T", "of": "state", "temperatures": [], "pressures": [1]},
            "temperatures",
            "Give from 1 to 60 temperatures to read the expression at: 0 are "
            "too few.",
        ),
        (
            {
                "text": "T",
                "of": "state",
                "temperatures": [300.0] * 61,
                "pressures": [1e5],
            },
            "temperatures",
            "Give from 1 to 60 temperatures to read the expression at: 61 "
            "are too many.",
        ),
        (
            {"text": "T", "of": "state", "temperatures": [1], "pressures": []},
            "pressures",
            "Give from 1 to 6 pressures to read the expression at: 0 are too "
            "few.",
        ),
        (
            {
                "text": "T",
                "of": "state",
                "temperatures": [300.0],
                "pressures": [1e5] * 7,
            },
            "pressures",
            "Give from 1 to 6 pressures to read the expression at: 7 are too "
            "many.",
        ),
        (
            {
                "text": "T",
                "of": "state",
                "temperatures": [300.0],
                "pressures": [1e5],
                "start": 0.0,
            },
            "start",
            "An expression of the temperature and the pressure is not read "
            "over time, so it takes no start",
        ),
        (
            {
                "text": "T",
                "of": "state",
                "temperatures": [300.0],
                "pressures": [1e5],
                "points": 100,
            },
            "points",
            "An expression of the temperature and the pressure is not read "
            "over time, so it takes no points",
        ),
        (
            {"of": "time", "start": 0, "end": 1},
            "text",
            "The text is required.",
        ),
        (
            {"text": "t", "of": "time", "start": 0, "end": 1, "step": 0.1},
            "step",
            "'step' is not a known field here",
        ),
    ],
)
def test_an_expression_body_that_does_not_validate(body, field, said):
    resp = client.post("/cases/motor/expression-points", json=body)
    assert resp.status_code == 422
    (found,) = resp.json()["problems"]
    assert (found["stage"], found["field"]) == ("motor", field)
    assert found["message"].startswith(said)


def test_the_api_description_has_the_expression_points():
    schema = rest_app.openapi()
    assert "/cases/motor/expression-points" in schema["paths"]
    schemas = schema["components"]["schemas"]
    assert {"ExpressionPointsRequest", "ExpressionPoints"} <= set(schemas)
    rows = schemas["ExpressionPoints"]["properties"]["rows"]
    assert rows["items"]["items"] == {"type": "number"}
    tank = schemas["TankCurves"]["properties"]
    for name in (
        "net_mass_flow_rate",
        "liquid_mass_flow_rate_in",
        "liquid_mass_flow_rate_out",
        "gas_mass_flow_rate_in",
        "gas_mass_flow_rate_out",
        "temperature",
        "pressure",
        "center_of_mass",
    ):
        assert name in tank, name
