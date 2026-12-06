"""Code written by the user, checked as it is typed without being run: what
cannot be parsed, a function missing or taking the wrong arguments, and the
names of the rocket the code gets wrong, each with its line."""

import pytest

from engine.builders.code_check import Wanted, World, check_code

CONTROLLER = [Wanted("controller", ("context",), ("context",))]
LAW = [
    Wanted(
        "law",
        ("states", "controls", "conditions"),
        ("states", "controls", "conditions"),
        required=False,
    ),
    Wanted(
        "state_derivative",
        ("states", "controls", "conditions"),
        ("states", "controls", "conditions"),
    ),
]
EFFECTOR = [
    Wanted(
        "force_and_moment",
        ("firing", "conditions"),
        ("value", "conditions"),
    )
]
TRIGGER = [Wanted("trigger", ("context",), ("context",), rule="trigger")]

WORLD = World(
    parts={
        "nose_cone": "Nose cone",
        "fins": "Fins",
        "tail_fins": "Tail fins",
        "air_brakes": "Air brakes",
        "barometer": "Barometer",
        "imu": "IMU",
        "guidance": "Guidance",
        "apogee_controller": "Apogee controller",
    },
    loaded={"nose_cone", "fins", "tail_fins"},
    controls={
        "air_brakes": ("deployment_level",),
        "tail_fins": ("fin_1", "fin_2", "fin_3", "fin_4"),
    },
    control_names={"Air brakes": "air_brakes", "Tail fins": "tail_fins"},
    turned={"fins": "tail_fins"},
    sensors={"barometer": ("pressure",), "imu": ("ax", "ay", "az")},
    sensor_names={"Barometer": "barometer", "IMU": "imu"},
    outputs={"guidance": ("setpoint",), "apogee_controller": ("level",)},
    own="apogee_controller",
    memory={"peak"},
    states=("integral",),
    phase_states=("roll_integral",),
)


def _check(code, wanted=CONTROLLER, world=WORLD):
    return check_code(code, wanted, world, what="the controller")


def _one(code, wanted=CONTROLLER, world=WORLD):
    (found,) = _check(code, wanted, world)
    return found


def _controller(*lines):
    return "def controller(context):\n" + "".join(
        f"    {line}\n" for line in lines
    )


# Text that is not yet a piece of code


def test_an_empty_text_is_one_problem_saying_what_to_write():
    found = _one("  \n\n")
    assert (found.line, found.severity) == (None, "error")
    assert found.message == (
        "Nothing is written yet: the controller must define "
        "`def controller(context):`. Start from the template."
    )


def test_text_that_cannot_be_parsed_names_its_line():
    found = _one("def controller(context):\n    x = (1 +\n")
    assert found.line == 2
    assert found.message == "Line 2: '(' was never closed."


def test_invalid_syntax_is_said_in_plain_words():
    found = _one("def controller(context):\n    x = = 1\n")
    assert found.line == 2
    assert found.message.startswith("Line 2: Python cannot read this line")


def test_a_missing_function_says_what_to_define():
    found = _one("x = 1\n")
    assert (found.line, found.message) == (
        None,
        "Define the function `controller`: `def controller(context):`.",
    )


def test_a_function_of_a_close_name_is_pointed_at():
    found = _one("\ndef control(context):\n    pass\n")
    assert (found.line, found.column, found.end_column) == (2, 5, 12)
    assert "Is `control` meant to be `controller`?" in found.message


def test_a_function_that_is_not_required_may_be_left_out():
    code = (
        "def state_derivative(states, controls, conditions):\n    return []\n"
    )
    assert _check(code, LAW) == []


@pytest.mark.parametrize(
    "signature",
    ["controller()", "controller(context, extra)", "controller(*, context)"],
)
def test_a_function_taking_the_wrong_arguments(signature):
    found = _one(f"def {signature}:\n    pass\n")
    assert (found.line, found.column) == (1, 5)
    assert found.message.startswith(
        "`controller` must take 1 argument, `def controller(context):`"
    )


@pytest.mark.parametrize(
    "signature",
    ["controller(context, extra=1)", "controller(*args)", "controller(c)"],
)
def test_arguments_rocketpy_takes(signature):
    assert _check(f"def {signature}:\n    pass\n") == []


def test_an_effector_takes_one_argument_per_control_and_the_conditions():
    found = _one(
        "def force_and_moment(conditions):\n    return (0, 0, 0), (0, 0, 0)\n",
        EFFECTOR,
    )
    assert found.message == (
        "`force_and_moment` must take 2 arguments, "
        "`def force_and_moment(firing, conditions):`, and it takes 1."
    )


def test_a_trigger_takes_the_context_alone():
    found = _one("def trigger(context, other):\n    return False\n", TRIGGER)
    assert found.severity == "error"
    assert found.message.startswith("`trigger` must take 1 argument")


def test_the_old_trigger_arguments_are_a_warning():
    found = _one("def trigger(p, h, y):\n    return False\n", TRIGGER)
    assert found.severity == "warning"
    assert "old arguments (p, h, y)" in found.message


def test_an_async_function_is_refused():
    found = _one("async def controller(context):\n    pass\n")
    assert found.message.startswith("`controller` must be a plain `def`")


def test_a_lambda_is_a_function():
    assert _check("controller = lambda context: None\n") == []


def test_a_constant_is_not_a_function():
    found = _one("controller = 3\n")
    assert found.message == (
        "`controller` must be a function: `def controller(context):`."
    )


def test_a_function_rocketpy_refuses_when_it_is_there():
    wanted = [
        Wanted("law", ("s", "c", "k"), ("states", "controls", "conditions")),
        Wanted(
            "state_derivative",
            ("s", "c", "k"),
            ("states", "controls", "conditions"),
            required=False,
            refused="No states: take it out.",
        ),
    ]
    code = (
        "def law(s, c, k):\n    pass\n\n"
        "def state_derivative(s, c, k):\n    return []\n"
    )
    found = _one(code, wanted)
    assert (found.line, found.message) == (4, "No states: take it out.")


# Names of the rocket


@pytest.mark.parametrize(
    "line, message, column",
    [
        (
            "context.controls.airbrakes.deployment_level = 1",
            "No part has controls named 'airbrakes'. Did you mean "
            "'air_brakes'? The parts with controls are: air_brakes, "
            "tail_fins.",
            22,
        ),
        (
            "context.controls.air_brakes.deployment = 1",
            "'air_brakes' has no control named 'deployment'. Did you mean "
            "'deployment_level'? Its controls are: deployment_level.",
            33,
        ),
        (
            "context.controls.fins.fin_1 = 0.1",
            "The fin set 'Fins' is turned by 'Tail fins': its controls are "
            "context.controls.tail_fins.<control>.",
            22,
        ),
        (
            "context.controls.nose_cone.x = 1",
            "'Nose cone' has no controls. The parts with controls are: "
            "air_brakes, tail_fins.",
            22,
        ),
        (
            'context.controls["Airbrakes"].deployment_level = 1',
            "No part with controls is named 'Airbrakes'. Did you mean 'Air "
            "brakes'? The parts with controls are: 'Air brakes', 'Tail "
            "fins'.",
            22,
        ),
        (
            "context.controls[parts.fins].fin_5 = 0",
            "'tail_fins' has no control named 'fin_5'. Did you mean "
            "'fin_4'? Its controls are: fin_1, fin_2, fin_3, fin_4.",
            34,
        ),
        (
            'context.controls.tail_fins.update({"fin_1": 0, "fin_6": 1})',
            "'tail_fins' has no control named 'fin_6'. Did you mean "
            "'fin_4'? Its controls are: fin_1, fin_2, fin_3, fin_4.",
            52,
        ),
        (
            "context.controls.air_brakes = 1",
            "Set a control of the part, such as context.controls."
            "air_brakes.<control> = ..., not the part.",
            22,
        ),
        (
            "p = context.sensors.barometr.pressure",
            "The rocket has no sensor named 'barometr'. Did you mean "
            "'barometer'? Its sensors are: barometer, imu.",
            25,
        ),
        (
            "p = context.sensors.imu.az2",
            "The sensor 'imu' has no reading named 'az2'. Did you mean "
            "'az'? Its readings are: ax, ay, az.",
            29,
        ),
        (
            'p = context.sensors["Baro"].pressure',
            "The rocket has no sensor named 'Baro'.",
            25,
        ),
        (
            "context.sensors.barometer.pressure = 1",
            "Sensor readings cannot be written.",
            31,
        ),
        (
            "s = context.outputs.guidance.set_point",
            "'guidance' has no output named 'set_point'. Did you mean "
            "'setpoint'? Its outputs are: setpoint.",
            34,
        ),
        (
            "context.outputs.guidance.setpoint = 1",
            "The output 'guidance.setpoint' is written only by 'Guidance', "
            "which declared it: other code reads it.",
            30,
        ),
        (
            "context.outputs.nobody.thing = 1",
            "Only the controller or event 'nobody' can write its outputs. "
            "The outputs this code writes: "
            "context.outputs.apogee_controller.<output>.",
            28,
        ),
        (
            "h = context.altitude",
            "The context has no 'altitude'. The altitude above sea level "
            "is context.state.z",
            17,
        ),
        (
            "context.time = 3",
            "context.time cannot be given a value.",
            13,
        ),
        (
            "h = context.state.altitude",
            "context.state has no 'altitude'.",
            23,
        ),
        (
            "a = context.state_dot.acc",
            "context.state_dot has no 'acc'.",
            27,
        ),
        (
            "m = context.conditions.machnumber",
            "context.conditions has no 'machnumber'.",
            28,
        ),
        (
            "context.commands.stop()",
            "context.commands has no 'stop'.",
            22,
        ),
        (
            "x = parts.nose",
            "The rocket has no part with the code name 'nose'.",
            15,
        ),
        (
            "x = context.memory.peak",
            'context.memory is a dictionary: read and write its values as '
            'context.memory["peak"].',
            24,
        ),
        (
            'x = context.memory["peek"]',
            "The memory has no 'peek' and this code never writes it. Did "
            "you mean 'peak'? The memory starts with: 'peak'.",
            24,
        ),
    ],
)
def test_a_name_the_rocket_does_not_have_is_an_error(line, message, column):
    found = _one(_controller(line))
    assert (found.line, found.severity) == (2, "error")
    assert found.message.startswith(message)
    assert found.column == column


def test_the_end_of_the_name_is_given():
    found = _one(
        _controller("context.controls.airbrakes.deployment_level = 1")
    )
    assert (found.column, found.end_line, found.end_column) == (22, 2, 31)


def test_names_the_rocket_has_are_not_reported():
    code = _controller(
        "p = context.sensors.barometer.pressure",
        'q = context.sensors["IMU"].az',
        "context.controls.air_brakes.deployment_level = 1",
        'context.controls["Tail fins"]["fin_2"] = 0.1',
        "context.controls[parts.fins].fin_1 = 0.1",
        "context.controls.tail_fins.update(parts.tail_fins.deflections(0.1))",
        "s = context.outputs.guidance.setpoint",
        "context.outputs.apogee_controller.level = s",
        "z = context.state.z + context.state.roll_integral",
        "a = context.state_dot.az + context.state_dot.roll_integral_dot",
        "m = context.mach + context.conditions.mach",
        "w = context.conditions.state.w3",
        'context.memory["peak"] = max(context.memory["peak"], z)',
        'context.memory["count"] = context.memory.get("count", 0) + 1',
        "context.record(pressure=p)",
        "context.commands.disable()",
        "x = context.rocket.motor.burn_out_time + context.dt",
        "y = np.sin(math.pi) + parts.air_brakes.reference_area",
        "events.anything",
    )
    assert _check(code) == []


def test_an_alias_is_followed():
    code = _controller(
        "c = context.controls",
        "brakes = c.air_brakes",
        "brakes.deployment_lvl = 1",
        "s = context.sensors",
        "s.barometer.presure",
    )
    lines = [(f.line, f.message.split(".")[0]) for f in _check(code)]
    assert lines == [
        (4, "'air_brakes' has no control named 'deployment_lvl'"),
        (6, "The sensor 'barometer' has no reading named 'presure'"),
    ]


def test_an_alias_given_two_values_is_not_followed():
    code = _controller(
        "c = context.controls",
        "if context.time > 1:",
        "    c = context.sensors",
        "c.whatever.thing = 1",
    )
    assert _check(code) == []


def test_an_argument_given_another_value_is_not_followed():
    code = _controller("context = {}", "context.controls.nothing = 1")
    assert _check(code) == []


def test_a_name_built_at_run_time_is_not_reported():
    code = _controller(
        "for i in range(1, 5):",
        '    context.controls.tail_fins[f"fin_{i}"] = 0.0',
        "name = 'peak'",
        "x = context.memory[name]",
    )
    assert _check(code) == []


def test_the_argument_is_the_context_whatever_its_name():
    found = _one("def controller(c):\n    c.controls.nothing.x = 1\n")
    assert found.message.startswith("No part has controls named 'nothing'")


def test_a_helper_is_checked_for_parts_only():
    code = (
        "def helper(context):\n"
        "    context.controls.nothing = 1\n"
        "    return parts.nothing\n\n"
        "def controller(context):\n"
        "    helper(context)\n"
    )
    found = _one(code)
    assert (found.line, found.message.split(".")[0]) == (
        3,
        "The rocket has no part with the code name 'nothing'",
    )


def test_a_part_read_as_the_rocket_is_built_before_it_is():
    code = "brakes = parts.air_brakes\nfins = parts.fins\n" + _controller(
        "pass"
    )
    found = _one(code)
    assert (found.line, found.message) == (
        1,
        "parts.air_brakes is read when the rocket is being built, before "
        "'Air brakes' is: read it inside the function, which runs during "
        "the flight.",
    )


def test_a_name_shared_by_two_parts_is_not_checked():
    world = World(**{**WORLD.__dict__, "shared": {"air_brakes"}})
    code = _controller("context.controls.air_brakes.anything = 1")
    assert _check(code, world=world) == []


# The memory


def test_a_memory_key_written_before_it_is_read_is_fine():
    code = _controller(
        'context.memory["last"] = context.time',
        'x = context.memory["last"]',
    )
    assert _check(code) == []


def test_a_memory_key_written_only_after_it_is_read_is_a_warning():
    code = _controller(
        'x = context.memory["last"]',
        'context.memory["last"] = context.time',
    )
    found = _one(code)
    assert (found.line, found.severity) == (2, "warning")
    assert found.message.startswith(
        'context.memory["last"] is read before this code writes it'
    )


def test_a_memory_key_tested_for_is_fine():
    code = _controller(
        'if "last" in context.memory:',
        '    x = context.memory["last"]',
    )
    assert _check(code) == []


def test_an_alias_of_the_memory_is_followed():
    code = _controller("m = context.memory", 'x = m["nothing"]')
    assert _one(code).message.startswith("The memory has no 'nothing'")


def test_a_memory_that_goes_elsewhere_is_not_checked():
    code = _controller(
        "keep(context.memory)",
        'x = context.memory["nothing"]',
    )
    assert _check(code) == []


def test_a_memory_shared_with_unseen_code_is_not_checked():
    world = World(**{**WORLD.__dict__, "memory": None})
    assert _check(_controller('x = context.memory["x"]'), world=world) == []


# Outputs a flight event may have


def test_outputs_of_a_name_no_controller_has_are_a_warning():
    found = _one(_controller("x = context.outputs.coast.flag"))
    assert (found.line, found.severity) == (2, "warning")
    assert "a flight event" in found.message


# A continuous law and an effector


def test_a_law_gets_the_names_its_arguments_give():
    code = (
        "def law(states, controls, conditions):\n"
        "    controls.air_brakes.deployment = conditions.machh\n"
        "    x = states[1] + states.integral\n"
        "\n"
        "def state_derivative(states, controls, conditions):\n"
        "    return [conditions.state.w3 + conditions.state.roll_integral]\n"
    )
    found = [
        (f.line, f.column, f.message.split(".")[0]) for f in _check(code, LAW)
    ]
    assert found == [
        (2, 25, "'air_brakes' has no control named 'deployment'"),
        (2, 49, "conditions has no 'machh'"),
        (
            3,
            16,
            "states[1] does not exist: this controller has 1 state, "
            "states[0] for 'integral'",
        ),
        (
            3,
            28,
            "states holds the values in the order of the states: write "
            "states[0] for 'integral'",
        ),
    ]


def test_an_effector_reads_the_conditions():
    code = (
        "def force_and_moment(firing, conditions):\n"
        "    return (firing * conditions.density, 0, 0), conditions.moment\n"
    )
    found = _one(code, EFFECTOR)
    assert (found.line, found.message.split(".")[0]) == (
        2,
        "conditions has no 'moment'",
    )


def test_a_context_name_in_a_law_is_not_reported():
    code = (
        "def state_derivative(states, controls, conditions):\n"
        "    return [conditions.state.w3]\n"
    )
    assert _check(code, LAW) == []


def test_columns_count_characters_not_bytes():
    found = _one(_controller('x = "é" + context.nothing'))
    assert found.column == 23
