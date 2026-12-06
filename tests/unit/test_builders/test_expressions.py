"""A thrust given as an expression of time, read safely: what it takes,
what it refuses and why, and what it computes."""

import copy
import math
import pickle

import numpy as np
import pytest

from engine.builders.expressions import (
    ALLOWED,
    FUNCTIONS,
    MAX_DEPTH,
    MAX_LENGTH,
    ExpressionValueError,
    expression_problems,
    thrust_function,
)


def _at(text: str, t: float) -> float:
    return thrust_function(text)(t)


# ---- what it takes ----


@pytest.mark.parametrize(
    "text, t, expected",
    [
        # Numbers and the time
        ("1500", 2.0, 1500.0),
        ("2.5e3", 0.0, 2500.0),
        ("t", 1.25, 1.25),
        ("pi", 0.0, math.pi),
        ("e", 0.0, math.e),
        # Arithmetic
        ("t + 2", 1.0, 3.0),
        ("t - 2", 1.0, -1.0),
        ("3 * t", 2.0, 6.0),
        ("t / 4", 2.0, 0.5),
        ("t ** 2", 3.0, 9.0),
        ("7 // t", 2.0, 3.0),
        ("7 % t", 2.0, 1.0),
        ("-t", 2.0, -2.0),
        ("+t", 2.0, 2.0),
        ("2 ** 3 ** 2", 0.0, 512.0),
        ("(1 + t) * (2 - t)", 1.0, 2.0),
        # Comparisons, chained too, and the logic between them
        ("t < 2", 1.0, 1.0),
        ("t <= 1", 1.0, 1.0),
        ("t > 2", 1.0, 0.0),
        ("t >= 1", 1.0, 1.0),
        ("t == 1", 1.0, 1.0),
        ("t != 1", 1.0, 0.0),
        ("0 < t < 2", 1.0, 1.0),
        ("0 < t < 2", 3.0, 0.0),
        ("t > 0 and t < 2", 1.0, 1.0),
        ("t < 0 or t > 2", 1.0, 0.0),
        ("not t", 0.0, 1.0),
        ("t > 1 and 5 or 7", 2.0, 5.0),
        ("t > 1 and 5 or 7", 0.0, 7.0),
        # A thrust in pieces
        ("1500 if t < 2 else 1500 - 500 * (t - 2)", 1.0, 1500.0),
        ("1500 if t < 2 else 1500 - 500 * (t - 2)", 3.0, 1000.0),
        # The functions
        ("sin(t)", 1.0, math.sin(1.0)),
        ("cos(t)", 1.0, math.cos(1.0)),
        ("tan(t)", 1.0, math.tan(1.0)),
        ("asin(t)", 0.5, math.asin(0.5)),
        ("acos(t)", 0.5, math.acos(0.5)),
        ("atan(t)", 2.0, math.atan(2.0)),
        ("atan2(t, 2)", 1.0, math.atan2(1.0, 2.0)),
        ("sinh(t)", 1.0, math.sinh(1.0)),
        ("cosh(t)", 1.0, math.cosh(1.0)),
        ("tanh(t)", 1.0, math.tanh(1.0)),
        ("exp(t)", 1.0, math.e),
        ("log(t)", math.e, 1.0),
        ("log10(t)", 100.0, 2.0),
        ("sqrt(t)", 9.0, 3.0),
        ("abs(-t)", 2.0, 2.0),
        ("min(t, 3, 2)", 5.0, 2.0),
        ("max(t, 3)", 5.0, 5.0),
        ("floor(t)", 2.7, 2.0),
        ("ceil(t)", 2.1, 3.0),
        ("2000 * exp(-t / 3)", 3.0, 2000 / math.e),
        # Spaces around it are not counted
        ("  2 * t \n", 2.0, 4.0),
    ],
)
def test_what_it_takes(text, t, expected):
    assert expression_problems(text) == []
    value = _at(text, t)
    assert isinstance(value, float)
    assert value == pytest.approx(expected)


def test_a_conditional_computes_only_its_branch():
    assert _at("1 / t if t > 0 else 0", 0.0) == 0.0
    assert _at("t == 0 or 1 / t", 0.0) == 1.0
    assert _at("t > 0 and 1 / t", 0.0) == 0.0


def test_every_function_is_named_in_what_is_allowed():
    for name in FUNCTIONS:
        assert name in ALLOWED
    assert list(FUNCTIONS) == [
        "sin",
        "cos",
        "tan",
        "asin",
        "acos",
        "atan",
        "atan2",
        "sinh",
        "cosh",
        "tanh",
        "exp",
        "log",
        "log10",
        "sqrt",
        "abs",
        "min",
        "max",
        "floor",
        "ceil",
    ]


# ---- what it refuses ----


@pytest.mark.parametrize(
    "text, said",
    [
        ("x", "uses 'x', which is not known."),
        ("time * 2", "uses 'time', which is not known."),
        ("__import__('os')", "calls '__import__', which is not a function"),
        ("foo(t)", "calls 'foo', which is not a function it knows."),
        ("math.sin(t)", "'math.sin': an attribute"),
        ("(1).real", "'(1).real': an attribute"),
        ("t.__class__", "'t.__class__': an attribute"),
        ("t[0]", "'t[0]': indexing with [ ] is not allowed."),
        ("lambda: 1", "'lambda: 1': a lambda is not allowed."),
        ("[t for t in 1]", "a list comprehension is not allowed."),
        ("{t for t in 1}", "a set comprehension is not allowed."),
        ("{t: 1 for t in 1}", "a dictionary comprehension is not allowed."),
        ("abs(t for t in 1)", "a generator is not allowed."),
        ("[1, 2]", "a list is not allowed."),
        ("(1, 2)", "a tuple is not allowed."),
        ("{1: 2}", "a dictionary is not allowed."),
        ("{1, 2}", "a set is not allowed."),
        ("f'{t}'", "a formatted string is not allowed."),
        ("(y := 2)", "an assignment (:=) is not allowed."),
        ("'abc'", "uses the text 'abc': only numbers are allowed."),
        ("b'abc'", "uses the text b'abc': only numbers are allowed."),
        ("1j", "an imaginary number"),
        ("True", "uses 'True', which is not a number."),
        ("None", "uses 'None', which is not a number."),
        ("t ^ 2", "the operator ^ (write ** for a power) is not allowed."),
        ("t & 1", "the operator & is not allowed."),
        ("t | 1", "the operator | is not allowed."),
        ("t << 1", "the operator << is not allowed."),
        ("t >> 1", "the operator >> is not allowed."),
        ("t @ t", "the operator @ is not allowed."),
        ("~t", "the operator ~ is not allowed."),
        ("t in 1", "the comparison in is not allowed."),
        ("t is 1", "the comparison is is not allowed."),
        ("t is not 1", "the comparison is not is not allowed."),
    ],
)
def test_what_it_refuses_names_what_was_met_and_what_is_allowed(text, said):
    problems = expression_problems(text)
    assert problems
    assert said in problems[0]
    assert problems[0].startswith("The thrust expression")
    assert problems[0].endswith(ALLOWED)
    with pytest.raises(ValueError):
        thrust_function(text)


@pytest.mark.parametrize(
    "text, message",
    [
        (
            "sin(x=1)",
            "The thrust expression gives 'sin' a named argument ('x=1'): "
            "give its numbers by position only, as in sin(t).",
        ),
        (
            "max(*t)",
            "The thrust expression gives 'max' an argument with * ('*t'): "
            "give its numbers one by one.",
        ),
        (
            "atan2(t)",
            "The thrust expression gives 'atan2' 1 number, and it takes 2 "
            "numbers.",
        ),
        (
            "sin(t, 2)",
            "The thrust expression gives 'sin' 2 numbers, and it takes 1 "
            "number.",
        ),
        (
            "min(t)",
            "The thrust expression gives 'min' 1 number, and it takes 2 or "
            "more numbers.",
        ),
        (
            "sin * 2",
            "The thrust expression uses the function 'sin' without calling "
            "it: write it with its numbers in brackets, as in sin(t).",
        ),
        (
            "",
            "Write the thrust as an expression of t, such as "
            "2000 * exp(-t / 3).",
        ),
        (
            "   ",
            "Write the thrust as an expression of t, such as "
            "2000 * exp(-t / 3).",
        ),
        (
            "9" * 400,
            "The thrust expression uses a whole number of 400 digits, too "
            "large to compute with: write it as, say, 1e300.",
        ),
    ],
)
def test_a_refusal_in_plain_words(text, message):
    assert expression_problems(text) == [message]


@pytest.mark.parametrize(
    "text, message",
    [
        (
            "2 t",
            "The thrust expression cannot be read at character 3 ('t'): it "
            "is not a valid expression.",
        ),
        (
            "sin(t",
            "The thrust expression cannot be read at character 4 ('('): "
            "'(' was never closed.",
        ),
        (
            "1 +",
            "The thrust expression cannot be read at its end: it is not a "
            "valid expression.",
        ),
        (
            "t = 2",
            "The thrust expression cannot be read at character 3 ('='): it "
            "is not a valid expression.",
        ),
    ],
)
def test_a_syntax_error_says_where_and_what(text, message):
    assert expression_problems(text) == [message]


def test_where_a_syntax_error_is_counts_from_the_text_itself():
    (message,) = expression_problems("   2 t")
    assert "at character 3 ('t')" in message


def test_a_text_over_the_limit_is_refused():
    longest = "1." + "0" * (MAX_LENGTH - 2)
    assert len(longest) == MAX_LENGTH
    assert expression_problems(f"  {longest}  ") == []
    text = "1" * (MAX_LENGTH + 1)
    assert expression_problems(text) == [
        f"The thrust expression is {MAX_LENGTH + 1} characters long: keep "
        f"it to {MAX_LENGTH} at most."
    ]


def test_a_nesting_too_deep_is_refused():
    assert expression_problems("-" * (MAX_DEPTH - 2) + "t") == []
    assert expression_problems("-" * (MAX_DEPTH + 1) + "t") == [
        f"The thrust expression is nested more than {MAX_DEPTH} levels "
        "deep: write it more simply."
    ]
    # Python's own limit, which it says as a syntax error.
    (message,) = expression_problems("(" * 201 + "t" + ")" * 201)
    assert message.startswith("The thrust expression cannot be read")
    assert "too many nested parentheses" in message


def test_every_problem_is_said_once():
    problems = expression_problems("x + x + y")
    assert len(problems) == 2
    assert "'x'" in problems[0] and "'y'" in problems[1]


def test_text_that_is_not_text_is_refused():
    assert expression_problems(3) == ["The thrust expression must be text."]


# ---- what it computes, and how it is called ----


def test_a_float_a_list_and_an_array():
    f = thrust_function("2 * t")
    assert f(1.5) == 3.0
    assert f(np.float64(1.5)) == 3.0
    assert f(2) == 4.0
    assert f([0.0, 1.0, 2.0]) == [0.0, 2.0, 4.0]
    assert f((1.0, 2.0)) == [2.0, 4.0]
    values = f(np.array([[0.0, 1.0], [2.0, 3.0]]))
    assert isinstance(values, np.ndarray)
    assert values.shape == (2, 2)
    assert values.tolist() == [[0.0, 2.0], [4.0, 6.0]]
    assert f(np.array(2.0)).shape == ()


def test_numbers_are_floats_so_a_power_cannot_hang():
    # As integers this would be a number of ten billion digits.
    with pytest.raises(ExpressionValueError) as error:
        _at("10 ** 10 ** 10", 0.0)
    assert str(error.value) == (
        "The thrust expression has no value at t = 0 s: "
        "10 ** 1e+10 is too large."
    )


@pytest.mark.parametrize(
    "text, t, reason",
    [
        ("1 / t", 0.0, "division by zero"),
        ("1 // t", 0.0, "division by zero"),
        ("1 % t", 0.0, "division by zero"),
        ("log(t)", 0.0, "log(0) is not defined"),
        ("log10(t - 1)", 0.0, "log10(-1) is not defined"),
        ("sqrt(t - 1)", 0.0, "sqrt(-1) is not defined"),
        ("asin(t)", 2.0, "asin(2) is not defined"),
        ("exp(1000 * t)", 1.0, "exp(1000) is too large"),
        ("(-8) ** (1 / 3)", 0.0, "(-8) ** 0.333333 is not a real number"),
        ("t ** -1", 0.0, "0 ** (-1) is not a real number"),
        ("1e308 * 10", 0.0, "it is infinite"),
        ("1e999", 0.0, "it is infinite"),
        ("1e999 * t", 0.0, "it is not a number"),
        ("1e308 * 10 - 1e308 * 10", 0.0, "it is not a number"),
    ],
)
def test_a_value_that_cannot_be_computed(text, t, reason):
    assert expression_problems(text) == []
    f = thrust_function(text)
    with pytest.raises(ExpressionValueError) as error:
        f(t)
    assert isinstance(error.value, ValueError)
    assert error.value.time == t
    assert error.value.reason == reason
    assert str(error.value) == (
        f"The thrust expression has no value at t = {t:g} s: {reason}."
    )
    with pytest.raises(ExpressionValueError):
        f([1.0, t])
    with pytest.raises(ExpressionValueError):
        f(np.array([t]))


def test_it_pickles_and_copies_as_its_text():
    f = thrust_function("1500 if t < 2 else 1500 - 500 * (t - 2)")
    for copied in (pickle.loads(pickle.dumps(f)), copy.deepcopy(f)):
        assert copied.text == f.text
        assert copied(3.0) == 1000.0


def test_it_takes_one_argument_as_rocketpy_reads_it():
    """RocketPy's ``Function`` counts a callable's arguments to know its
    dimension."""
    from rocketpy import Function

    function = Function(thrust_function("2 * t"))
    assert function.get_value(1.5) == 3.0
    assert np.asarray(function.get_value([1.0, 2.0])).tolist() == [2.0, 4.0]


# ---- expressions of other variables ----

from engine.builders.expressions import (  # noqa: E402
    OF_STATE,
    OF_TIME,
    ExpressionOfTwo,
    allowed,
    expression_function,
    used_variables,
)

DENSITY = "The expression of the liquid's density"
FLOW = "The expression of the liquid mass flow rate out"


def test_what_is_allowed_names_the_variables():
    assert allowed(OF_TIME) == ALLOWED
    assert allowed(OF_TIME).startswith("It can use t (the time in s), numbers")
    assert allowed(OF_STATE).startswith(
        "It can use T (the temperature in K) and p (the pressure in Pa), "
        "numbers, + - * / ** // %"
    )
    for name in FUNCTIONS:
        assert name in allowed(OF_STATE)


@pytest.mark.parametrize(
    "variables", [(), ("t", "t"), ("x",), ("t", "T", "p")]
)
def test_only_one_or_two_known_variables_are_taken(variables):
    with pytest.raises(ValueError):
        expression_problems("1", variables)


@pytest.mark.parametrize(
    "text, T, p, expected",
    [
        ("1000", 300.0, 1e5, 1000.0),
        ("T", 300.0, 1e5, 300.0),
        ("p", 300.0, 1e5, 1e5),
        ("1000 - 0.5 * (T - 273.15)", 293.15, 1e5, 990.0),
        ("p / (296.8 * T)", 300.0, 1e5, 1e5 / (296.8 * 300.0)),
        ("1100 if T < 280 else 900 + p / 1e5", 290.0, 2e5, 902.0),
        ("max(T, p) + pi + e", 300.0, 1.0, 300.0 + math.pi + math.e),
    ],
)
def test_an_expression_of_temperature_and_pressure(text, T, p, expected):
    assert expression_problems(text, OF_STATE, DENSITY) == []
    f = expression_function(text, OF_STATE, DENSITY)
    assert isinstance(f, ExpressionOfTwo)
    value = f(T, p)
    assert isinstance(value, float)
    assert value == pytest.approx(expected)


def test_two_variables_take_floats_and_arrays_by_position():
    f = expression_function("T + p / 1000", OF_STATE, DENSITY)
    assert f(300.0, 2000.0) == 302.0
    assert f(np.float64(300.0), np.float64(2000.0)) == 302.0
    values = f(np.array([300.0, 310.0]), np.array([1000.0, 2000.0]))
    assert isinstance(values, np.ndarray)
    assert values.tolist() == [301.0, 312.0]
    grid = f(np.array([[1.0, 2.0], [3.0, 4.0]]), np.zeros((2, 2)))
    assert grid.shape == (2, 2) and grid.tolist() == [[1.0, 2.0], [3.0, 4.0]]
    assert f(np.array([300.0, 310.0]), 1000.0).tolist() == [301.0, 311.0]
    assert f([300.0, 310.0], [1000.0, 2000.0]) == [301.0, 312.0]


def test_rocketpy_reads_two_variables_as_a_function_of_two():
    from rocketpy import Function

    function = Function(
        expression_function("T + p", OF_STATE, DENSITY),
        inputs=["Temperature (K)", "Pressure (Pa)"],
        outputs="Density (kg/m³)",
    )
    assert function.get_value(300.0, 5.0) == 305.0
    values = function.get_value(np.array([300.0, 310.0]), np.array([1.0, 2.0]))
    assert np.asarray(values).tolist() == [301.0, 312.0]


def test_an_expression_of_time_for_a_tank_names_itself():
    f = expression_function("0.5 * exp(-t / 2)", OF_TIME, FLOW)
    assert f(0.0) == 0.5
    with pytest.raises(ExpressionValueError) as error:
        expression_function("1 / (t - 1)", OF_TIME, FLOW)(1.0)
    assert str(error.value) == (
        f"{FLOW} has no value at t = 1 s: division by zero."
    )
    assert error.value.time == 1.0


@pytest.mark.parametrize(
    "text, said",
    [
        ("1000 - t", "uses 't' (the time in s), which it cannot depend on."),
        ("x * T", "uses 'x', which is not known."),
        ("P * 2", "uses 'P', which is not known."),
        ("T[0]", "'T[0]': indexing with [ ] is not allowed."),
        ("__import__('os')", "calls '__import__', which is not a function"),
    ],
)
def test_a_density_refused_names_what_it_can_use(text, said):
    problems = expression_problems(text, OF_STATE, DENSITY)
    assert problems
    assert problems[0].startswith(DENSITY)
    assert said in problems[0]
    assert problems[0].endswith(allowed(OF_STATE))
    assert "T (the temperature in K) and p (the pressure in Pa)" in problems[0]
    with pytest.raises(ValueError):
        expression_function(text, OF_STATE, DENSITY)


def test_a_quantity_of_time_refuses_the_state():
    (message,) = expression_problems("0.4 * T", OF_TIME, FLOW)
    assert message == (
        f"{FLOW} uses 'T' (the temperature in K), which it cannot depend "
        f"on. {ALLOWED}"
    )


def test_the_thrust_keeps_its_words_for_the_state():
    (message,) = expression_problems("T * 2")
    assert (
        message
        == f"The thrust expression uses 'T', which is not known. {ALLOWED}"
    )


@pytest.mark.parametrize(
    "text, message",
    [
        (
            "",
            f"{DENSITY} is empty: write it with T (the temperature in K) and "
            "p (the pressure in Pa), such as 1000 - 0.5 * (T - 273.15).",
        ),
        (
            "sin",
            f"{DENSITY} uses the function 'sin' without calling it: write it "
            "with its numbers in brackets, as in sin(T).",
        ),
        (
            "T +",
            f"{DENSITY} cannot be read at its end: it is not a valid "
            "expression.",
        ),
        (
            "1" * (MAX_LENGTH + 1),
            f"{DENSITY} is {MAX_LENGTH + 1} characters long: keep it to "
            f"{MAX_LENGTH} at most.",
        ),
    ],
)
def test_a_density_refusal_in_plain_words(text, message):
    assert expression_problems(text, OF_STATE, DENSITY) == [message]


def test_an_empty_quantity_of_time_gives_an_example():
    assert expression_problems("  ", OF_TIME, FLOW) == [
        f"{FLOW} is empty: write it with t (the time in s), such as "
        "0.5 * exp(-t / 2)."
    ]


def test_a_density_that_cannot_be_computed_says_where():
    f = expression_function("sqrt(T - 300) * p", OF_STATE, DENSITY)
    with pytest.raises(ExpressionValueError) as error:
        f(290.0, 101325.0)
    assert str(error.value) == (
        f"{DENSITY} has no value at T = 290 K and p = 101325 Pa: "
        "sqrt(-10) is not defined."
    )
    assert error.value.at == {"T": 290.0, "p": 101325.0}
    assert error.value.time is None
    assert error.value.reason == "sqrt(-10) is not defined"
    with pytest.raises(ExpressionValueError):
        f(np.array([310.0, 290.0]), np.array([1.0, 1.0]))
    with pytest.raises(ExpressionValueError) as error:
        expression_function("1e308 * T", OF_STATE, DENSITY)(300.0, 0.0)
    assert error.value.reason == "it is infinite"


def test_two_variables_pickle_and_copy_with_their_names():
    f = expression_function("T * 2 + p", OF_STATE, DENSITY)
    for copied in (pickle.loads(pickle.dumps(f)), copy.deepcopy(f)):
        assert copied.text == f.text
        assert copied.variables == OF_STATE
        assert copied.name == DENSITY
        assert copied(1.0, 3.0) == 5.0


def test_the_variables_an_expression_uses():
    assert used_variables("1000 - 0.5 * T", OF_STATE) == {"T"}
    assert used_variables("p / (296.8 * T)", OF_STATE) == {"T", "p"}
    assert used_variables("1000 + pi", OF_STATE) == set()


# ---- read at points, for a plot of what a person typed ----


def _read_at_points(**body):
    from engine.builders.expression_points import expression_points
    from engine.results.motor import ExpressionPointsRequest

    return expression_points(ExpressionPointsRequest(**body))


def test_an_expression_of_the_time_read_at_points():
    read = _read_at_points(
        text="0.5 * exp(-t / 2)", of="time", start=0.0, end=3.0, points=4
    )
    assert read.problems == []
    assert [t for t, _ in read.rows] == [0.0, 1.0, 2.0, 3.0]
    assert [v for _, v in read.rows] == pytest.approx(
        [0.5 * math.exp(-t / 2) for t in (0.0, 1.0, 2.0, 3.0)]
    )


def test_an_expression_of_the_state_read_at_points():
    read = _read_at_points(
        text="p / (296.8 * T)",
        of="state",
        temperatures=[250.0, 300.0],
        pressures=[1e5, 5e6, 1e7],
    )
    assert read.problems == []
    assert [(T, p) for T, p, _ in read.rows] == [
        (250.0, 1e5),
        (300.0, 1e5),
        (250.0, 5e6),
        (300.0, 5e6),
        (250.0, 1e7),
        (300.0, 1e7),
    ]
    assert [v for T, p, v in read.rows] == pytest.approx(
        [p / (296.8 * T) for T, p, _ in read.rows]
    )


def test_points_with_no_value_are_left_out():
    read = _read_at_points(
        text="sqrt(T - 300) + p",
        of="state",
        temperatures=[290.0, 300.0, 310.0],
        pressures=[0.0],
    )
    assert [T for T, _, _ in read.rows] == [300.0, 310.0]
    (found,) = read.problems
    assert (found.stage, found.field, found.severity) == (
        "motor",
        "text",
        "warning",
    )
    assert found.message == (
        "The expression has no value at T = 290 K and p = 0 Pa: sqrt(-10) "
        "is not defined. That point is left out."
    )


# ---- a coefficient of an aerodynamic surface ----

from engine.builders.expressions import (  # noqa: E402
    OF_FLOW,
    ExpressionOfMany,
    coefficient_allowed,
    coefficient_function,
    coefficient_lead,
    coefficient_problems,
    coefficient_variables,
)

CN = coefficient_lead("cN")


def test_a_coefficient_can_use_rocketpys_names_for_its_variables():
    assert OF_FLOW == (
        "alpha",
        "beta",
        "mach",
        "reynolds",
        "pitch_rate",
        "yaw_rate",
        "roll_rate",
        "alpha_total",
        "phi",
        "alpha_deg",
        "beta_deg",
        "alpha_total_deg",
        "phi_deg",
    )
    for name in OF_FLOW:
        assert coefficient_problems(f"2 * {name}", (), CN) == []
        assert name in coefficient_allowed()


@pytest.mark.parametrize(
    "text, controls, used",
    [
        ("0.4 + 0.1 * mach**2", (), ("mach",)),
        ("2 * alpha if mach < 1 else 1.5 * alpha", (), ("alpha", "mach")),
        ("mach * alpha + reynolds / 1e6", (), ("alpha", "mach", "reynolds")),
        ("flap + 0.1 * mach", ("flap", "rudder"), ("mach", "flap")),
        ("rudder - flap", ("flap", "rudder"), ("flap", "rudder")),
        ("phi_deg + alpha_total", (), ("alpha_total", "phi_deg")),
        ("0.3 + pi", (), ()),
    ],
)
def test_a_coefficient_uses_its_variables_in_rocketpys_order(
    text, controls, used
):
    assert coefficient_problems(text, controls, CN) == []
    assert coefficient_variables(text, controls) == used
    f = coefficient_function(text, controls, CN)
    assert isinstance(f, ExpressionOfMany)
    assert f.variables == used


def test_a_coefficients_arguments_are_named_after_its_variables():
    import inspect

    f = coefficient_function(
        "2 * alpha if mach < 1 else 1.5 * alpha + flap", ("flap",), CN
    )
    assert list(inspect.signature(f).parameters) == ["alpha", "mach", "flap"]
    assert f(0.1, 0.5, 0.0) == pytest.approx(0.2)
    assert f(0.1, 2.0, 0.3) == pytest.approx(0.45)
    values = f(np.array([0.1, 0.2]), 0.5, 0.0)
    assert isinstance(values, np.ndarray)
    assert values.tolist() == pytest.approx([0.2, 0.4])
    assert f([0.1], [2.0], [1.0]) == pytest.approx([1.15])
    with pytest.raises(TypeError):
        f(0.1, 0.5)


def test_a_coefficient_of_no_variable_is_its_number():
    f = coefficient_function("0.2 + 0.1", (), CN)
    assert f.variables == ()
    assert f.value() == pytest.approx(0.3)
    with pytest.raises(ExpressionValueError) as error:
        coefficient_function("1 / 0", (), CN).value()
    assert str(error.value) == f"{CN} has no value: division by zero."


def test_a_coefficient_with_no_value_says_where():
    f = coefficient_function("1 / alpha + mach + flap", ("flap",), CN)
    with pytest.raises(ExpressionValueError) as error:
        f(0.0, 0.5, 0.25)
    assert str(error.value) == (
        f"{CN} has no value at alpha = 0 rad, mach = 0.5 and flap = 0.25: "
        "division by zero."
    )
    assert error.value.at == {"alpha": 0.0, "mach": 0.5, "flap": 0.25}
    g = coefficient_function("sqrt(-alpha_deg)", (), CN)
    with pytest.raises(ExpressionValueError) as error:
        g(1.0)
    assert str(error.value) == (
        f"{CN} has no value at alpha_deg = 1 deg: sqrt(-1) is not defined."
    )


@pytest.mark.parametrize(
    "text, controls, message",
    [
        (
            "x + mach",
            (),
            f"{CN} uses 'x', which is not known. {coefficient_allowed()}",
        ),
        (
            "flap * 2",
            (),
            f"{CN} uses 'flap', which is not known. {coefficient_allowed()}",
        ),
        (
            "0.4 + 0.1 * M**2",
            (),
            f"{CN} uses 'M' (the Mach number), which it cannot depend on. "
            f"{coefficient_allowed()}",
        ),
        (
            "2 * alpha +",
            (),
            f"{CN} cannot be read at its end: it is not a valid expression.",
        ),
        (
            "alpha + alpha_deg",
            (),
            f"{CN} uses both alpha and alpha_deg, the same angle in rad and "
            "in degrees: use one of them.",
        ),
        (
            "",
            ("flap",),
            f"{CN} is empty: write it with the angles alpha, beta, "
            "alpha_total and phi in rad (alpha_deg, beta_deg, alpha_total_deg "
            "and phi_deg in degrees), mach, reynolds, the reduced rates "
            "pitch_rate, yaw_rate and roll_rate, the control flap, such as "
            "0.4 + 0.1 * mach**2.",
        ),
    ],
)
def test_a_coefficient_refused_in_plain_words(text, controls, message):
    assert coefficient_problems(text, controls, CN) == [message]
    with pytest.raises(ValueError):
        coefficient_function(text, controls, CN)


def test_what_a_coefficient_can_use_names_the_controls():
    assert coefficient_allowed(("flap",)).startswith(
        "It can use the angles alpha, beta, alpha_total and phi in rad "
        "(alpha_deg, beta_deg, alpha_total_deg and phi_deg in degrees), "
        "mach, reynolds, the reduced rates pitch_rate, yaw_rate and "
        "roll_rate, the control flap, numbers, + - * / ** // %"
    )
    assert ", the controls flap and rudder, numbers" in coefficient_allowed(
        ("flap", "rudder")
    )


@pytest.mark.parametrize(
    "control, what",
    [
        ("e", "the constant e"),
        ("pi", "the constant pi"),
        ("sin", "the function sin"),
        ("max", "the function max"),
        ("mach", "the variable mach (the Mach number)"),
    ],
)
def test_a_control_named_like_a_word_of_the_expression_is_refused(
    control, what
):
    assert coefficient_problems("2 * alpha", (control,), CN) == [
        f"{CN} cannot be read: the control '{control}' is named like "
        f"{what}, and the expression could not tell them apart. Rename the "
        "control."
    ]


def test_a_coefficient_pickles_and_copies_with_its_named_arguments():
    import inspect

    f = coefficient_function("flap * mach + 1", ("flap",), CN)
    for copied in (pickle.loads(pickle.dumps(f)), copy.deepcopy(f)):
        assert (copied.text, copied.variables, copied.name) == (
            f.text,
            ("mach", "flap"),
            CN,
        )
        assert list(inspect.signature(copied).parameters) == ["mach", "flap"]
        assert copied(2.0, 0.5) == 2.0


def test_rocketpy_reads_a_coefficient_by_its_arguments():
    from rocketpy.rocket.aero_surface.aero_coefficient import AeroCoefficient

    coefficient = AeroCoefficient(
        coefficient_function("0.4 + 0.1 * mach**2 + flap", ("flap",), CN),
        control_variables=("flap",),
        name="cA",
    )
    assert coefficient.depends_on == ("mach", "flap")
    # alpha, beta, mach, reynolds, the three rates, then the control
    assert coefficient(0, 0, 2.0, 0, 0, 0, 0, 0.1) == pytest.approx(0.9)
