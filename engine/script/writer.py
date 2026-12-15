"""Python source written from values: literals, calls and statements, laid
out as Black lays them out, at most 79 columns wide.

A value is a Python value (``None``, a bool, a number, a string, a tuple, a
list or a dict of them), :class:`Raw` source, or a :class:`Call`. A table of
numbers that does not fit on one line is wrapped with as many rows on each
line as fit, so a long table stays short to read.
"""

from __future__ import annotations

import inspect
import keyword
import math
from dataclasses import dataclass, field
from typing import Any, Optional

WIDTH = 79
INDENT = 4


class Raw(str):
    """Source written as it is, such as ``rocket.area`` or ``math.inf``."""


@dataclass
class Call:
    """A call: ``function(positional, ..., name=value, ...)``."""

    function: str
    positional: list = field(default_factory=list)
    keywords: list[tuple[str, Any]] = field(default_factory=list)


@dataclass
class Imports:
    """What the written code needs imported: names from modules, and
    modules imported whole (``math``, ``numpy as np``)."""

    names: dict[str, set[str]] = field(default_factory=dict)
    modules: set[str] = field(default_factory=set)

    def add(self, module: str, *names: str) -> None:
        self.names.setdefault(module, set()).update(names)

    def module(self, name: str) -> None:
        self.modules.add(name)

    def update(self, other: "Imports") -> None:
        for module, names in other.names.items():
            self.add(module, *names)
        self.modules |= other.modules

    def bound(self) -> set[str]:
        """The names these imports bind."""
        names = {"np" if m == "numpy" else m for m in self.modules}
        for found in self.names.values():
            names |= found
        return names


def uses_math(value) -> bool:
    """Whether writing ``value`` writes ``math.inf`` or ``math.nan``."""
    if isinstance(value, float):
        return not math.isfinite(value)
    if isinstance(value, (list, tuple)):
        return any(uses_math(item) for item in value)
    if isinstance(value, dict):
        return any(uses_math(v) for v in value.values())
    if isinstance(value, Call):
        return any(uses_math(v) for v in value.positional) or any(
            uses_math(v) for _, v in value.keywords
        )
    return False


# ---- one line ----


def flat(value) -> str:
    """``value`` written on one line."""
    if isinstance(value, Raw):
        return str(value)
    if isinstance(value, Call):
        return f"{value.function}({', '.join(_arguments(value))})"
    if value is None or isinstance(value, bool):
        return repr(value)
    if isinstance(value, int):
        return repr(value)
    if isinstance(value, float):
        return _float(value)
    if isinstance(value, str):
        return string(value)
    if isinstance(value, tuple):
        items = [flat(item) for item in value]
        if len(items) == 1:
            return f"({items[0]},)"
        return f"({', '.join(items)})"
    if isinstance(value, list):
        return f"[{', '.join(flat(item) for item in value)}]"
    if isinstance(value, dict):
        pairs = ", ".join(f"{flat(k)}: {flat(v)}" for k, v in value.items())
        return f"{{{pairs}}}"
    raise TypeError(f"cannot write {type(value).__name__} as Python")


def _float(value: float) -> str:
    if math.isnan(value):
        return "math.nan"
    if math.isinf(value):
        return "math.inf" if value > 0 else "-math.inf"
    return repr(value)


def string(text: str) -> str:
    """``text`` as a string literal, in double quotes where it can be."""
    written = repr(text)
    if written.startswith("'") and '"' not in text:
        written = '"' + written[1:-1].replace("\\'", "'") + '"'
    return written


def _arguments(call: Call) -> list[str]:
    return [flat(v) for v in call.positional] + [
        f"{name}={flat(v)}" for name, v in call.keywords
    ]


# ---- several lines ----


def fits(text: str, indent: int) -> bool:
    return "\n" not in text and indent + len(text) <= WIDTH


def wrapped(value, indent: int) -> str:
    """``value``, a call or a collection, opened on the current line and
    closed on its own line at ``indent``."""
    inner = indent + INDENT
    pad = " " * inner
    if isinstance(value, Call):
        items = [_item(v, inner) for v in value.positional] + [
            _item(v, inner, f"{name}=") for name, v in value.keywords
        ]
        body = "".join(f"{pad}{item},\n" for item in items)
        return f"{value.function}(\n{body}{' ' * indent})"
    if isinstance(value, dict):
        opener, closer = "{", "}"
        items = [_item(v, inner, f"{flat(k)}: ") for k, v in value.items()]
        body = "".join(f"{pad}{item},\n" for item in items)
    elif isinstance(value, (list, tuple)):
        opener, closer = ("[", "]") if isinstance(value, list) else ("(", ")")
        body = _rows(value, inner)
    else:
        raise TypeError(f"cannot wrap {type(value).__name__}")
    return f"{opener}\n{body}{' ' * indent}{closer}"


def _item(value, indent: int, lead: str = "") -> str:
    one = lead + flat(value)
    if fits(one + ",", indent) or not _wrappable(value):
        return one
    return lead + wrapped(value, indent)


def _wrappable(value) -> bool:
    if isinstance(value, Call):
        return bool(value.positional or value.keywords)
    return isinstance(value, (list, tuple, dict)) and bool(value)


def _rows(items, indent: int) -> str:
    """The items of a list or a tuple, one or more on each line. Numbers,
    and rows of numbers, share lines; anything else has a line of its
    own."""
    pad = " " * indent
    written = [flat(item) for item in items]
    if all(_numeric(item) for item in items) and all(
        fits(text + ",", indent) for text in written
    ):
        lines, line = [], ""
        for text in written:
            candidate = f"{line} {text}," if line else f"{text},"
            if line and not fits(candidate, indent):
                lines.append(line)
                candidate = f"{text},"
            line = candidate
        lines.append(line)
        return "".join(f"{pad}{line}\n" for line in lines)
    return "".join(f"{pad}{_item(item, indent)},\n" for item in items)


def _numeric(value) -> bool:
    if isinstance(value, bool):
        return False
    if isinstance(value, (int, float)):
        return True
    return isinstance(value, (list, tuple)) and all(
        isinstance(v, (int, float)) and not isinstance(v, bool) for v in value
    )


# ---- statements ----


def statement(value, target: Optional[str] = None, indent: int = 0) -> str:
    """``target = value``, or ``value`` alone, at ``indent``."""
    lead = f"{target} = " if target else ""
    one = lead + flat(value)
    if fits(one, indent) or not _wrappable(value):
        return " " * indent + one
    return " " * indent + lead + wrapped(value, indent)


def function(name: str, arguments: list[str], expression: str) -> str:
    """``def name(arguments): return expression``, the expression wrapped
    in brackets at its spaces when it does not fit on one line."""
    head = f"def {name}({', '.join(arguments)}):"
    body = f"return {expression}"
    if fits(body, INDENT):
        return f"{head}\n{' ' * INDENT}{body}"
    lines, line = [], ""
    for word in _words(expression):
        candidate = f"{line} {word}" if line else word
        if line and not fits(candidate, 2 * INDENT):
            lines.append(line)
            candidate = word
        line = candidate
    lines.append(line)
    inside = "".join(f"{' ' * 2 * INDENT}{line}\n" for line in lines)
    return f"{head}\n{' ' * INDENT}return (\n{inside}{' ' * INDENT})"


# The operators a line of an expression is broken before, as Black breaks
# it.
_OPERATORS = {
    "+",
    "-",
    "*",
    "/",
    "//",
    "%",
    "**",
    "<",
    "<=",
    ">",
    ">=",
    "==",
    "!=",
    "and",
    "or",
    "not",
    "if",
    "else",
}


def _words(expression: str) -> list[str]:
    """``expression``, as ``ast.unparse`` writes it, cut where a line may
    be broken: before an operator, outside brackets where the pieces fit
    on a line. A space of ``ast.unparse`` is always between two tokens,
    so inside the brackets of a ``return (...)`` the expression can be
    broken at any of them."""
    chunks: list[str] = []
    depth = 0
    for word in _tokens(expression):
        if chunks and depth > 0:
            chunks[-1] = f"{chunks[-1]} {word}"
        else:
            chunks.append(word)
        depth += sum(word.count(c) for c in "([{")
        depth -= sum(word.count(c) for c in ")]}")
    words: list[str] = []
    for chunk in chunks:
        if fits(chunk, 2 * INDENT):
            words.append(chunk)
        else:
            words.extend(_tokens(chunk))
    return words


def _tokens(expression: str) -> list[str]:
    """``expression`` cut at its spaces, each operator kept with what
    follows it."""
    words: list[str] = []
    for word in expression.split(" "):
        if words and words[-1].rsplit(" ", 1)[-1] in _OPERATORS:
            words[-1] = f"{words[-1]} {word}"
        else:
            words.append(word)
    return words


def comment(text: str, indent: int = 0) -> str:
    """``text`` as comment lines at most 79 columns wide."""
    pad = " " * indent + "# "
    lines, line = [], ""
    for word in text.split():
        candidate = f"{line} {word}" if line else word
        if line and not fits(pad + candidate, 0):
            lines.append(line)
            candidate = word
        line = candidate
    lines.append(line)
    return "\n".join(pad + line for line in lines)


# ---- arguments ----


_MISSING = object()


def given(model, *always: str, **renamed: str) -> tuple[str, ...]:
    """The arguments ``model``'s fields given explicitly (and not null)
    become, each by its own name or by the one ``renamed`` gives it, and
    ``always``: what is written whatever its value."""
    names = set(always)
    for name in model.model_fields_set:
        if getattr(model, name) is not None:
            names.add(renamed.get(name, name))
    return tuple(sorted(names))


def keywords(
    target, values: dict, keep: tuple[str, ...] = ()
) -> list[tuple[str, Any]]:
    """``values`` as the keyword arguments of ``target``, a RocketPy class
    or method, in the order of its signature: those equal to its own
    default are left out (they are what it takes anyway), unless named in
    ``keep`` (given explicitly). One the engine turns into None from a
    value given empty (no outputs, no memory, no events) is left out when
    None is the default."""
    parameters = inspect.signature(target).parameters
    order = {name: k for k, name in enumerate(parameters)}
    kept = []
    for name, value in values.items():
        parameter = parameters.get(name)
        default = (
            _MISSING
            if parameter is None or parameter.default is parameter.empty
            else parameter.default
        )
        if _same(value, default) and (name not in keep or value is None):
            continue
        kept.append((name, value))
    kept.sort(key=lambda pair: order.get(pair[0], len(order)))
    return kept


def _same(value, default) -> bool:
    if default is _MISSING or isinstance(value, (Raw, Call)):
        return False
    if isinstance(value, bool) or isinstance(default, bool):
        return type(value) is type(default) and value == default
    if isinstance(value, (int, float)) and isinstance(default, (int, float)):
        return value == default
    if type(value) is not type(default):
        return False
    try:
        return bool(value == default)
    except Exception:  # noqa: BLE001 - not comparable: not the same
        return False


# ---- names and cells ----


class Names:
    """The names the notebook's variables are given: each new one free of
    every name already taken (Python's own, what the notebook imports, and
    what the user's code defines), by a number after it when it is not."""

    def __init__(self, taken):
        self.taken = set(taken)

    def fresh(self, base: str) -> str:
        if not base.isidentifier() or keyword.iskeyword(base):
            base = f"{base}_"
        name, k = base, 2
        while name in self.taken:
            name, k = f"{base}_{k}", k + 1
        self.taken.add(name)
        return name


class Cell:
    """The source of one cell, block by block. Blocks are kept apart by a
    blank line, and a block that defines a function by two, as Black keeps
    them."""

    def __init__(self, names: Names):
        self.names = names
        self.imports = Imports()
        self._blocks: list[tuple[str, bool]] = []

    def add(self, *statements: str) -> None:
        """A block of statements, one after the other."""
        self._blocks.append(("\n".join(statements), False))

    def define(self, source: str) -> None:
        """A block that defines a function, or holds the user's code."""
        self._blocks.append((source, True))

    def source(self) -> str:
        written = ""
        for k, (block, defines) in enumerate(self._blocks):
            if k:
                apart = defines or self._blocks[k - 1][1]
                written += "\n\n\n" if apart else "\n\n"
            written += block
        return written
