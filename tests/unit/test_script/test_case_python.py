"""A flight case written as RocketPy code: the cells ``/cases/python``
returns, and the notebook they make, run with RocketPy alone, giving the
numbers the engine gives for the same case."""

import copy
import json
import os
import subprocess
import sys

import pytest
from fastapi.testclient import TestClient

from engine.builders.case import build_case
from engine.script import CasePythonRequest, case_python
from engine.specs.case import FlightCase
from src import app
from tests.unit.test_builders.test_motor import GENERIC, HYBRID, LIQUID
from tests.unit.test_specs.calisto import CALISTO_CASE

client = TestClient(app)

STAGES = ["setup", "environment", "motor", "rocket", "flight"]
TITLES = ["Imports", "Environment", "Motor", "Rocket", "Flight"]


@pytest.fixture
def sidecar(monkeypatch):
    """The engine builds code only in the desktop sidecar."""
    monkeypatch.setenv("SIDECAR_MODE", "1")


def _calisto():
    return copy.deepcopy(CALISTO_CASE)


def _with_motor(motor):
    case = _calisto()
    case["motor"] = copy.deepcopy(motor)
    return case


def _cells(case: dict):
    return case_python(CasePythonRequest(**case)).cells


def _source(cells) -> str:
    return "\n\n\n".join(cell.code for cell in cells if cell.code)


# ---- the cases ----


_TANK = {
    "flux_time": [0.0, 3.0],
    "gas": {"name": "nitrogen", "density": 1.2},
    "liquid": {"name": "nitrous oxide", "density": 1000.0},
}


def _liquid_tanks():
    """Each kind of tank and each shape, with formulas and tables."""
    motor = copy.deepcopy(LIQUID)
    motor["tanks"] = [
        {
            **_TANK,
            "name": "Mass flow tank",
            "position": 1.0,
            "tank_kind": "MASS_FLOW",
            "tank_shape": "CYLINDER",
            "radius": 0.05,
            "height": 0.4,
            "spherical_caps": True,
            "initial_liquid_mass": 1.5,
            "initial_gas_mass": 0.001,
            "liquid_mass_flow_rate_in": 0.0,
            "gas_mass_flow_rate_in": 0.0,
            "liquid_mass_flow_rate_out": {
                "expression": "0.4 + 0.05 * cos(pi * t / 3)"
            },
            "gas_mass_flow_rate_out": [[0.0, 0.0], [3.0, 0.0]],
            "liquid": {
                "name": "nitrous oxide",
                "density": {"expression": "1000 - 0.5 * (T - 273.15)"},
            },
            "temperature": [[0.0, 280.0], [3.0, 270.0]],
            "pressure": 3e6,
        },
        {
            **_TANK,
            "name": "Level tank",
            "position": 0.5,
            "tank_kind": "LEVEL",
            "tank_shape": "PROFILE",
            "profile": [[0.0, 0.0], [0.02, 0.04], [0.3, 0.04], [0.32, 0.0]],
            "liquid_height": {"expression": "0.25 * (1 - t / 3) + 0.01"},
        },
        {
            **_TANK,
            "name": "Ullage tank",
            "position": 0.2,
            "tank_kind": "ULLAGE",
            "tank_shape": "SPHERE",
            "radius": 0.06,
            "discretize": 50,
            "ullage": [[0.0, 0.0001], [3.0, 0.0008]],
            "liquid": {
                "name": "ethanol",
                "density": [
                    [270, 1e5, 800],
                    [300, 1e5, 780],
                    [270, 5e6, 805],
                    [300, 5e6, 785],
                ],
            },
            "temperature": 285.0,
        },
        {
            **_TANK,
            "name": "Mass tank",
            "position": -0.1,
            "tank_kind": "MASS",
            "geometry": [[[0.0, 0.1], 0.04], [[0.1, 0.3], 0.05]],
            "liquid_mass": [[0.0, 0.5], [3.0, 0.1]],
            "gas_mass": 0.001,
        },
    ]
    return _with_motor(motor)


def _thrust_expression():
    case = _calisto()
    case["motor"]["thrust_from"] = {
        "kind": "expression",
        "text": "2200 if t < 3 else 2200 - 1000 * (t - 3) + sin(t) * 10",
    }
    case["motor"]["thrust_source"] = []
    return case


_TRIGGER = (
    "def trigger(context):\n"
    "    return context.state.vz < 0 and context.height_agl < 800\n"
)


def _custom_site_fins_and_drag():
    """A custom atmosphere, a gravity table, a wind gust and a date with
    an offset; an elliptical fin set, two free-form fins and four
    trapezoidal fins one by one; a drag expression; a parachute triggered
    by code; the three eccentricities."""
    case = _calisto()
    case["environment"].update(
        {
            "date": "2026-06-01T12:30:00-06:00",
            "timezone": "America/Denver",
            "gravity": [[0.0, 9.81], [5000.0, 9.795], [30000.0, 9.72]],
            "wind_gust": {"wind_gust_x": 1.5, "wind_gust_y": -0.5},
            "atmosphere": {
                "kind": "custom",
                "pressure": [
                    [0, 101325.0],
                    [2000, 79495.0],
                    [10000, 26436.0],
                    [30000, 1197.0],
                ],
                "temperature": 288.15,
                "wind_u": [[0, 2.0], [1500, 6.0], [5000, 12.0]],
                "wind_v": -3.0,
            },
        }
    )
    rocket = case["rocket"]
    rocket["power_off_drag"] = {
        "expression": "0.45 + 0.1 * M**2 if M < 1 else "
        "0.55 * exp(-(M - 1) / 2)"
    }
    rocket["power_on_drag"] = {
        "points": [[0.0, 0.42], [0.5, 0.41], [0.9, 0.48], [2.0, 0.45]]
    }
    parts = rocket["parts"]
    parts[1] = {
        "id": "fins",
        "name": "Fins",
        "kind": "fins",
        "fins_kind": "elliptical",
        "n": 3,
        "root_chord": 0.12,
        "span": 0.1,
        "position": -1.04,
        "cant_angle": 0.5,
    }
    parts[2:2] = [
        {
            "id": "canards",
            "name": "Canards",
            "kind": "fins",
            "fins_kind": "free_form",
            "n": 2,
            "shape_points": [[0, 0], [0.04, 0.05], [0.08, 0.05], [0.1, 0]],
            "position": 0.6,
            "cant_angles": [1.0, -1.0],
        },
        {
            "id": "strakes",
            "name": "Strakes",
            "kind": "fins",
            "fins_kind": "trapezoidal",
            "n": 4,
            "root_chord": 0.2,
            "tip_chord": 0.2,
            "span": 0.01,
            "position": -0.2,
            "sweep_angle": 10.0,
            "radii": [0.0635, None, 0.07, None],
        },
    ]
    parts[-1] = {
        **parts[-1],
        "radius": 1.5,
        "porosity": 0.05,
        "trigger": {"kind": "code", "code": _TRIGGER},
    }
    rocket["eccentricity"] = {
        "cm": [0.001, 0.0],
        "cp": [0.0, 0.002],
        "thrust": [0.0005, 0.0],
    }
    return case


_CONTROLLER = (
    "GAIN = 0.5\n\n\n"
    "def controller(context):\n"
    "    level = GAIN if context.state.vz > 0 else 0.0\n"
    "    context.controls.air_brakes.deployment_level = level\n"
    "    context.record(level=level)\n"
)


def _brakes_controller_and_events():
    """Air brakes moved by a controller switched on at burnout and off by
    a condition in code; an event that switches the controller off by its
    code name, and one found at its exact time."""
    case = _calisto()
    case["rocket"]["parts"] += [
        {
            "id": "brakes",
            "name": "Air brakes",
            "kind": "air_brakes",
            "drag_coefficient_curve": {
                "points": [
                    [0.0, 0.0, 0.0],
                    [0.0, 2.0, 0.0],
                    [1.0, 0.0, 0.6],
                    [1.0, 2.0, 0.6],
                ]
            },
        },
        {
            "id": "ctrl",
            "name": "Brake controller",
            "kind": "controller",
            "controller_kind": "sampled",
            "sampling_rate": 20,
            "memory": {"count": 0.0},
            "outputs": ["level"],
            "enable_on": {"kind": "burnout"},
            "disable_on": {
                "kind": "code",
                "code": "def condition(context):\n"
                "    return context.state.vz < 0\n",
            },
            "code": _CONTROLLER,
        },
    ]
    case["flight"]["events"] = [
        {
            "id": "ev-stop",
            "name": "Stop braking",
            "trigger": {"kind": "time", "time": 8.0},
            "trigger_only_once": True,
            "code": (
                "def callback(context):\n"
                "    context.commands.disable_event(parts.brake_controller)\n"
            ),
        },
        {
            "id": "ev-mark",
            "name": "Marker",
            "trigger": {"kind": "condition"},
            "exact_time": {"solver": "brentq", "target": 1000.0},
            "trigger_only_once": True,
            "code": (
                "def trigger(context):\n"
                "    return context.height_agl > 1000\n\n\n"
                "def crossing(context):\n"
                "    return context.height_agl\n\n\n"
                "def callback(context):\n"
                "    context.record(t=context.time)\n"
            ),
        },
    ]
    return case


def _surfaces_sensors_and_effectors():
    """Generic surfaces of both models, control fins, the four sensors,
    the two effectors, a continuous controller and a model of the whole
    rocket."""
    case = _calisto()
    parts = case["rocket"]["parts"]
    parts[1]["cant_angle"] = 0.5
    parts += [
        {
            "id": "canard",
            "name": "Canard",
            "kind": "generic_surface",
            "reference_area": 0.01,
            "reference_length": 0.1,
            "coefficients": {
                "cl": {
                    "variables": ["mach", "deflection"],
                    "points": [
                        [0, -0.2, 0.0],
                        [0, 0.2, 0.0],
                        [2, -0.2, -0.01],
                        [2, 0.2, 0.01],
                    ],
                    "interpolation": "linear",
                    "extrapolation": "constant",
                },
                "cA": {"expression": "0.01 + 0.002 * mach**2"},
                "cN": {"expression": "0.5 * alpha"},
                "cm": {"expression": "2 * 0"},
            },
            "position": 0.5,
            "controls": ["deflection"],
            "control_defaults": {"deflection": 0.05},
            "control_limits": {"deflection": [-0.2, 0.2]},
        },
        {
            "id": "body-lift",
            "name": "Body lift",
            "kind": "generic_surface",
            "reference_area": 0.01,
            "reference_length": 0.1,
            "coefficients": {
                "cN_alpha": {
                    "variables": ["mach"],
                    "points": [[0.0, 0.2], [1.0, 0.3]],
                },
                "cm_alpha": -0.1,
                "cA_0": 0.02,
            },
            "linear": True,
            "axisymmetric": True,
            "position": [0.0, 0.0, 0.3],
        },
        {
            "id": "tail-fins",
            "name": "Tail fins",
            "kind": "control_fins",
            "fins": "fins",
            "hinge_position": 0.25,
            "deflection_limits": [-0.2, 0.2],
        },
        {
            "id": "gimbal",
            "name": "Gimbal",
            "kind": "thrust_effector",
            "controls": ["pitch"],
            "control_limits": {"pitch": [-0.1, 0.1]},
            "code": (
                "def thrust_and_nozzle(thrust, nozzle, pitch, conditions):\n"
                "    return thrust, nozzle\n"
            ),
        },
        {
            "id": "thruster",
            "name": "Roll thruster",
            "kind": "force_effector",
            "controls": ["firing"],
            "position": -0.5,
            "angular_position": 30.0,
            "radius": 0.0635,
            "code": (
                "def force_and_moment(firing, conditions):\n"
                "    return (0.0, 0.0, 0.0), (0.0, 0.0, 0.0)\n"
            ),
        },
        {
            "id": "baro",
            "name": "Barometer",
            "kind": "sensor",
            "sensor_kind": "barometer",
            "position": 0.3,
            "sampling_rate": 10,
            "settings": {"measurement_range": [20000, 110000]},
        },
        {
            "id": "imu",
            "name": "IMU",
            "kind": "sensor",
            "sensor_kind": "accelerometer",
            "position": [0.0, 0.01, 0.3],
            "sampling_rate": 10,
            "settings": {
                "orientation": [0.0, 90.0, 0.0],
                "consider_gravity": True,
            },
        },
        {
            "id": "gyro",
            "name": "Gyro",
            "kind": "sensor",
            "sensor_kind": "gyroscope",
            "position": 0.3,
            "sampling_rate": 10,
            "settings": {"constant_bias": [0.0, 0.01, 0.0]},
        },
        {
            "id": "gps",
            "name": "GPS",
            "kind": "sensor",
            "sensor_kind": "gnss",
            "position": 0.3,
            "sampling_rate": 5,
        },
        {
            "id": "damper",
            "name": "Roll damper",
            "kind": "controller",
            "controller_kind": "continuous",
            "code": "def law(states, controls, conditions):\n    return {}\n",
        },
    ]
    case["rocket"]["aerodynamics"] = {
        "kind": "coefficients",
        "coefficients": {"cD": {"expression": "0.01 + 0 * mach"}},
        "position": 0.0,
    }
    return case


def _from_a_state():
    case = _calisto()
    case["flight"].update(
        {
            "start": {
                "kind": "state",
                "time": 1.0,
                "position": [0.0, 0.0, 20.0],
                "velocity": [0.0, 3.0, 60.0],
                "attitude": {"inclination": 85.0, "heading": 10.0, "roll": 5},
                "rates": [0.0, 0.0, 0.1],
            },
            "max_time_step": 0.5,
            "rtol": 1e-7,
            "atol": 1e-4,
            "ode_solver": "DOP853",
        }
    )
    return case


def _profile(source: dict) -> dict:
    """A fetched profile, as the engine keeps it, made up."""
    heights = [1400.0 + 250.0 * k for k in range(120)]
    return {
        "fetched_at": "2026-12-01T10:03:00Z",
        "valid_for": {
            "date": "2026-12-02T18:00:00Z",
            "latitude": 32.99,
            "longitude": -106.97,
        },
        "pressure": [
            [h, 101325.0 * (1 - 2.25577e-5 * h) ** 5.25588] for h in heights
        ],
        "temperature": [[h, 288.15 - 0.0065 * min(h, 11000)] for h in heights],
        "wind_u": [[h, 3.0 + 0.001 * h] for h in heights],
        "wind_v": [[h, -1.0 - 0.0005 * h] for h in heights],
        "source": source,
    }


def _fetched_forecast():
    case = _calisto()
    case["environment"]["date"] = "2026-12-02T18:00:00Z"
    case["environment"]["atmosphere"] = {
        "kind": "forecast",
        "model": "GFS",
        "resolved": _profile({"kind": "forecast", "model": "GFS"}),
    }
    return case


def _fetched_reanalysis():
    case = _calisto()
    case["environment"]["date"] = "2026-12-02T18:00:00Z"
    case["environment"]["atmosphere"] = {
        "kind": "reanalysis",
        "file": {"name": "era5.nc"},
        "dictionary": "ECMWF",
        "resolved": _profile({"kind": "reanalysis"}),
    }
    return case


CASES = {
    "calisto": _calisto,
    "hybrid": lambda: _with_motor(HYBRID),
    "liquid": lambda: _with_motor(LIQUID),
    "liquid with each kind of tank": _liquid_tanks,
    "generic": lambda: _with_motor(GENERIC),
    "thrust expression": _thrust_expression,
    "custom site, fins and drag": _custom_site_fins_and_drag,
    "brakes, controller and events": _brakes_controller_and_events,
    "surfaces, sensors and effectors": _surfaces_sensors_and_effectors,
    "start from a state": _from_a_state,
    "fetched forecast": _fetched_forecast,
    "fetched reanalysis": _fetched_reanalysis,
}


# ---- the notebook gives the engine's numbers ----


# What is compared, read the same way from the engine's objects and the
# notebook's.
_NUMBERS = """{
    "total_impulse": float(motor.total_impulse),
    "burn_start": float(motor.burn_time[0]),
    "burn_out": float(motor.burn_time[1]),
    "propellant_mass": float(motor.propellant_mass(0)),
    "total_mass": float(rocket.total_mass(0)),
    "static_margin": float(rocket.static_margin(0)),
    "apogee": float(flight.apogee),
    "apogee_time": float(flight.apogee_time),
    "impact_velocity": float(flight.impact_velocity),
}"""


def _engine_numbers(case: dict) -> dict:
    built = build_case(FlightCase(**case), solve=True)
    names = {
        "motor": built.motor,
        "rocket": built.rocket,
        "flight": built.flight,
    }
    return eval(_NUMBERS, names)  # noqa: S307 - our own text


def _notebook_numbers(source: str, folder) -> dict:
    """Run ``source`` in a fresh Python that cannot import the engine:
    isolated (``-I``), from an empty folder."""
    probe = (
        "\n\nimport importlib.util as _util\n"
        "assert _util.find_spec('engine') is None\n"
        "import json as _json\n"
        f"print('@@' + _json.dumps({_NUMBERS}))\n"
    )
    done = subprocess.run(
        [sys.executable, "-I", "-c", source + probe],
        cwd=folder,
        capture_output=True,
        text=True,
        timeout=600,
    )
    assert done.returncode == 0, done.stderr[-4000:]
    (line,) = [
        line for line in done.stdout.splitlines() if line.startswith("@@")
    ]
    return json.loads(line[2:])


@pytest.mark.parametrize("name", list(CASES))
def test_the_notebook_gives_the_engines_numbers(name, sidecar, tmp_path):
    case = CASES[name]()
    cells = _cells(case)
    assert [cell.problems for cell in cells] == [[]] * 5
    ours = _engine_numbers(case)
    theirs = _notebook_numbers(_source(cells), tmp_path)
    for key, value in ours.items():
        assert theirs[key] == pytest.approx(value, rel=1e-9, abs=0), key


# ---- the cells ----


def test_the_five_cells_come_in_order_with_their_titles():
    cells = _cells(_calisto())
    assert [cell.stage for cell in cells] == STAGES
    assert [cell.title for cell in cells] == TITLES
    assert all(cell.code and not cell.problems for cell in cells)


def test_a_stage_not_given_has_no_code_and_no_problems():
    cells = _cells({"motor": _calisto()["motor"], "flight": None})
    assert [(cell.code is None, cell.problems) for cell in cells] == [
        (False, []),
        (True, []),
        (False, []),
        (True, []),
        (True, []),
    ]
    assert cells[0].code == "from rocketpy import SolidMotor"


def test_nothing_given_is_five_empty_cells():
    cells = _cells({})
    assert [(cell.code, cell.problems) for cell in cells] == [(None, [])] * 5


def test_the_rocket_is_written_without_its_motor():
    cells = _cells({"rocket": _calisto()["rocket"]})
    assert "rocket.add_motor(motor, position=-1.255)" in cells[3].code
    assert cells[0].code == "from rocketpy import Rocket"


def test_each_stage_that_does_not_validate_has_its_own_problems():
    case = _calisto()
    case["motor"]["grain_number"] = 0
    case["rocket"]["parts"][0]["shape"] = "blob"
    del case["flight"]["rail_length"]
    cells = _cells(case)
    placed = [
        [(p.stage, p.part, p.field) for p in cell.problems] for cell in cells
    ]
    assert placed == [
        [],
        [],
        [("motor", None, "grain_number")],
        [("rocket", "nose", "shape")],
        [("flight", None, "rail_length")],
    ]
    assert [cell.code is None for cell in cells] == [
        False,
        False,
        True,
        True,
        True,
    ]


def test_the_problems_are_those_a_whole_case_gives():
    """The same words, on the same places, as ``/cases/check`` gives for
    a case that does not validate."""
    case = _calisto()
    case["motor"]["grain_number"] = 0
    alone = _cells({"motor": case["motor"]})[2].problems
    resp = client.post("/cases/check", json=case)
    assert resp.status_code == 422
    assert [p.model_dump() for p in alone] == resp.json()["problems"]


def test_the_setup_imports_only_what_the_cells_with_code_use():
    case = _custom_site_fins_and_drag()
    case["motor"]["grain_number"] = 0
    setup = _cells(case)[0].code
    assert "SolidMotor" not in setup
    assert setup.startswith("import math\nfrom datetime import")
    assert "from types import SimpleNamespace" in setup


def test_the_cells_share_their_variables_and_end_with_the_flight():
    cells = _cells(_calisto())
    assert cells[1].code.startswith("environment = Environment(")
    assert cells[2].code.startswith("motor = SolidMotor(")
    assert cells[3].code.startswith("rocket = Rocket(")
    assert cells[4].code.startswith("flight = Flight(")
    assert cells[4].code.endswith(")")


def test_the_written_lines_fit_in_79_columns():
    """Every line the engine writes; the user's code is as it was
    written."""
    for make in CASES.values():
        for line in _source(_cells(make())).splitlines():
            assert len(line) <= 79, line


def test_a_long_expression_is_wrapped_before_its_operators():
    case = _calisto()
    case["rocket"]["power_off_drag"] = {
        "expression": "0.45 + 0.1 * M**2 + 0.01 * M**3 if M < 1 else "
        "0.55 * exp(-(M - 1) / 2) + 0.02 * sin(M) + 0.001 * cos(M)"
    }
    assert _cells(case)[3].code.startswith(
        "def power_off_drag(M):\n"
        "    return (\n"
        "        0.45 + 0.1 * M**2 + 0.01 * M**3 if M < 1 else 0.55\n"
        "        * math.exp(-(M - 1) / 2) + 0.02 * math.sin(M) + "
        "0.001 * math.cos(M)\n"
        "    )\n"
    )


def test_inline_data_is_wrapped_with_several_rows_a_line():
    source = _cells(_fetched_forecast())[1].code
    assert "pressure=[\n        [1400.0, " in source
    assert "], [1650.0, " in source
    # 120 rows in each of the four tables, two rows a line.
    assert len(source.splitlines()) < 4 * 120 / 2 + 30


def test_an_expression_is_the_function_it_computes():
    cells = _cells(_thrust_expression())
    assert cells[0].code.startswith("import math\n")
    assert (
        "def thrust(t):\n"
        "    return 2200 if t < 3 else 2200 - 1000 * (t - 3) + "
        "math.sin(t) * 10\n"
    ) in cells[2].code
    assert "    thrust_source=thrust,\n" in cells[2].code


def test_the_users_code_is_pasted_as_written():
    cells = _cells(_brakes_controller_and_events())
    rocket, flight = cells[3].code, cells[4].code
    assert "# Brake controller\n" + _CONTROLLER.strip() in rocket
    assert "brake_controller_disable_on = condition" in rocket
    assert "parts.brake_controller = Controller(" in rocket
    assert "events.stop_braking = Event(\n    callback," in flight
    assert "custom_events=[events.stop_braking, events.marker]" in flight


def test_a_case_with_code_is_written_outside_the_sidecar(monkeypatch):
    """Nothing is run, so the hosted engine writes it too."""
    monkeypatch.delenv("SIDECAR_MODE", raising=False)
    cells = _cells(_brakes_controller_and_events())
    assert all(not cell.problems for cell in cells)
    assert "def controller(context):" in cells[3].code


# ---- what was given is written ----


def test_a_value_given_is_written_even_when_it_is_rocketpys_default():
    case = _calisto()
    case["flight"].update({"inclination": 80.0, "heading": 90.0})
    flight = _cells(case)[4].code
    assert "    inclination=80.0,\n" in flight
    assert "    heading=90.0,\n" in flight


def test_a_value_not_given_is_left_out_when_it_is_rocketpys_default():
    case = _calisto()
    del case["flight"]["inclination"], case["flight"]["heading"]
    flight = _cells(case)[4].code
    assert "inclination=" not in flight and "heading=" not in flight


def test_an_explicit_null_is_not_given():
    case = _calisto()
    case["rocket"]["parts"][0]["power"] = None
    case["environment"]["date"] = None
    cells = _cells(case)
    assert "power=" not in cells[3].code and "date=" not in cells[1].code


def test_a_value_given_inside_a_part_is_written_even_when_it_is_the_default():
    case = _calisto()
    fins, drogue = case["rocket"]["parts"][1], case["rocket"]["parts"][4]
    fins["cant_angle"] = 0.0
    drogue["lag"] = 0.0
    rocket = _cells(case)[3].code
    assert "    cant_angle=0.0,\n" in rocket
    assert "    lag=0.0,\n" in rocket
    del fins["cant_angle"], drogue["lag"]
    rocket = _cells(case)[3].code
    assert "cant_angle=" not in rocket and "lag=0.0" not in rocket


# ---- what cannot be written ----


@pytest.mark.parametrize(
    "atmosphere, written",
    [
        (
            {"kind": "forecast", "model": "GFS"},
            'set_atmospheric_model(type="Forecast", file="GFS")',
        ),
        (
            {"kind": "ensemble", "model": "GEFS", "ensemble_member": 3},
            "environment.select_ensemble_member(3)",
        ),
        (
            {"kind": "sounding", "url": "https://weather.uwyo.edu/x"},
            'type="wyoming_sounding",\n    file="https://weather.uwyo.edu/x"',
        ),
    ],
)
def test_an_atmosphere_not_fetched_is_written_as_rocketpy_fetches_it(
    atmosphere, written
):
    """Not run here: it needs the network."""
    environment = {**_calisto()["environment"], "atmosphere": atmosphere}
    environment["date"] = "2026-06-01T12:00:00"
    (cell,) = [
        cell
        for cell in _cells({"environment": environment})
        if cell.stage == "environment"
    ]
    assert not cell.problems and written in cell.code


def test_an_atmosphere_read_from_a_file_not_fetched_is_a_problem():
    environment = {
        **_calisto()["environment"],
        "date": "2026-06-01T12:00:00",
        "atmosphere": {
            "kind": "reanalysis",
            "file": {"name": "era5.nc"},
            "dictionary": "ECMWF",
        },
    }
    cell = _cells({"environment": environment})[1]
    assert cell.code is None
    ((field, message),) = [(p.field, p.message) for p in cell.problems]
    assert field == "atmosphere" and "'era5.nc'" in message


def test_code_without_the_function_it_must_define_is_a_problem():
    case = _brakes_controller_and_events()
    case["flight"]["events"][1]["code"] = "def callback(context):\n    pass\n"
    cells = _cells(case)
    assert cells[4].code is None
    assert [(p.part, p.field, p.message) for p in cells[4].problems] == [
        ("ev-mark", "code", "Marker must define a function named `trigger`."),
        (
            "ev-mark",
            "code",
            "Marker must define a function named `crossing`.",
        ),
    ]
    assert cells[3].code is not None


def test_code_that_does_not_compile_is_a_problem():
    case = _brakes_controller_and_events()
    case["rocket"]["parts"][-1]["code"] = "def controller(context)\n    pass\n"
    (found,) = _cells(case)[3].problems
    assert (found.part, found.field, found.message) == (
        "ctrl",
        "code",
        "Brake controller, line 1: expected ':'.",
    )


def test_code_binding_a_name_of_the_notebook_is_a_problem():
    case = _brakes_controller_and_events()
    case["flight"]["events"][0]["code"] = (
        "import numpy as np\n"
        "motor = None\n\n\n"
        "def callback(context):\n    pass\n"
    )
    (found,) = _cells(case)[4].problems
    assert (found.part, "`motor`" in found.message) == ("ev-stop", True)


def test_two_pieces_of_code_that_would_share_a_name_are_a_problem():
    """In the engine each piece has its own names; in a notebook they
    share them, and the controller would read the event's ``GAIN``."""
    case = _brakes_controller_and_events()
    case["flight"]["events"][0][
        "code"
    ] = "GAIN = 2\n\n\ndef callback(context):\n    pass\n"
    (found,) = _cells(case)[4].problems
    assert (found.part, found.field) == ("ev-stop", "code")
    assert "`GAIN`" in found.message


def test_names_the_users_code_defines_are_not_given_to_the_notebooks():
    case = _thrust_expression()
    case["rocket"]["parts"][-1]["trigger"] = {
        "kind": "code",
        "code": "thrust = 1\n\n\n" + _TRIGGER,
    }
    motor = _cells(case)[2].code
    assert "def thrust_2(t):" in motor and "thrust_source=thrust_2" in motor


# ---- the route ----


def test_the_route_answers_with_the_cells():
    resp = client.post(
        "/cases/python",
        json={"motor": None, "rocket": _calisto()["rocket"]},
    )
    assert resp.status_code == 200
    cells = resp.json()["cells"]
    assert [cell["stage"] for cell in cells] == STAGES
    assert [cell["title"] for cell in cells] == TITLES
    assert cells[2] == {
        "stage": "motor",
        "title": "Motor",
        "code": None,
        "problems": [],
    }
    assert cells[3]["code"].startswith("rocket = Rocket(")


def test_the_route_answers_a_stage_that_does_not_validate_with_200():
    case = _calisto()
    case["motor"]["grain_number"] = 0
    resp = client.post("/cases/python", json=case)
    assert resp.status_code == 200
    motor = resp.json()["cells"][2]
    assert motor["code"] is None
    assert motor["problems"][0]["field"] == "grain_number"


def test_the_route_answers_a_case_with_code_outside_the_sidecar(
    monkeypatch,
):
    monkeypatch.delenv("SIDECAR_MODE", raising=False)
    assert os.getenv("SIDECAR_MODE") is None
    resp = client.post("/cases/python", json=_brakes_controller_and_events())
    assert resp.status_code == 200
    assert all(not cell["problems"] for cell in resp.json()["cells"])
