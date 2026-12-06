"""An expression of one or two variables, read safely: a thrust of the time
``t``, such as ``2000 * exp(-t / 3)`` or
``1500 if t < 2 else 1500 - 500 * (t - 2)``; a tank's quantity of the time,
such as ``0.5 * exp(-t / 2)``; a fluid's density of the temperature ``T``
and the pressure ``p``, such as ``1000 - 0.5 * (T - 273.15)``.

The text is never run as Python code. It is parsed with
``ast.parse(text, mode="eval")`` and its tree is checked node by node
against a short list of what such an expression needs: numbers, its
variables, the constants ``pi`` and ``e``, arithmetic, comparisons,
``and``, ``or``, ``not``, ``a if condition else b``, and a few functions of
``math``. The checked tree is then turned into nested Python functions that
compute it, every number as a float (so ``**`` cannot build a huge integer
and hang: it is ``math.pow``, which stops at an overflow).

Which variables an expression may use, and what it is called in the
messages ("The thrust expression", "The expression of the liquid's
density"), are given to each function: ``variables`` is ``OF_TIME`` (``t``,
in s), ``OF_STATE`` (``T`` in K, then ``p`` in Pa) or ``OF_MACH`` (``M``,
the Mach number, for a rocket's drag coefficient), and ``name`` leads
each message. Both default to the thrust's.

A coefficient of an aerodynamic surface is an expression of any number of
named variables: RocketPy's names for the arguments of a function given as
a coefficient (``OF_FLOW``: ``alpha``, ``mach`` and the rest) and the
surface's controls. :func:`coefficient_problems`,
:func:`coefficient_variables` and :func:`coefficient_function` read it;
the callable's arguments are named after the variables it uses, which is
how RocketPy tells what a coefficient depends on.

:func:`expression_problems` says what is wrong with a text, for the spec's
validator; :func:`expression_function` gives the callable handed to
RocketPy, and :func:`thrust_function` the one for ``thrust_source``. A value
that cannot be computed at some point (a division by zero, ``log(0)``,
``sqrt(-1)``, an overflow) raises :class:`ExpressionValueError`, a
``ValueError`` whose message is for a person, never a bare
``ZeroDivisionError`` from deep inside RocketPy.
"""

from __future__ import annotations

import ast
import inspect
import keyword
import math
import operator
from typing import Callable, Optional, Sequence, Union

import numpy as np

# The longest text taken, after stripping the spaces around it.
MAX_LENGTH = 500
# The deepest the expression's tree may be (a sum of n terms is n deep), so
# computing it never comes near Python's recursion limit.
MAX_DEPTH = 100

# The name of the time, in s, on the motor's clock (0 at ignition).
TIME = "t"
# The temperature, in K, and the pressure, in Pa, of a fluid.
TEMPERATURE = "T"
PRESSURE = "p"
# The Mach number, which has no unit.
MACH = "M"
# Each variable an expression can be given: what it is, and its unit.
VARIABLES: dict[str, tuple[str, str]] = {
    TIME: ("the time", "s"),
    TEMPERATURE: ("the temperature", "K"),
    PRESSURE: ("the pressure", "Pa"),
    MACH: ("the Mach number", ""),
}
# A quantity against time, and a density against the fluid's state.
OF_TIME: tuple[str, ...] = (TIME,)
OF_STATE: tuple[str, ...] = (TEMPERATURE, PRESSURE)
# A drag coefficient against the Mach number.
OF_MACH: tuple[str, ...] = (MACH,)
CONSTANTS: dict[str, float] = {"pi": math.pi, "e": math.e}

# RocketPy's names for the arguments of a function given as a coefficient of
# a generic surface, in RocketPy's order: its seven variables, then the
# other names a source may give them (the total angle of attack and the
# roll angle of the wind, which RocketPy works out from alpha and beta, and
# the angles in degrees). The surface's controls come after them. The rates
# are in reduced form, such as q * L / (2 * V) for the pitch rate.
FLOW_VARIABLES: dict[str, tuple[str, str]] = {
    "alpha": ("the angle of attack", "rad"),
    "beta": ("the sideslip angle", "rad"),
    "mach": ("the Mach number", ""),
    "reynolds": ("the Reynolds number", ""),
    "pitch_rate": ("the reduced pitch rate", ""),
    "yaw_rate": ("the reduced yaw rate", ""),
    "roll_rate": ("the reduced roll rate", ""),
    "alpha_total": ("the total angle of attack", "rad"),
    "phi": ("the roll angle of the wind", "rad"),
    "alpha_deg": ("the angle of attack", "deg"),
    "beta_deg": ("the sideslip angle", "deg"),
    "alpha_total_deg": ("the total angle of attack", "deg"),
    "phi_deg": ("the roll angle of the wind", "deg"),
}
OF_FLOW: tuple[str, ...] = tuple(FLOW_VARIABLES)
# The angle each name in degrees stands for: RocketPy takes one name for
# each angle.
IN_DEGREES: dict[str, str] = {
    "alpha_deg": "alpha",
    "beta_deg": "beta",
    "alpha_total_deg": "alpha_total",
    "phi_deg": "phi",
}
# What a control of the surface is, as messages say it.
CONTROL = ("a control", "")
# What a message says an empty expression could be, by its variables.
_EXAMPLES: dict[tuple[str, ...], str] = {
    OF_TIME: "0.5 * exp(-t / 2)",
    OF_STATE: "1000 - 0.5 * (T - 273.15)",
    OF_MACH: "0.4 + 0.1 * M**2",
    OF_FLOW: "0.4 + 0.1 * mach**2",
}

# What the thrust's messages start with.
THRUST = "The thrust expression"
# What a coefficient's messages start with, by its name.
COEFFICIENT = "The expression of {}"


def coefficient_lead(coefficient: str) -> str:
    """What the messages of a coefficient's expression start with: "The
    expression of cN"."""
    return COEFFICIENT.format(coefficient)


def _floor(x: float) -> float:
    return float(math.floor(x)) if math.isfinite(x) else x


def _ceil(x: float) -> float:
    return float(math.ceil(x)) if math.isfinite(x) else x


# Each function, and how many numbers it takes: (fewest, most), None for no
# most.
FUNCTIONS: dict[str, tuple[Callable, int, Optional[int]]] = {
    "sin": (math.sin, 1, 1),
    "cos": (math.cos, 1, 1),
    "tan": (math.tan, 1, 1),
    "asin": (math.asin, 1, 1),
    "acos": (math.acos, 1, 1),
    "atan": (math.atan, 1, 1),
    "atan2": (math.atan2, 2, 2),
    "sinh": (math.sinh, 1, 1),
    "cosh": (math.cosh, 1, 1),
    "tanh": (math.tanh, 1, 1),
    "exp": (math.exp, 1, 1),
    "log": (math.log, 1, 1),
    "log10": (math.log10, 1, 1),
    "sqrt": (math.sqrt, 1, 1),
    "abs": (abs, 1, 1),
    "min": (min, 2, None),
    "max": (max, 2, None),
    "floor": (_floor, 1, 1),
    "ceil": (_ceil, 1, 1),
}


def _variables(variables: Sequence[str]) -> tuple[str, ...]:
    """``variables`` as a tuple, checked: one or two of ``VARIABLES``, each
    once. Anything else is a mistake in the engine, not in the text."""
    names = tuple(variables)
    if not 1 <= len(names) <= 2 or len(set(names)) != len(names):
        raise ValueError(f"An expression takes one or two variables: {names}")
    for name in names:
        if name not in VARIABLES:
            raise ValueError(f"'{name}' is not a variable an expression takes")
    return names


def _described(name: str) -> str:
    """A variable as messages name it: "t (the time in s)"."""
    return f"{name} ({_said(name)})"


def _said(name: str) -> str:
    """What a variable is, with its unit if it has one: "the time in s",
    "the Mach number". A name that is not a variable is a control."""
    what, unit = _about(name)
    return f"{what} in {unit}" if unit else what


def _about(name: str) -> tuple[str, str]:
    """What a variable is, and its unit: one of ``VARIABLES``, one of
    ``FLOW_VARIABLES``, else a control."""
    return VARIABLES.get(name) or FLOW_VARIABLES.get(name) or CONTROL


def _listed(items: Sequence[str]) -> str:
    if len(items) == 1:
        return items[0]
    return f"{', '.join(items[:-1])} and {items[-1]}"


def allowed(variables: Sequence[str] = OF_TIME) -> str:
    """The sentence saying what an expression of ``variables`` can use."""
    names = _variables(variables)
    return _allowed(_listed([_described(name) for name in names]))


def coefficient_allowed(controls: Sequence[str] = ()) -> str:
    """The sentence saying what a coefficient's expression can use, on a
    surface with ``controls``."""
    return _allowed(_flow_uses(tuple(controls)))


def _allowed(uses: str) -> str:
    """The sentence saying what an expression can use: ``uses``, its
    variables as messages name them, then the rest of the language."""
    return (
        f"It can use {uses}, numbers, + - * / ** // %, comparisons "
        "(< <= > >= == !=) with and, or, not, 'a if condition else b', pi, "
        f"e, and the functions {', '.join(FUNCTIONS)}."
    )


def _flow_uses(controls: tuple[str, ...]) -> str:
    """The variables of a coefficient as messages name them, shorter than
    one by one: there are thirteen of them, and the controls."""
    degrees = _listed(list(IN_DEGREES))
    angles = _listed([IN_DEGREES[name] for name in IN_DEGREES])
    said = (
        f"the angles {angles} in rad ({degrees} in degrees), mach, "
        "reynolds, the reduced rates pitch_rate, yaw_rate and roll_rate"
    )
    if controls:
        which = "control" if len(controls) == 1 else "controls"
        said += f", the {which} {_listed(list(controls))}"
    return said


def _word(name: str) -> Optional[str]:
    """What ``name`` is in the expression's own language, as messages say
    it ("the constant e", "the function sin", "the word if"), or None for
    a name it does not use."""
    if name in CONSTANTS:
        return f"the constant {name}"
    if name in FUNCTIONS:
        return f"the function {name}"
    if keyword.iskeyword(name):
        return f"the word {name}"
    return None


# What the thrust's expression can use.
ALLOWED = allowed(OF_TIME)

_BINARY: dict[type, str] = {
    ast.Add: "+",
    ast.Sub: "-",
    ast.Mult: "*",
    ast.Div: "/",
    ast.Pow: "**",
    ast.FloorDiv: "//",
    ast.Mod: "%",
}
_COMPARE: dict[type, Callable] = {
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
}
# What a person would call a construct that is not allowed.
_REFUSED_OPERATORS: dict[type, str] = {
    ast.BitXor: "^ (write ** for a power)",
    ast.BitAnd: "&",
    ast.BitOr: "|",
    ast.LShift: "<<",
    ast.RShift: ">>",
    ast.MatMult: "@",
    ast.Invert: "~",
    ast.In: "in",
    ast.NotIn: "not in",
    ast.Is: "is",
    ast.IsNot: "is not",
}
_REFUSED_NODES: dict[type, str] = {
    ast.Attribute: "an attribute (a name after a dot)",
    ast.Subscript: "indexing with [ ]",
    ast.Lambda: "a lambda",
    ast.ListComp: "a list comprehension",
    ast.SetComp: "a set comprehension",
    ast.DictComp: "a dictionary comprehension",
    ast.GeneratorExp: "a generator",
    ast.List: "a list",
    ast.Tuple: "a tuple",
    ast.Set: "a set",
    ast.Dict: "a dictionary",
    ast.JoinedStr: "a formatted string",
    ast.NamedExpr: "an assignment (:=)",
    ast.Starred: "an argument with *",
    ast.Await: "await",
    ast.Yield: "yield",
    ast.YieldFrom: "yield",
    ast.Slice: "a slice",
}

# A computed value: a float, or a bool from a comparison. A compiled piece
# of the tree takes the values of the variables, in their order.
Value = Union[float, bool]
Compiled = Callable[[tuple], Value]


def _point(variables: tuple[str, ...], values: tuple) -> str:
    """Where an expression is read, as messages say it: "t = 2 s", "T = 300
    K and p = 101325 Pa"."""
    return _listed(
        [
            f"{name} = {value:g} {_about(name)[1]}".rstrip()
            for name, value in zip(variables, values)
        ]
    )


class ExpressionValueError(ValueError):
    """The expression has no value at ``values`` (a number for one variable,
    a tuple of them in the order of ``variables``), for ``reason`` (a
    phrase: "division by zero", "log(0) is not defined").

    ``at`` maps each variable to its value there; ``time`` is the value of
    ``t``, None for an expression without it."""

    def __init__(
        self,
        values,
        reason: str,
        variables: Sequence[str] = OF_TIME,
        name: str = THRUST,
    ):
        if not isinstance(values, tuple):
            values = (values,)
        self.variables = tuple(variables)
        self.values = tuple(float(value) for value in values)
        self.at = dict(zip(self.variables, self.values))
        self.time = self.at.get(TIME)
        self.reason = reason
        where = (
            f" at {_point(self.variables, self.values)}"
            if self.variables
            else ""
        )
        super().__init__(f"{name} has no value{where}: {reason}.")


class _NoValue(Exception):
    """Raised inside the computation, with the reason, and turned into an
    :class:`ExpressionValueError` with the point."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


class _Refused(Exception):
    """A text that is not an expression this module takes."""

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class _Reader:
    """What a text is read as: its variables, and the name its messages
    start with.

    Without ``controls`` the variables are one or two of ``VARIABLES``.
    With them (an empty tuple for a surface that has none) the text is a
    coefficient: ``variables`` are some of ``FLOW_VARIABLES``, each once,
    and the controls come after them."""

    def __init__(
        self,
        variables: Sequence[str],
        name: str,
        controls: Optional[Sequence[str]] = None,
    ):
        if controls is None:
            self.fixed = _variables(variables)
            self.variables = self.fixed
            uses = _listed([_described(name) for name in self.variables])
        else:
            self.fixed = _flow_variables(variables)
            controls = _controls(controls)
            self.variables = self.fixed + controls
            described = [_described(name) for name in self.variables]
            if self.fixed == OF_FLOW:
                uses = _flow_uses(controls)
            else:
                uses = _listed(described) if described else "no variable"
        self.uses = uses
        self.lead = name
        self.allowed = _allowed(uses)
        self.index = {variable: k for k, variable in enumerate(self.variables)}
        # A variable to write a function with, in a message.
        self.first = self.variables[0] if self.variables else "x"

    def empty(self) -> str:
        """What is said of a text with nothing in it."""
        if self.lead == THRUST:
            return (
                "Write the thrust as an expression of t, such as "
                "2000 * exp(-t / 3)."
            )
        example = _EXAMPLES.get(self.fixed)
        such = f", such as {example}" if example else ""
        return f"{self.lead} is empty: write it with {self.uses}{such}."


def _flow_variables(variables: Sequence[str]) -> tuple[str, ...]:
    """``variables`` as a tuple, checked: some of ``FLOW_VARIABLES``, each
    once. Anything else is a mistake in the engine, not in the text."""
    names = tuple(variables)
    if len(set(names)) != len(names):
        raise ValueError(f"A coefficient names a variable twice: {names}")
    for name in names:
        if name not in FLOW_VARIABLES:
            raise ValueError(f"'{name}' is not a variable of a coefficient")
    return names


def _controls(controls: Sequence[str]) -> tuple[str, ...]:
    """``controls`` as a tuple, checked: names an expression can be
    written with, none of the expression's own words nor a variable of a
    coefficient, each once. :func:`coefficient_problems` says so of
    controls named like those; anything else is a mistake in the engine."""
    names = tuple(controls)
    if len(set(names)) != len(names):
        raise ValueError(f"A control is named twice: {names}")
    for name in names:
        if (
            not isinstance(name, str)
            or not name.isidentifier()
            or _word(name) is not None
            or name in FLOW_VARIABLES
        ):
            raise ValueError(f"'{name}' cannot be the name of a control")
    return names


# ---- the functions ----


def expression_problems(
    text: str, variables: Sequence[str] = OF_TIME, name: str = THRUST
) -> list[str]:
    """What is wrong with ``text`` as an expression of ``variables``, each a
    sentence for a person starting with ``name``; empty when it can be
    computed."""
    return _problems(text, _Reader(variables, name))


def _problems(text: str, reader: _Reader) -> list[str]:
    """What is wrong with ``text`` read by ``reader``."""
    try:
        tree = _tree(text, reader)
    except _Refused as refused:
        return [refused.message]
    problems: list[str] = []
    _check(tree, text.strip(), problems, reader)
    return list(dict.fromkeys(problems))


def used_variables(text: str, variables: Sequence[str] = OF_TIME) -> set:
    """The variables of ``variables`` that ``text``, an expression that has
    no problems, uses."""
    tree = _tree(text, _Reader(variables, THRUST))
    return {
        node.id
        for node in ast.walk(tree)
        if isinstance(node, ast.Name) and node.id in variables
    }


def expression_function(
    text: str, variables: Sequence[str] = OF_TIME, name: str = THRUST
) -> "Expression":
    """The callable for ``text``, an expression of ``variables``: ``f(t)``
    for one variable, ``f(T, p)`` for two, the arguments in the order of
    ``variables``. Raises ``ValueError`` with the first of
    :func:`expression_problems` when the text is not an expression."""
    if len(_variables(variables)) == 1:
        return ExpressionOfOne(text, variables, name)
    return ExpressionOfTwo(text, variables, name)


def thrust_function(text: str) -> "ExpressionOfOne":
    """The callable ``f(t)`` for ``text``, which RocketPy takes as
    ``thrust_source``. Raises ``ValueError`` with the first of
    :func:`expression_problems` when the text is not an expression."""
    return ExpressionOfOne(text)


class Expression:
    """An expression as a function of its variables. A point at which there
    is no finite value raises :class:`ExpressionValueError`. It pickles and
    copies as its text, its variables and its name.

    RocketPy's ``Function`` counts the arguments of a callable to know its
    dimension, so each number of variables has its own class, whose call
    takes that many arguments.
    """

    def __init__(
        self,
        text: str,
        variables: Sequence[str] = OF_TIME,
        name: str = THRUST,
    ):
        reader = self._reader(variables, name)
        problems = _problems(text, reader)
        if problems:
            raise ValueError(problems[0])
        self.text = text
        self.variables = reader.variables
        self.name = name
        self._compute = _compile(_tree(text, reader).body, reader.index)

    @staticmethod
    def _reader(variables: Sequence[str], name: str) -> _Reader:
        return _Reader(variables, name)

    def value(self, *values: float) -> float:
        """The expression at ``values``, one for each variable in order, a
        finite float."""
        point = tuple(float(value) for value in values)
        try:
            value = float(self._compute(point))
        except _NoValue as missing:
            raise self._error(point, missing.reason) from None
        if math.isnan(value):
            raise self._error(point, "it is not a number")
        if math.isinf(value):
            raise self._error(point, "it is infinite")
        return value

    def _error(self, point: tuple, reason: str) -> ExpressionValueError:
        return ExpressionValueError(point, reason, self.variables, self.name)

    def __getstate__(self):
        return {
            "text": self.text,
            "variables": self.variables,
            "name": self.name,
        }

    def __setstate__(self, state):
        self.__init__(
            state["text"],
            state.get("variables", OF_TIME),
            state.get("name", THRUST),
        )

    def __repr__(self):
        return (
            f"{type(self).__name__}({self.text!r}, "
            f"variables={self.variables!r})"
        )


class ExpressionOfOne(Expression):
    """An expression of one variable (the time, for a thrust or a tank's
    quantity). Called with a number it gives a float; with a list (or a
    tuple), a list of floats; with a numpy array, an array of the same
    shape."""

    def __call__(self, x):
        if isinstance(x, np.ndarray):
            values = [self.value(float(v)) for v in x.ravel()]
            return np.asarray(values, dtype=float).reshape(x.shape)
        if isinstance(x, (list, tuple)):
            return [self(v) for v in x]
        return self.value(float(x))


class ExpressionOfTwo(Expression):
    """An expression of two variables (a density of the temperature and the
    pressure), taken by position. Called with two numbers it gives a float;
    with arrays (or an array and a number), an array of their broadcast
    shape; with lists (or tuples), a list."""

    def __call__(self, x, y):
        arrays = isinstance(x, np.ndarray) or isinstance(y, np.ndarray)
        if (
            arrays
            or isinstance(x, (list, tuple))
            or isinstance(y, (list, tuple))
        ):
            xs, ys = np.broadcast_arrays(
                np.asarray(x, dtype=float), np.asarray(y, dtype=float)
            )
            values = np.asarray(
                [
                    self.value(float(a), float(b))
                    for a, b in zip(xs.ravel(), ys.ravel())
                ],
                dtype=float,
            ).reshape(xs.shape)
            return values if arrays else values.tolist()
        return self.value(float(x), float(y))


class ExpressionOfMany(Expression):
    """An expression of any number of named variables (a coefficient of an
    aerodynamic surface): some of ``FLOW_VARIABLES``, in their order, then
    controls. Its arguments are named after them, as RocketPy reads a
    function given as a coefficient, so it depends on those alone. Called
    with numbers it gives a float; with arrays (or arrays and numbers), an
    array of their broadcast shape; with lists (or tuples), a list."""

    def __init__(
        self,
        text: str,
        variables: Sequence[str],
        name: str = THRUST,
    ):
        super().__init__(text, variables, name)
        self.__signature__ = inspect.Signature(
            inspect.Parameter(
                variable, inspect.Parameter.POSITIONAL_OR_KEYWORD
            )
            for variable in self.variables
        )

    @staticmethod
    def _reader(variables: Sequence[str], name: str) -> _Reader:
        names = tuple(variables)
        flow = [variable for variable in names if variable in FLOW_VARIABLES]
        controls = [variable for variable in names if variable not in flow]
        return _Reader(flow, name, controls)

    def __call__(self, *values):
        if len(values) != len(self.variables):
            raise TypeError(
                f"{self!r} takes {len(self.variables)} values, "
                f"{len(values)} given"
            )
        arrays = any(isinstance(v, np.ndarray) for v in values)
        if arrays or any(isinstance(v, (list, tuple)) for v in values):
            columns = np.broadcast_arrays(
                *(np.asarray(v, dtype=float) for v in values)
            )
            shape = columns[0].shape if columns else ()
            flat = [column.ravel() for column in columns]
            computed = np.asarray(
                [
                    self.value(*(float(c[k]) for c in flat))
                    for k in range(int(np.prod(shape)))
                ],
                dtype=float,
            ).reshape(shape)
            return computed if arrays else computed.tolist()
        return self.value(*(float(v) for v in values))


# The thrust's callable, by the name it had when it was the only one.
ThrustExpression = ExpressionOfOne


# ---- a coefficient of an aerodynamic surface ----


def coefficient_problems(
    text: str, controls: Sequence[str] = (), name: str = THRUST
) -> list[str]:
    """What is wrong with ``text`` as a coefficient's expression on a
    surface with ``controls``, each a sentence for a person starting with
    ``name`` (see :func:`coefficient_lead`); empty when it can be computed.

    A control named like one of the expression's own words (``e``,
    ``sin``) or like a variable of a coefficient (``mach``) could not be
    told apart from it: the expression is refused, and the message says
    which control to rename."""
    controls = tuple(controls)
    for control in controls:
        word = _word(control)
        if word is None and control in FLOW_VARIABLES:
            word = f"the variable {control} ({_said(control)})"
        if word is not None:
            return [
                f"{name} cannot be read: the control '{control}' is named "
                f"like {word}, and the expression could not tell them "
                "apart. Rename the control."
            ]
    reader = _Reader(OF_FLOW, name, controls)
    problems = _problems(text, reader)
    if problems:
        return problems
    used = _used(text, reader)
    for degrees, angle in IN_DEGREES.items():
        if degrees in used and angle in used:
            problems.append(
                f"{name} uses both {angle} and {degrees}, the same angle in "
                "rad and in degrees: use one of them."
            )
    return problems


def coefficient_variables(
    text: str, controls: Sequence[str] = ()
) -> tuple[str, ...]:
    """The variables ``text``, a coefficient's expression that has no
    problems, uses: those of ``FLOW_VARIABLES`` in their order, then the
    controls in theirs."""
    return _used(text, _Reader(OF_FLOW, THRUST, controls))


def coefficient_function(
    text: str, controls: Sequence[str] = (), name: str = THRUST
) -> ExpressionOfMany:
    """The callable for ``text``, a coefficient's expression on a surface
    with ``controls``: a function of the variables it uses, in the order of
    :func:`coefficient_variables`, its arguments named after them. An
    expression that uses none is a function of nothing, whose ``value()``
    is its number. Raises ``ValueError`` with the first of
    :func:`coefficient_problems` when the text is not such an
    expression."""
    problems = coefficient_problems(text, controls, name)
    if problems:
        raise ValueError(problems[0])
    return ExpressionOfMany(text, coefficient_variables(text, controls), name)


def _used(text: str, reader: _Reader) -> tuple[str, ...]:
    """The variables of ``reader`` that ``text`` uses, in their order."""
    names = {
        node.id
        for node in ast.walk(_tree(text, reader))
        if isinstance(node, ast.Name)
    }
    return tuple(
        variable for variable in reader.variables if variable in names
    )


def sample(function: ExpressionOfOne, times) -> list[tuple[float, float]]:
    """``function``, an expression of one variable, at each of ``times``, in
    order, as (time, value) pairs. Raises :class:`ExpressionValueError` at
    the first time it has no finite value."""
    return [(float(t), function.value(float(t))) for t in times]


# ---- reading and checking ----


def _tree(text: str, reader: _Reader) -> ast.Expression:
    """``text`` parsed, or :class:`_Refused` with why it cannot be."""
    lead = reader.lead
    if not isinstance(text, str):
        raise _Refused(f"{lead} must be text.")
    stripped = text.strip()
    if not stripped:
        raise _Refused(reader.empty())
    if len(stripped) > MAX_LENGTH:
        raise _Refused(
            f"{lead} is {len(stripped)} characters long: keep it to "
            f"{MAX_LENGTH} at most."
        )
    try:
        tree = ast.parse(stripped, mode="eval")
    except SyntaxError as error:
        raise _Refused(_syntax_message(stripped, error, lead)) from None
    except (RecursionError, MemoryError, ValueError):
        raise _Refused(
            f"{lead} is nested too deeply to be read: write it more " "simply."
        ) from None
    if _depth(tree.body) > MAX_DEPTH:
        raise _Refused(
            f"{lead} is nested more than {MAX_DEPTH} levels deep: write "
            "it more simply."
        )
    return tree


def _syntax_message(text: str, error: SyntaxError, lead: str) -> str:
    """Where in ``text`` it cannot be read, and what Python says of it."""
    what = (error.msg or "invalid syntax").strip()
    if what.startswith("invalid syntax"):
        what = "it is not a valid expression" + what[len("invalid syntax") :]
    lines = text.splitlines(keepends=True) or [text]
    line = min(max(error.lineno or 1, 1), len(lines))
    offset = error.offset or 0
    position = sum(len(earlier) for earlier in lines[: line - 1]) + offset
    if 1 <= position <= len(text):
        found = text[position - 1]
        where = f"at character {position}" + (
            "" if found.isspace() else f" ('{found}')"
        )
    else:
        where = "at its end"
    sentence = f"{lead} cannot be read {where}: {what}"
    return sentence if sentence.endswith((".", "?")) else f"{sentence}."


def _depth(node: ast.AST) -> int:
    """How deep the tree under ``node`` is, found without recursion."""
    deepest = 0
    stack = [(node, 1)]
    while stack:
        current, depth = stack.pop()
        deepest = max(deepest, depth)
        if depth > MAX_DEPTH:
            break
        stack.extend(
            (child, depth + 1) for child in ast.iter_child_nodes(current)
        )
    return deepest


def _quoted(text: str, node: ast.AST) -> str:
    segment = ast.get_source_segment(text, node)
    return f"'{segment}'" if segment else "something"


def _refused(text: str, node: ast.AST, what: str, reader: _Reader) -> str:
    return (
        f"{reader.lead} uses {_quoted(text, node)}: {what} is not allowed. "
        f"{reader.allowed}"
    )


def _check(
    node: ast.AST, text: str, problems: list[str], reader: _Reader
) -> None:
    """Add to ``problems`` what is not allowed in the tree under ``node``."""

    def check(child: ast.AST) -> None:
        _check(child, text, problems, reader)

    def operator_refused(what: str) -> None:
        problems.append(_refused(text, node, what, reader))

    if isinstance(node, ast.Expression):
        check(node.body)
    elif isinstance(node, ast.Constant):
        _check_constant(node, text, problems, reader)
    elif isinstance(node, ast.Name):
        _check_name(node, problems, reader)
    elif isinstance(node, ast.BinOp):
        if type(node.op) not in _BINARY:
            operator_refused(
                f"the operator {_REFUSED_OPERATORS[type(node.op)]}"
            )
        check(node.left)
        check(node.right)
    elif isinstance(node, ast.UnaryOp):
        if not isinstance(node.op, (ast.UAdd, ast.USub, ast.Not)):
            operator_refused(
                f"the operator {_REFUSED_OPERATORS[type(node.op)]}"
            )
        check(node.operand)
    elif isinstance(node, ast.BoolOp):
        for value in node.values:
            check(value)
    elif isinstance(node, ast.Compare):
        for op in node.ops:
            if type(op) not in _COMPARE:
                operator_refused(
                    f"the comparison {_REFUSED_OPERATORS[type(op)]}"
                )
        check(node.left)
        for comparator in node.comparators:
            check(comparator)
    elif isinstance(node, ast.IfExp):
        check(node.test)
        check(node.body)
        check(node.orelse)
    elif isinstance(node, ast.Call):
        _check_call(node, text, problems, reader)
    else:
        what = _REFUSED_NODES.get(type(node), "this")
        problems.append(_refused(text, node, what, reader))


def _check_constant(
    node: ast.Constant, text: str, problems: list[str], reader: _Reader
) -> None:
    lead, allowed_ = reader.lead, reader.allowed
    value = node.value
    if isinstance(value, bool) or value is None or value is Ellipsis:
        problems.append(
            f"{lead} uses {_quoted(text, node)}, which is not a number. "
            f"{allowed_}"
        )
    elif isinstance(value, complex):
        problems.append(
            f"{lead} uses {_quoted(text, node)}, an imaginary number: "
            f"only real numbers are allowed. {allowed_}"
        )
    elif isinstance(value, (str, bytes)):
        problems.append(
            f"{lead} uses the text "
            f"{ast.get_source_segment(text, node) or repr(value)}: only "
            f"numbers are allowed. {allowed_}"
        )
    elif isinstance(value, int):
        try:
            float(value)
        except OverflowError:
            problems.append(
                f"{lead} uses a whole number of {len(str(value))} digits, "
                "too large to compute with: write it as, say, 1e300."
            )


def _check_name(node: ast.Name, problems: list[str], reader: _Reader) -> None:
    name = node.id
    lead = reader.lead
    if name in reader.index or name in CONSTANTS:
        return
    if name in FUNCTIONS:
        problems.append(
            f"{lead} uses the function '{name}' without calling it: write "
            f"it with its numbers in brackets, as in "
            f"{name}({reader.first})."
        )
        return
    if name in VARIABLES and lead != THRUST:
        # A variable another kind of expression takes (the time in a
        # density, say). The thrust's words are kept as they were.
        problems.append(
            f"{lead} uses '{name}' ({_said(name)}), which it cannot "
            f"depend on. {reader.allowed}"
        )
        return
    problems.append(
        f"{lead} uses '{name}', which is not known. {reader.allowed}"
    )


def _check_call(
    node: ast.Call, text: str, problems: list[str], reader: _Reader
) -> None:
    lead, allowed_ = reader.lead, reader.allowed
    first = reader.first
    if not isinstance(node.func, ast.Name):
        if isinstance(node.func, ast.Attribute):
            hint = (
                f" Write {node.func.attr}(...) instead."
                if node.func.attr in FUNCTIONS
                else ""
            )
            problems.append(
                f"{lead} uses {_quoted(text, node.func)}: an attribute (a "
                f"name after a dot) is not allowed.{hint} {allowed_}"
            )
        else:
            problems.append(
                f"{lead} calls {_quoted(text, node.func)}, which is not a "
                f"function it knows. {allowed_}"
            )
        for argument in node.args:
            if not isinstance(argument, ast.Starred):
                _check(argument, text, problems, reader)
        return
    name = node.func.id
    if name not in FUNCTIONS:
        problems.append(
            f"{lead} calls '{name}', which is not a function it knows. "
            f"{allowed_}"
        )
    if node.keywords:
        problems.append(
            f"{lead} gives '{name}' a named argument "
            f"({_quoted(text, node.keywords[0])}): give its numbers by "
            f"position only, as in {name}({first})."
        )
    starred = [a for a in node.args if isinstance(a, ast.Starred)]
    if starred:
        problems.append(
            f"{lead} gives '{name}' an argument with * "
            f"({_quoted(text, starred[0])}): give its numbers one by one."
        )
    if name in FUNCTIONS and not node.keywords and not starred:
        _, fewest, most = FUNCTIONS[name]
        given = len(node.args)
        if given < fewest or (most is not None and given > most):
            wanted = f"{fewest} or more" if most is None else f"{fewest}"
            problems.append(
                f"{lead} gives '{name}' {given} "
                f"{'number' if given == 1 else 'numbers'}, and it takes "
                f"{wanted} {'number' if wanted == '1' else 'numbers'}."
            )
    for argument in node.args:
        if not isinstance(argument, ast.Starred):
            _check(argument, text, problems, reader)


# ---- computing ----


def _compile(node: ast.AST, index: dict[str, int]) -> Compiled:
    """The checked tree under ``node`` as a function of the values of the
    variables, a tuple in the order ``index`` gives their positions."""

    def compiled(child: ast.AST) -> Compiled:
        return _compile(child, index)

    if isinstance(node, ast.Constant):
        value = float(node.value)
        return lambda v: value
    if isinstance(node, ast.Name):
        if node.id in index:
            k = index[node.id]
            return lambda v: v[k]
        constant = CONSTANTS[node.id]
        return lambda v: constant
    if isinstance(node, ast.UnaryOp):
        operand = compiled(node.operand)
        if isinstance(node.op, ast.USub):
            return lambda v: -operand(v)
        if isinstance(node.op, ast.UAdd):
            return lambda v: +operand(v)
        return lambda v: not operand(v)
    if isinstance(node, ast.BinOp):
        return _binary(
            type(node.op), compiled(node.left), compiled(node.right)
        )
    if isinstance(node, ast.BoolOp):
        values = [compiled(value) for value in node.values]
        if isinstance(node.op, ast.And):

            def both(v):
                result = True
                for value in values:
                    result = value(v)
                    if not result:
                        return result
                return result

            return both

        def either(v):
            result = False
            for value in values:
                result = value(v)
                if result:
                    return result
            return result

        return either
    if isinstance(node, ast.Compare):
        left = compiled(node.left)
        pairs = [
            (_COMPARE[type(op)], compiled(comparator))
            for op, comparator in zip(node.ops, node.comparators)
        ]

        def compare(v):
            a = left(v)
            for test, right in pairs:
                b = right(v)
                if not test(a, b):
                    return False
                a = b
            return True

        return compare
    if isinstance(node, ast.IfExp):
        test = compiled(node.test)
        body = compiled(node.body)
        orelse = compiled(node.orelse)
        return lambda v: body(v) if test(v) else orelse(v)
    if isinstance(node, ast.Call):
        name = node.func.id
        function = FUNCTIONS[name][0]
        arguments = [compiled(argument) for argument in node.args]

        def call(v):
            values = [float(argument(v)) for argument in arguments]
            try:
                return function(*values)
            except ValueError:
                raise _NoValue(
                    f"{name}({_numbers(values)}) is not defined"
                ) from None
            except OverflowError:
                raise _NoValue(
                    f"{name}({_numbers(values)}) is too large"
                ) from None

        return call
    raise AssertionError(f"unchecked node {type(node).__name__}")


def _binary(op: type, left: Compiled, right: Compiled) -> Compiled:
    if op is ast.Add:
        return lambda v: left(v) + right(v)
    if op is ast.Sub:
        return lambda v: left(v) - right(v)
    if op is ast.Mult:
        return lambda v: left(v) * right(v)
    if op is ast.Pow:

        def power(v):
            a, b = float(left(v)), float(right(v))
            try:
                return math.pow(a, b)
            except ValueError:
                raise _NoValue(
                    f"{_number(a)} ** {_number(b)} is not a real number"
                ) from None
            except OverflowError:
                raise _NoValue(
                    f"{_number(a)} ** {_number(b)} is too large"
                ) from None

        return power
    divide = {
        ast.Div: operator.truediv,
        ast.FloorDiv: operator.floordiv,
        ast.Mod: operator.mod,
    }[op]

    def divided(v):
        a, b = float(left(v)), float(right(v))
        try:
            return divide(a, b)
        except ZeroDivisionError:
            raise _NoValue("division by zero") from None
        except OverflowError:
            raise _NoValue("a division too large") from None

    return divided


def _numbers(values: list[float]) -> str:
    return ", ".join(f"{value:g}" for value in values)


def _number(value: float) -> str:
    """``value`` as it is written in an expression: in brackets when it is
    negative, so that ``(-8) ** 0.5`` does not read as ``-(8 ** 0.5)``."""
    return f"({value:g})" if value < 0 else f"{value:g}"
