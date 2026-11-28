import copy

import pytest
from pydantic import ValidationError

from engine.specs.case import (
    FlightCase,
    case_has_code,
    problems_from_validation,
)
from engine.specs.common import Problem
from tests.unit.test_specs.calisto import CALISTO_CASE

CONTROLLER = {
    "id": "apogee-controller",
    "name": "Apogee controller",
    "kind": "controller",
    "controller_kind": "sampled",
    "code": "def controller(context):\n    pass\n",
    "sampling_rate": 10,
}


def _case() -> dict:
    return copy.deepcopy(CALISTO_CASE)


def _problems(data: dict) -> list[Problem]:
    with pytest.raises(ValidationError) as caught:
        FlightCase.model_validate(data)
    return problems_from_validation(caught.value, data)


def test_calisto_case_parses_and_round_trips():
    case = FlightCase.model_validate(CALISTO_CASE)
    dumped = case.model_dump(mode="json")
    again = FlightCase.model_validate(dumped)
    assert again == case
    assert again.model_dump(mode="json") == dumped


@pytest.mark.parametrize("stage", ["environment", "motor", "rocket", "flight"])
def test_a_case_needs_its_four_specs(stage):
    data = _case()
    del data[stage]
    with pytest.raises(ValidationError, match=stage):
        FlightCase.model_validate(data)


def test_an_unknown_field_is_rejected():
    data = {**_case(), "monte_carlo": {}}
    with pytest.raises(ValidationError, match="Extra inputs"):
        FlightCase.model_validate(data)


# Code written by the user


def test_the_calisto_carries_no_code():
    assert case_has_code(FlightCase.model_validate(CALISTO_CASE)) is False


def test_a_controller_is_code():
    data = _case()
    data["rocket"]["parts"].append(CONTROLLER)
    assert case_has_code(FlightCase.model_validate(data)) is True


def test_a_coded_trigger_is_code():
    data = _case()
    data["rocket"]["parts"][4]["trigger"] = {
        "kind": "code",
        "code": "def trigger(context):\n    return context.state.vz < 0\n",
    }
    assert case_has_code(FlightCase.model_validate(data)) is True


def test_an_effector_is_code():
    data = _case()
    data["rocket"]["parts"].append(
        {
            "id": "rcs",
            "name": "RCS",
            "kind": "force_effector",
            "code": "def force_and_moment(conditions): ...",
        }
    )
    assert case_has_code(FlightCase.model_validate(data)) is True


def test_a_flight_event_is_code():
    data = _case()
    data["flight"]["events"] = [
        {"id": "log", "name": "Log", "code": "def callback(context): ..."}
    ]
    assert case_has_code(FlightCase.model_validate(data)) is True


def test_a_when_given_as_code_is_code():
    data = _case()
    data["rocket"]["parts"].append(
        {
            **CONTROLLER,
            "enable_on": {"kind": "code", "code": "def enable_on(c): ..."},
        }
    )
    case = FlightCase.model_validate(data)
    assert case_has_code(case) is True


# Problems from a case that does not validate


def test_a_bad_fin_value_is_placed_on_its_part_and_field():
    data = _case()
    data["rocket"]["parts"][1]["root_chord"] = -0.12
    (problem,) = _problems(data)
    assert problem.stage == "rocket"
    assert problem.part == "fins"
    assert problem.field == "root_chord"
    assert problem.severity == "error"
    assert problem.message == "The root chord should be greater than 0."


def test_a_missing_field_is_placed_on_its_part_and_field():
    data = _case()
    del data["rocket"]["parts"][1]["tip_chord"]
    (problem,) = _problems(data)
    assert (problem.part, problem.field) == ("fins", "tip_chord")
    assert problem.message == "The tip chord is required."


def test_a_bad_trigger_is_placed_on_its_parachute():
    data = _case()
    data["rocket"]["parts"][5]["trigger"] = {"kind": "height", "height": 0}
    (problem,) = _problems(data)
    assert (problem.part, problem.field) == ("main", "height")


def test_an_unknown_part_kind_is_placed_on_the_kind():
    data = _case()
    data["rocket"]["parts"][2]["kind"] = "boattail"
    (problem,) = _problems(data)
    assert (problem.part, problem.field) == ("tail", "kind")
    assert problem.message.startswith("The kind must be one of 'nose',")


def test_an_unknown_fins_kind_is_placed_on_the_fins_kind():
    data = _case()
    data["rocket"]["parts"][1]["fins_kind"] = "delta"
    (problem,) = _problems(data)
    assert (problem.part, problem.field) == ("fins", "fins_kind")


def test_an_unknown_field_of_a_part_is_placed_on_it():
    data = _case()
    data["rocket"]["parts"][0]["colour"] = "red"
    (problem,) = _problems(data)
    assert (problem.part, problem.field) == ("nose", "colour")
    assert problem.message == "'colour' is not a known field here: remove it."


def test_a_bad_event_is_placed_on_its_id():
    data = _case()
    data["flight"]["events"] = [
        {"id": "log", "name": "Log", "code": "", "sampling_rate": -1}
    ]
    (problem,) = _problems(data)
    assert (problem.stage, problem.part) == ("flight", "log")
    assert problem.field == "sampling_rate"


def test_a_part_without_an_id_is_not_placed_on_a_part():
    data = _case()
    del data["rocket"]["parts"][1]["id"]
    (problem,) = _problems(data)
    assert (problem.stage, problem.part, problem.field) == (
        "rocket",
        None,
        "id",
    )


def test_a_rule_of_a_whole_spec_is_placed_on_its_stage():
    data = _case()
    data["rocket"]["parts"][5]["id"] = "drogue"
    data["motor"]["burn_time"] = [3.0, 1.0]
    problems = {problem.stage: problem for problem in _problems(data)}
    assert problems["rocket"].part is None
    assert problems["rocket"].field is None
    assert problems["rocket"].message == (
        "Two parts have the id 'drogue': each part needs its own."
    )
    assert problems["motor"].field == "burn_time"


def test_a_thrust_expression_without_points_validates():
    data = _case()
    data["motor"]["thrust_source"] = []
    data["motor"]["thrust_from"] = {"kind": "expression", "text": "2000"}
    case = FlightCase.model_validate(data)
    assert case.motor.thrust_from.kind == "expression"


def test_points_left_out_are_placed_on_the_thrust_source():
    data = _case()
    data["motor"]["thrust_source"] = []
    (problem,) = _problems(data)
    assert (problem.stage, problem.field) == ("motor", "thrust_source")
    assert problem.message == "The thrust source has too few values."


def test_a_thrust_expression_without_a_burn_time_is_placed_on_it():
    data = _case()
    del data["motor"]["burn_time"]
    data["motor"]["thrust_from"] = {"kind": "expression", "text": "2000"}
    (problem,) = _problems(data)
    assert (problem.stage, problem.part, problem.field) == (
        "motor",
        None,
        "burn_time",
    )
    assert problem.message.startswith(
        "A thrust given as an expression needs a burn time"
    )


@pytest.mark.parametrize(
    "thrust_from, message",
    [
        (
            {"kind": "expression", "text": "x"},
            "The thrust expression uses 'x', which is not known.",
        ),
        ({"kind": "expression"}, "The thrust expression is required."),
        (
            {"kind": "expression", "text": 3},
            "The thrust expression should be a valid string.",
        ),
    ],
)
def test_a_bad_thrust_expression_is_placed_on_its_text(thrust_from, message):
    data = _case()
    data["motor"]["thrust_from"] = thrust_from
    (problem,) = _problems(data)
    assert (problem.stage, problem.part, problem.field) == (
        "motor",
        None,
        "thrust_from.text",
    )
    assert problem.message.startswith(message)


@pytest.mark.parametrize(
    "thrust_from, field, message",
    [
        (
            {"kind": "constant", "thrust": -1},
            "thrust_from.thrust",
            "The thrust should be greater than 0.",
        ),
        (
            {"kind": "typed", "by": "me"},
            "thrust_from.by",
            "'by' is not a known field here: remove it.",
        ),
        (
            {"kind": "url"},
            "thrust_from",
            None,
        ),
    ],
)
def test_where_the_thrust_came_from_is_placed_under_it(
    thrust_from, field, message
):
    data = _case()
    data["motor"]["thrust_from"] = thrust_from
    (problem,) = _problems(data)
    assert (problem.stage, problem.field) == ("motor", field)
    if message is not None:
        assert problem.message == message


def test_a_missing_spec_is_placed_on_its_stage():
    data = _case()
    del data["motor"]
    (problem,) = _problems(data)
    assert (problem.stage, problem.field) == ("motor", None)
    assert problem.message == "This value is required."


def test_every_message_is_one_sentence():
    data = _case()
    data["environment"]["atmosphere"] = {"kind": "windy"}
    data["motor"]["dry_inertia"] = [1, 2]
    data["rocket"]["parts"][3]["angular_position"] = "north"
    data["flight"]["inclination"] = 120
    problems = _problems(data)
    assert {problem.stage for problem in problems} == {
        "environment",
        "motor",
        "rocket",
        "flight",
    }
    for problem in problems:
        assert problem.message[0].isupper()
        assert problem.message.endswith(".")
        assert "\n" not in problem.message


@pytest.mark.parametrize(
    "dry_inertia, message",
    [
        ([1.0, 2.0], "The dry inertia has too few values."),
        ([1.0] * 7, "The dry inertia has too many values."),
    ],
)
def test_a_value_fitting_no_form_gives_one_problem(dry_inertia, message):
    # Pydantic gives an error for each form (3 values, 6 values): one
    # problem is kept for the field.
    data = _case()
    data["motor"]["dry_inertia"] = dry_inertia
    (problem,) = _problems(data)
    assert (problem.stage, problem.field) == ("motor", "dry_inertia")
    assert problem.message == message


def test_problems_in_different_places_are_all_kept():
    data = _case()
    data["rocket"]["parts"][1]["root_chord"] = -0.12
    data["rocket"]["parts"][1]["span"] = -0.11
    data["rocket"]["parts"][2]["length"] = 0
    places = [(p.part, p.field) for p in _problems(data)]
    assert places == [
        ("fins", "root_chord"),
        ("fins", "span"),
        ("tail", "length"),
    ]
