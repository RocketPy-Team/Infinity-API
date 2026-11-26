"""Python written by the user: compiled, named, and its errors placed."""

import inspect

import pytest

from engine.builders.code import CodeScope, UserCodeError, code_allowed
from engine.specs.common import BuildError


@pytest.fixture
def sidecar(monkeypatch):
    monkeypatch.setenv("SIDECAR_MODE", "1")


def _functions(scope, code, wanted, label="Apogee controller"):
    return scope.functions(
        code, wanted, stage="rocket", part="p-ctrl", label=label
    )


def test_code_does_not_run_outside_the_sidecar(monkeypatch):
    monkeypatch.delenv("SIDECAR_MODE", raising=False)
    assert not code_allowed()
    with pytest.raises(BuildError) as error:
        _functions(
            CodeScope(), "def controller(context): pass", {"controller": True}
        )
    (found,) = error.value.problems
    assert (found.stage, found.part, found.field) == (
        "rocket",
        "p-ctrl",
        "code",
    )
    assert "does not run" in found.message


def test_the_functions_asked_for_are_returned(sidecar):
    code = "def controller(context):\n    return context * 2\n"
    found = _functions(CodeScope(), code, {"controller": True, "extra": False})
    assert found["controller"](21) == 42
    assert found["extra"] is None


def test_the_signature_survives_the_wrapping(sidecar):
    """RocketPy checks the arguments of the functions it is given."""
    code = "def law(states, controls, conditions):\n    return None\n"
    found = _functions(CodeScope(), code, {"law": True})
    assert list(inspect.signature(found["law"]).parameters) == [
        "states",
        "controls",
        "conditions",
    ]


def test_a_missing_function_is_a_problem_on_the_code(sidecar):
    with pytest.raises(BuildError) as error:
        _functions(CodeScope(), "x = 1\n", {"controller": True})
    (found,) = error.value.problems
    assert found.field == "code" and "`controller`" in found.message


def test_a_name_that_is_not_a_function_is_a_problem(sidecar):
    with pytest.raises(BuildError) as error:
        _functions(CodeScope(), "controller = 3\n", {"controller": True})
    assert "must be a function" in error.value.problems[0].message


def test_a_syntax_error_names_its_line(sidecar):
    code = "def controller(context):\n    return (\n"
    with pytest.raises(BuildError) as error:
        _functions(CodeScope(), code, {"controller": True})
    assert "Apogee controller, line" in error.value.problems[0].message


def test_an_error_while_loading_names_its_line(sidecar):
    code = "a = 1\nb = undefined_name\n"
    with pytest.raises(BuildError) as error:
        _functions(CodeScope(), code, {"controller": False})
    message = error.value.problems[0].message
    assert "line 2" in message and "NameError" in message


def test_an_error_during_the_flight_knows_its_part_and_line(sidecar):
    code = "def controller(context):\n    x = 1\n    return x / context\n"
    found = _functions(CodeScope(), code, {"controller": True})
    with pytest.raises(UserCodeError) as error:
        found["controller"](0)
    assert error.value.part == "p-ctrl" and error.value.line == 3
    made = error.value.to_problem()
    assert (made.stage, made.part, made.field) == ("rocket", "p-ctrl", "code")
    assert "Apogee controller, line 3: ZeroDivisionError" in made.message


def test_parts_and_events_are_shared_and_read_when_the_code_runs(sidecar):
    scope = CodeScope()
    code = "def controller(context):\n    return parts.air_brakes\n"
    found = _functions(scope, code, {"controller": True})
    # The part is built after the code that names it was compiled
    scope.parts._add(
        "air_brakes", "the air brakes"
    )  # pylint: disable=protected-access
    assert found["controller"](None) == "the air brakes"


def test_an_unknown_part_says_which_names_exist(sidecar):
    scope = CodeScope()
    scope.parts._add("fins", object())  # pylint: disable=protected-access
    code = "def controller(context):\n    return parts.canards\n"
    found = _functions(scope, code, {"controller": True})
    with pytest.raises(UserCodeError) as error:
        found["controller"](None)
    assert "There is no part named 'canards'" in str(error.value)
    assert "fins" in str(error.value)


def test_pieces_of_code_do_not_see_each_others_names(sidecar):
    scope = CodeScope()
    _functions(scope, "helper = 5\n", {}, label="First")
    code = "def controller(context):\n    return helper\n"
    found = _functions(scope, code, {"controller": True}, label="Second")
    with pytest.raises(UserCodeError):
        found["controller"](None)


def test_numpy_math_and_the_dynamics_names_are_there(sidecar):
    code = (
        "def controller(context):\n"
        "    return np.pi, math.tau, PARACHUTE_DYNAMICS, SIX_DOF_DYNAMICS\n"
    )
    found = _functions(CodeScope(), code, {"controller": True})
    pi, tau, parachute, six_dof = found["controller"](None)
    assert round(tau / pi) == 2 and parachute is not six_dof


def test_a_condition_places_its_problems_on_its_own_field(sidecar):
    from engine.builders.code import when_argument
    from engine.specs.common import WhenCode

    with pytest.raises(BuildError) as error:
        when_argument(
            WhenCode(code="x = 1\n"),
            CodeScope(),
            stage="rocket",
            part="ctrl",
            label="Controller, enable on",
            field="enable_on",
        )
    (found,) = error.value.problems
    assert (found.part, found.field) == ("ctrl", "enable_on")
