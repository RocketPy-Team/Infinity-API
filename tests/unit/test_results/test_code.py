"""Help with code written for a rocket: the parts' code names and their
clashes, what each kind of code defines and can use, templates that pass
the check and that RocketPy builds, and a body as loose as an unfinished
rocket. Nothing here is flown."""

import copy

import pytest
from pydantic import ValidationError
from rocketpy import (
    ContinuousController,
    Controller,
    ForceEffector,
    ThrustEffector,
)

from engine.builders.code import CodeScope
from engine.builders.rocket import build_rocket
from engine.results.code import CodeRequest, code_help
from engine.specs.common import code_name
from engine.specs.rocket import RocketSpec
from tests.unit.test_builders.test_rocket import (
    AIR_BRAKES,
    DROGUE,
    FINS,
    NOSE,
    TAIL,
    TAIL_FINS,
    THRUST_EFFECTOR,
    motor,  # noqa: F401 - a fixture
    sidecar,  # noqa: F401 - a fixture
)
from tests.unit.test_specs.calisto import CALISTO_CASE

ROCKET = CALISTO_CASE["rocket"]

BAROMETER = {
    "id": "baro",
    "name": "Barometer",
    "kind": "sensor",
    "sensor_kind": "barometer",
    "position": 0.0,
    "sampling_rate": 50,
}
IMU = {
    "id": "imu",
    "name": "Nose IMU",
    "kind": "sensor",
    "sensor_kind": "accelerometer",
    "position": 0.5,
    "sampling_rate": 100,
}
GYRO = {**IMU, "id": "gyro", "name": "Gyro", "sensor_kind": "gyroscope"}
GPS = {**IMU, "id": "gps", "name": "GPS", "sensor_kind": "gnss"}
SURFACE = {
    "id": "canard",
    "name": "Canard",
    "kind": "generic_surface",
    "reference_area": 0.01,
    "reference_length": 0.1,
    "coefficients": {"cl": 0.0},
    "controls": ["delta"],
    "control_limits": {"delta": [-0.3, 0.3]},
}
THRUSTER = {
    "id": "thruster",
    "name": "Roll thruster",
    "kind": "force_effector",
    "controls": ["firing"],
    "code": "",
}
CONTROLLER = {
    "id": "ctrl",
    "name": "Apogee controller",
    "kind": "controller",
    "controller_kind": "sampled",
    "sampling_rate": 10,
    "memory": {"peak": 0.0, "mode": "climb"},
    "outputs": ["level"],
    "code": "",
}
GUIDANCE = {
    "id": "guide",
    "name": "Guidance",
    "kind": "controller",
    "controller_kind": "sampled",
    "sampling_rate": 5,
    "outputs": ["setpoint", "phase"],
    "code": "",
}
ROLL = {
    "id": "roll",
    "name": "Roll controller",
    "kind": "controller",
    "controller_kind": "continuous",
    "states": ["integral"],
    "code": "",
}


def _help(parts, part=None, what=None, code=""):
    body = {"parts": copy.deepcopy(list(parts)), "code": code}
    if part is not None:
        body["part"] = part
    if what is not None:
        body["what"] = what
    return code_help(CodeRequest(**body))


def _checked(parts, part, what=None):
    """The template for ``part``, after checking it has no problems."""
    template = _help(parts, part, what).template
    assert _help(parts, part, what, template).problems == []
    return template


def _build(motor, parts):
    spec = RocketSpec(**{**ROCKET, "parts": list(parts)})
    return build_rocket(spec, motor, CodeScope())


# Code names


def test_code_names_by_rocketpys_rule():
    parts = [
        {"id": "a", "name": "Air Brakes", "kind": "air_brakes"},
        {"id": "b", "name": "TVCGimbal", "kind": "thrust_effector"},
        {"id": "c", "name": "Fin #2 (left)", "kind": "fins"},
        {"id": "d", "name": "", "kind": "nose"},
        {"id": "e", "kind": "tail"},
    ]
    found = _help(parts)
    assert found.code_names == {
        "a": "air_brakes",
        "b": "tvc_gimbal",
        "c": "fin_2_left",
        "d": None,
        "e": None,
    }
    assert (found.clashes, found.functions, found.template, found.names) == (
        [],
        [],
        None,
        [],
    )


def test_code_names_two_parts_share():
    parts = [
        {"id": "a", "name": "Apogee controller", "kind": "controller"},
        {"id": "b", "name": "ApogeeController", "kind": "controller"},
        {"id": "c", "name": "apogee_controller", "kind": "parachute"},
        {"id": "d", "name": "Main", "kind": "parachute"},
    ]
    (clash,) = _help(parts).clashes
    assert (clash.code_name, clash.parts) == (
        "apogee_controller",
        ["a", "b", "c"],
    )


def test_the_code_name_is_the_one_rocketpy_gives():
    from rocketpy.tools import snake_case_key

    for name in ("Nose IMU", "TVCGimbal", "2nd stage", "a--b", "Ünïcode x"):
        assert code_name(name) == snake_case_key(name)


# What each kind of code defines


@pytest.mark.parametrize(
    "parts, part, what, functions",
    [
        ([CONTROLLER], "ctrl", None, [("controller(context)", True)]),
        (
            [CONTROLLER],
            "ctrl",
            "enable_on",
            [("condition(context)", True)],
        ),
        (
            [CONTROLLER],
            "ctrl",
            "disable_on",
            [("condition(context)", True)],
        ),
        (
            [ROLL],
            "roll",
            None,
            [
                ("law(states, controls, conditions)", False),
                ("state_derivative(states, controls, conditions)", True),
            ],
        ),
        (
            [{**ROLL, "states": []}],
            "roll",
            "controller",
            [("law(states, controls, conditions)", True)],
        ),
        ([DROGUE], "drogue", None, [("trigger(context)", True)]),
        (
            [THRUST_EFFECTOR],
            "gimbal",
            None,
            [("thrust_and_nozzle(thrust, nozzle, pitch, conditions)", True)],
        ),
        (
            [THRUSTER],
            "thruster",
            "force_effector",
            [("force_and_moment(firing, conditions)", True)],
        ),
        (
            [{**THRUSTER, "controls": []}],
            "thruster",
            None,
            [("force_and_moment(conditions)", True)],
        ),
    ],
)
def test_the_functions_of_each_kind_of_code(parts, part, what, functions):
    found = _help(parts, part, what)
    assert [(f.signature, f.required) for f in found.functions] == functions
    assert all(f.about for f in found.functions)


def test_the_sampling_rate_is_said():
    (function,) = _help([CONTROLLER], "ctrl").functions
    assert function.about.startswith(
        "RocketPy calls it 10 times a second while the controller is on"
    )


# Templates: they pass the check, and RocketPy builds them

ROCKETS = [
    [],
    [NOSE, FINS, TAIL],
    [NOSE, FINS, TAIL, AIR_BRAKES, BAROMETER],
    [NOSE, FINS, TAIL_FINS, TAIL, IMU, GUIDANCE],
    [NOSE, SURFACE, GYRO, GPS],
]


@pytest.mark.parametrize("parts", ROCKETS)
@pytest.mark.parametrize(
    "code_part, what",
    [
        (CONTROLLER, None),
        (CONTROLLER, "enable_on"),
        (CONTROLLER, "disable_on"),
        ({**CONTROLLER, "memory": {}, "outputs": []}, None),
        (ROLL, None),
        ({**ROLL, "states": ["integral", "rate"]}, None),
        ({**ROLL, "states": []}, None),
        (DROGUE, None),
        (THRUST_EFFECTOR, None),
        ({**THRUST_EFFECTOR, "controls": []}, None),
        (THRUSTER, None),
        ({**THRUSTER, "controls": []}, None),
    ],
)
def test_every_template_passes_the_check(parts, code_part, what):
    _checked([*parts, code_part], code_part["id"], what)


def test_the_controller_template_uses_the_rockets_names():
    parts = [NOSE, FINS, TAIL, BAROMETER, AIR_BRAKES, CONTROLLER]
    template = _checked(parts, "ctrl")
    for text in (
        "def controller(context):",
        "pressure = context.sensors.barometer.pressure",
        "context.controls.air_brakes.deployment_level = 0.5",
        'context.memory["peak"] = max(context.memory["peak"], height)',
        "context.outputs.apogee_controller.level = vz",
        "context.record(",
    ):
        assert text in template


def test_a_sampled_controller_template_builds(motor, sidecar):
    parts = [NOSE, FINS, TAIL, BAROMETER, AIR_BRAKES, GUIDANCE, CONTROLLER]
    template = _checked(parts, "ctrl")
    switch = _checked(parts, "ctrl", "enable_on")
    controller = {
        **CONTROLLER,
        "code": template,
        "enabled": False,
        "enable_on": {"kind": "code", "code": switch},
        "disable_on": {
            "kind": "code",
            "code": _checked(parts, "ctrl", "disable_on"),
        },
    }
    guidance = {**GUIDANCE, "code": _checked(parts, "guide")}
    rocket = _build(motor, [*parts[:-2], guidance, controller])
    assert [type(c) for c in rocket.controllers] == [Controller, Controller]


def test_a_continuous_controller_template_builds(motor, sidecar):
    parts = [NOSE, FINS, TAIL_FINS, TAIL, ROLL]
    law = {**ROLL, "code": _checked(parts, "roll")}
    (built,) = _build(motor, [*parts[:-1], law]).continuous_controllers
    assert (type(built), built.states) == (ContinuousController, ("integral",))


def test_effector_templates_build(motor, sidecar):
    parts = [NOSE, FINS, TAIL, THRUST_EFFECTOR, THRUSTER]
    gimbal = {**THRUST_EFFECTOR, "code": _checked(parts, "gimbal")}
    thruster = {**THRUSTER, "code": _checked(parts, "thruster")}
    rocket = _build(motor, [NOSE, FINS, TAIL, gimbal, thruster])
    assert [type(e) for e, _ in rocket.effectors] == [
        ThrustEffector,
        ForceEffector,
    ]


def test_a_trigger_template_builds(motor, sidecar):
    parts = [NOSE, FINS, TAIL, BAROMETER, DROGUE]
    template = _checked(parts, "drogue")
    drogue = {**DROGUE, "trigger": {"kind": "code", "code": template}}
    (parachute,) = _build(motor, [*parts[:-1], drogue]).parachutes
    assert callable(parachute.triggerfunc)


# The names the code can use

FULL = [
    NOSE,
    FINS,
    TAIL_FINS,
    TAIL,
    AIR_BRAKES,
    SURFACE,
    BAROMETER,
    IMU,
    GYRO,
    GPS,
    GUIDANCE,
    CONTROLLER,
    ROLL,
]


def _names(parts, part, what=None):
    return [
        (n.group, n.insert, n.unit) for n in _help(parts, part, what).names
    ]


def test_the_names_of_a_controller():
    names = _names(FULL, "ctrl")
    groups = list(dict.fromkeys(group for group, _, _ in names))
    assert groups == [
        "Controls it can set",
        "Sensors",
        "Flight",
        "Memory",
        "Outputs it shares",
        "Other controllers' outputs",
        "States of continuous controllers",
        "Records and commands",
        "Parts",
        "Other",
    ]
    by_group = {}
    for group, insert, unit in names:
        by_group.setdefault(group, []).append((insert, unit))
    assert by_group["Controls it can set"] == [
        ("context.controls.tail_fins.fin_1", "rad"),
        ("context.controls.tail_fins.fin_2", "rad"),
        ("context.controls.tail_fins.fin_3", "rad"),
        ("context.controls.tail_fins.fin_4", "rad"),
        (
            "context.controls.tail_fins.update(parts.tail_fins.deflections("
            "roll=0.0, pitch=0.0, yaw=0.0))",
            "rad",
        ),
        ("context.controls.air_brakes.deployment_level", None),
        ("context.controls.canard.delta", None),
    ]
    assert by_group["Sensors"] == [
        ("context.sensors.barometer.pressure", "Pa"),
        ("context.sensors.nose_imu.ax", "m/s^2"),
        ("context.sensors.nose_imu.ay", "m/s^2"),
        ("context.sensors.nose_imu.az", "m/s^2"),
        ("context.sensors.gyro.wx", "rad/s"),
        ("context.sensors.gyro.wy", "rad/s"),
        ("context.sensors.gyro.wz", "rad/s"),
        ("context.sensors.gps.latitude", "°"),
        ("context.sensors.gps.longitude", "°"),
        ("context.sensors.gps.altitude", "m"),
    ]
    assert by_group["Memory"][:2] == [
        ('context.memory["peak"]', None),
        ('context.memory["mode"]', None),
    ]
    assert by_group["Outputs it shares"] == [
        ("context.outputs.apogee_controller.level", None)
    ]
    assert by_group["Other controllers' outputs"] == [
        ("context.outputs.guidance.setpoint", None),
        ("context.outputs.guidance.phase", None),
    ]
    assert by_group["States of continuous controllers"] == [
        ("context.state.roll_controller_integral", None)
    ]
    assert ("parts.fins", None) in by_group["Parts"]
    assert ("context.height_agl", "m") in by_group["Flight"]
    assert ("context.state_dot.az", "m/s^2") in by_group["Flight"]
    assert ("np", None) in by_group["Other"]
    assert ("SIX_DOF_DYNAMICS", None) in by_group["Other"]


def test_the_limits_of_a_control_are_said():
    names = {n.insert: n.about for n in _help(FULL, "ctrl").names}
    assert names["context.controls.canard.delta"].endswith(
        "kept within -0.3 to 0.3."
    )
    assert names["context.controls.tail_fins.fin_1"].endswith(
        "kept within -0.2 to 0.2."
    )
    assert "kept within 0 to 1" in (
        names["context.controls.air_brakes.deployment_level"]
    )


def test_one_or_two_fins_are_said_to_be_a_tuple_of_fins(motor):
    """Code reaches a fin set of 1 or 2 fins as the tuple of RocketPy's
    single fins, as the builder registers it."""
    two = {**FINS, "n": 2, "fins_kind": "elliptical"}
    del two["tip_chord"]
    names = {n.insert: n.about for n in _help([two, CONTROLLER], "ctrl").names}
    assert names["parts.fins"] == (
        "A tuple of the RocketPy EllipticalFin built for each fin of "
        "'Fins', in order: parts.fins[0] and parts.fins[1]."
    )
    one = {**two, "n": 1}
    names = {n.insert: n.about for n in _help([one, CONTROLLER], "ctrl").names}
    assert names["parts.fins"].endswith("in order: parts.fins[0].")
    scope = CodeScope()
    spec = RocketSpec(**{**ROCKET, "parts": [NOSE, two]})
    build_rocket(spec, motor, scope)
    assert [type(fin).__name__ for fin in scope.parts.fins] == [
        "EllipticalFin",
        "EllipticalFin",
    ]


def test_every_name_listed_passes_the_check():
    """What the list offers, put in the code, is never a problem."""
    for part, what, head in [
        ("ctrl", None, "def controller(context):"),
        ("guide", None, "def controller(context):"),
        ("drogue", None, "def trigger(context):"),
        ("ctrl", "enable_on", "def condition(context):"),
        (
            "roll",
            None,
            "def law(states, controls, conditions):",
        ),
    ]:
        parts = [*FULL, DROGUE]
        lines = [head]
        for name in _help(parts, part, what).names:
            insert = name.insert.replace("parts.name", "parts.air_brakes")
            lines.append(f"    x = {insert}")
        code = "\n".join(lines) + "\n"
        if part == "roll":
            code += (
                "\ndef state_derivative(states, controls, conditions):\n"
                "    return [0.0]\n"
            )
        assert _help(parts, part, what, code).problems == []


def test_a_continuous_law_gets_what_its_arguments_give():
    names = _names(FULL, "roll")
    inserts = [insert for _, insert, _ in names]
    assert inserts[0] == "states[0]"
    assert "controls.air_brakes.deployment_level" in inserts
    assert "conditions.state.w3" in inserts
    assert "conditions.dynamic_viscosity" in inserts
    assert not any(i.startswith("context.") for i in inserts)
    groups = {group for group, _, _ in names}
    assert {
        "Sensors",
        "Memory",
        "Other controllers' outputs",
    } & groups == set()


def test_an_effector_gets_its_arguments():
    names = _names([*FULL, THRUST_EFFECTOR], "gimbal")
    arguments = [(i, u) for g, i, u in names if g == "Its arguments"]
    assert arguments == [
        ("thrust", "N"),
        ("nozzle", "m"),
        ("pitch", None),
        ("conditions", None),
    ]
    assert not any(i.startswith("context.") for _, i, _ in names)


def test_a_trigger_starts_with_the_flight():
    names = _names([*FULL, DROGUE], "drogue")
    assert names[0][:2] == ("Flight", "context.time")
    assert (
        "Outputs it shares",
        "context.outputs.apogee_controller.level",
        None,
    ) not in names


# Problems


def test_the_problems_of_the_code_come_back_by_line():
    code = (
        "def controller(context):\n"
        "    p = context.sensors.barometer.pressure\n"
        "    context.controls.airbrakes.deployment_level = 1\n"
    )
    (found,) = _help(FULL, "ctrl", code=code).problems
    assert (found.line, found.column, found.severity) == (3, 22, "error")
    assert found.message.startswith("No part has controls named 'airbrakes'")


def test_the_whole_text_has_no_line():
    (found,) = _help(FULL, "ctrl", code="").problems
    assert found.line is None and found.column is None


# A loose body


def test_an_unfinished_rocket_is_helped():
    parts = [
        {"id": "ctrl", "kind": "controller"},
        {"id": "ab", "name": "Air brakes", "kind": "air_brakes"},
        {"id": "fins", "kind": "control_fins", "name": "Canards"},
        {"id": "s", "name": "Sensor", "kind": "sensor"},
        {"id": "x", "name": "Thing"},
    ]
    found = _help(parts, "ctrl")
    assert found.what == "controller"
    assert found.code_names["ctrl"] is None
    inserts = [n.insert for n in found.names]
    assert "context.controls.canards.fin_1" in inserts
    assert "context.sensors.sensor" in inserts
    code = (
        "def controller(context):\n"
        "    context.controls.canards.fin_9 = 1\n"
        "    context.sensors.sensor.anything\n"
        "    parts.thing\n"
    )
    assert _help(parts, "ctrl", code=code).problems == []


def test_unknown_fields_are_ignored():
    parts = [{**CONTROLLER, "colour": "red", "settings": {"a": 1}}]
    found = code_help(
        CodeRequest(parts=parts, part="ctrl", code="", editor="monaco")
    )
    assert found.what == "controller"


@pytest.mark.parametrize(
    "body, field, message",
    [
        (
            {"parts": [CONTROLLER], "part": "nothing"},
            "part",
            "There is no part with the id 'nothing' among the parts.",
        ),
        (
            {"parts": [NOSE], "part": "nose"},
            "part",
            "'Nose cone' holds no code",
        ),
        (
            {"parts": [CONTROLLER], "part": "ctrl", "what": "trigger"},
            "what",
            "'Apogee controller' has no trigger code: its code is "
            "'controller', 'enable_on' or 'disable_on'.",
        ),
        (
            {"parts": [ROLL], "part": "roll", "what": "enable_on"},
            "what",
            "'Roll controller' has no enable on code: its code is "
            "'controller'.",
        ),
        ({"parts": [], "what": "nothing"}, "what", None),
    ],
)
def test_a_piece_of_code_that_is_not_there_is_refused(body, field, message):
    with pytest.raises(ValidationError) as error:
        CodeRequest(**body)
    (found,) = error.value.errors()
    assert found["loc"] == (field,)
    if message is not None:
        assert message in found["msg"]


# Flight events

COAST = {
    "id": "coast",
    "name": "Coast phase",
    "code": "",
    "trigger": {"kind": "burnout"},
    "outputs": ["phase"],
}
GROUND = {
    "id": "ground",
    "name": "Ground proximity",
    "code": "",
    "trigger": {"kind": "condition"},
    "exact_time": {"solver": "brentq", "target": 0.0},
    "memory": {"lowest": 0.0},
}
MAIN = {**DROGUE, "id": "main", "name": "Main"}


def _event_help(parts, events, event, what=None, code=""):
    body = {
        "parts": copy.deepcopy(list(parts)),
        "events": copy.deepcopy(list(events)),
        "event": event,
        "code": code,
    }
    if what is not None:
        body["what"] = what
    return code_help(CodeRequest(**body))


def _event_checked(parts, events, event, what=None):
    template = _event_help(parts, events, event, what).template
    assert _event_help(parts, events, event, what, template).problems == []
    return template


def _with(event, **changes):
    return {**copy.deepcopy(event), **changes}


@pytest.mark.parametrize(
    "event, functions",
    [
        (_with(COAST), [("callback(context)", True)]),
        (
            _with(COAST, trigger={"kind": "condition"}),
            [("trigger(context)", True), ("callback(context)", True)],
        ),
        (
            _with(GROUND),
            [
                ("trigger(context)", True),
                ("crossing(context)", True),
                ("callback(context)", True),
            ],
        ),
        (
            _with(GROUND, exact_time={"solver": "cubic_hermite"}),
            [
                ("trigger(context)", True),
                ("crossing(context)", True),
                ("crossing_rate(context)", True),
                ("callback(context)", True),
            ],
        ),
        (_with(COAST, trigger=None), [("callback(context)", True)]),
    ],
)
def test_the_functions_of_an_event(event, functions):
    found = _event_help([], [event], event["id"])
    assert found.event == event["id"] and found.what == "event"
    assert [(f.signature, f.required) for f in found.functions] == functions
    assert all(f.about for f in found.functions)


def test_the_event_names_and_their_clashes():
    events = [
        COAST,
        _with(GROUND, id="g2", name="GroundProximity"),
        GROUND,
        {"id": "blank", "code": ""},
    ]
    parts = [{**CONTROLLER, "name": "Coast phase"}, NOSE]
    found = code_help(CodeRequest(parts=parts, events=events))
    assert found.event_names == {
        "coast": "coast_phase",
        "g2": "ground_proximity",
        "ground": "ground_proximity",
        "blank": None,
    }
    clashes = {c.code_name: (c.parts, c.events) for c in found.clashes}
    assert clashes == {
        "coast_phase": (["ctrl"], ["coast"]),
        "ground_proximity": ([], ["g2", "ground"]),
    }


EVENTS = [
    _with(COAST),
    _with(COAST, trigger={"kind": "condition"}, memory={"mode": "x"}),
    _with(COAST, trigger={"kind": "time", "time": 3.0}, sampling_rate=10),
    _with(GROUND),
    _with(GROUND, exact_time={"solver": "linear", "target": 20.0}),
    _with(GROUND, exact_time={"solver": "cubic_hermite"}, memory={}),
    _with(COAST, trigger={"kind": "every_check"}, outputs=[]),
]


@pytest.mark.parametrize("parts", ROCKETS)
@pytest.mark.parametrize("event", EVENTS)
@pytest.mark.parametrize("what", [None, "enable_on", "disable_on"])
def test_every_event_template_passes_the_check(parts, event, what):
    _event_checked([*parts, GUIDANCE], [event, COAST], event["id"], what)


def test_event_templates_build(sidecar):  # noqa: F811
    from engine.builders.flight import build_events
    from engine.specs.flight import FlightSpec

    events = []
    for index, event in enumerate(EVENTS):
        event = _with(event, id=f"e{index}", name=f"Event {index}")
        code = _event_checked([NOSE, FINS, TAIL], [event], event["id"])
        switch = _event_checked(
            [NOSE, FINS, TAIL], [event], event["id"], "enable_on"
        )
        events.append(
            {
                **event,
                "code": code,
                "enabled": False,
                "enable_on": {"kind": "code", "code": switch},
            }
        )
    spec = FlightSpec(rail_length=5.2, events=events)
    built = build_events(spec, CodeScope())
    assert [e.name for e in built] == [e["name"] for e in events]
    assert built[3].exact_time_function is not None
    assert built[5].exact_time_config["solver"] == "cubic_hermite"


def test_the_names_of_an_event():
    parts = [*FULL, DROGUE, MAIN]
    found = _event_help(parts, [COAST, GROUND], "ground")
    groups = list(dict.fromkeys(n.group for n in found.names))
    assert groups == [
        "Change the flight",
        "Other events and controllers",
        "Controls it can set",
        "Sensors",
        "Flight",
        "Memory",
        "Controllers' outputs",
        "Other events' outputs",
        "States of continuous controllers",
        "Records and commands",
        "Parts",
        "Other",
    ]
    inserts = [n.insert for n in found.names]
    for insert in (
        "context.commands.terminate_flight()",
        'context.commands.start_flight_phase("coast")',
        "context.commands.set_dynamics(PARACHUTE_DYNAMICS, "
        "parachute=parts.drogue)",
        "context.commands.set_dynamics(PARACHUTE_DYNAMICS, "
        "parachute=parts.main)",
        "context.commands.set_dynamics(SIX_DOF_DYNAMICS)",
        "context.commands.activate_surface(parts.canard)",
        "context.commands.deactivate_surface(parts.canard)",
        "context.commands.enable_event(events.coast_phase)",
        "context.commands.disable_event(parts.apogee_controller)",
        'context.memory["lowest"]',
        "context.outputs.guidance.setpoint",
        "context.outputs.coast_phase.phase",
        "context.commands.disable()",
    ):
        assert insert in inserts
    # Neither itself nor a continuous controller is turned on or off.
    assert not any("ground_proximity" in i for i in inserts)
    assert not any("enable_event(parts.roll_controller)" in i for i in inserts)


def test_every_name_listed_for_an_event_passes_the_check():
    parts = [*FULL, DROGUE]
    events = [COAST, _with(GROUND, outputs=["drift"])]
    for what, head in [
        (None, "def callback(context):"),
        ("enable_on", "def condition(context):"),
    ]:
        lines = [
            "def trigger(context):\n    return True\n",
            "def crossing(context):\n    return 0.0\n",
            head,
        ]
        for name in _event_help(parts, events, "ground", what).names:
            insert = name.insert.replace("parts.name", "parts.air_brakes")
            lines.append(f"    x = {insert}")
        code = "\n".join(lines) + "\n"
        if what is not None:
            code = "\n".join(lines[2:]) + "\n"
        assert _event_help(parts, events, "ground", what, code).problems == []


def test_controllers_list_the_events_outputs():
    names = _names(FULL, "ctrl")
    assert "Events' outputs" not in {group for group, _, _ in names}
    found = code_help(
        CodeRequest(parts=FULL, events=[COAST], part="ctrl", code="")
    )
    assert [
        (n.group, n.insert)
        for n in found.names
        if n.group == "Events' outputs"
    ] == [("Events' outputs", "context.outputs.coast_phase.phase")]


def test_a_function_the_settings_leave_out_is_said():
    code = (
        "def trigger(context):\n    return True\n\n"
        "def crossing_rate(context):\n    return 0.0\n\n"
        "def callback(context):\n    pass\n"
    )
    found = _event_help([], [COAST], "coast", code=code)
    assert [(p.line, p.severity) for p in found.problems] == [
        (1, "warning"),
        (4, "warning"),
    ]
    assert found.problems[0].message.startswith(
        "`trigger` is not used: this event fires at burnout."
    )
    found = _event_help(
        [],
        [_with(GROUND, exact_time={"solver": "linear"})],
        "ground",
        code=code.replace("crossing_rate", "crossing"),
    )
    # With a search that is not cubic Hermite, crossing_rate is not used.
    assert found.problems == []


def test_what_a_command_takes_is_checked():
    parts = [*FULL, DROGUE]
    code = (
        "def callback(context):\n"
        "    context.commands.activate_surface(parts.nose_cone)\n"
        "    context.commands.deactivate_surface(parts.canard)\n"
        "    context.commands.enable_event(parts.roll_controller)\n"
        "    context.commands.disable_event(events.coast_phase)\n"
        "    context.commands.enable_event(parts.guidance)\n"
        '    context.commands.enable_event("Coast phase")\n'
        "    context.commands.set_dynamics(\n"
        "        PARACHUTE_DYNAMICS, parachute=parts.barometer)\n"
        "    context.commands.set_dynamics(\n"
        "        PARACHUTE_DYNAMICS, parachute=parts.drogue)\n"
        "    events.nothing\n"
    )
    found = _event_help(parts, [COAST, GROUND], "coast", code=code)
    assert [(p.line, p.message) for p in found.problems] == [
        (
            2,
            "`activate_surface` takes a generic surface, and 'Nose cone' is "
            "a nose cone.",
        ),
        (
            4,
            "`enable_event` takes a flight event or a sampled controller, and "
            "'Roll controller' is a continuous controller, which acts at "
            "every instant and cannot be turned on or off.",
        ),
        (
            7,
            "`enable_event` takes the object itself, not its name as text: "
            "events.<code name>, or parts.<code name> of a sampled "
            "controller.",
        ),
        (
            9,
            "`set_dynamics` takes a parachute as parachute=, and 'Barometer' "
            "is a sensor.",
        ),
        (
            12,
            "The flight has no event with the code name 'nothing'. The code "
            "names are: coast_phase, ground_proximity.",
        ),
    ]


def test_an_events_functions_share_its_memory():
    code = (
        "def trigger(context):\n"
        '    context.memory["seen"] = True\n'
        "    return True\n\n"
        "def callback(context):\n"
        '    context.record(seen=context.memory["seen"])\n'
        '    context.record(other=context.memory["other"])\n'
    )
    event = _with(COAST, trigger={"kind": "condition"})
    (found,) = _event_help([], [event], "coast", code=code).problems
    assert (found.line, found.severity) == (7, "error")
    assert found.message.startswith("The memory has no 'other'")


def test_outputs_and_events_are_checked_once_the_events_are_known():
    code = (
        "def callback(context):\n"
        "    context.outputs.coast_phase.phase = 1\n"
        "    x = context.outputs.ground_proximity.drift\n"
        "    y = context.outputs.guidance.setpoint\n"
    )
    found = _event_help([GUIDANCE], [COAST, GROUND], "coast", code=code)
    (problem,) = found.problems
    assert (problem.line, problem.severity) == (3, "error")
    assert problem.message.startswith(
        "No controller or flight event shares outputs as 'ground_proximity'."
    )
    # A controller's code, the events not told: only a warning, as before.
    code = "def controller(context):\n    x = context.outputs.coast.y\n"
    (problem,) = _help([CONTROLLER], "ctrl", code=code).problems
    assert problem.severity == "warning"


@pytest.mark.parametrize(
    "body, field, message",
    [
        (
            {"events": [COAST], "event": "nothing"},
            "event",
            "There is no event with the id 'nothing' among the events.",
        ),
        (
            {"parts": [CONTROLLER], "events": [COAST], "part": "ctrl"}
            | {"event": "coast"},
            "event",
            "give 'part' or 'event', not both",
        ),
        (
            {"events": [COAST], "event": "coast", "what": "trigger"},
            "what",
            "A flight event has no trigger code: its code is 'event', "
            "'enable_on' or 'disable_on'.",
        ),
        (
            {"parts": [CONTROLLER], "part": "ctrl", "what": "event"},
            "what",
            "'Apogee controller' has no event code",
        ),
    ],
)
def test_an_event_piece_that_is_not_there_is_refused(body, field, message):
    with pytest.raises(ValidationError) as error:
        CodeRequest(**body)
    (found,) = error.value.errors()
    assert found["loc"] == (field,)
    assert message in found["msg"]
