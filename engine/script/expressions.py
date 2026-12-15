"""An expression the engine reads (``engine.builders.expressions``) written
as Python: the functions it calls taken from ``math``, its constants
``math.pi`` and ``math.e``. The engine computes the same functions of
``math``, so the written function gives the same numbers wherever the
expression has a value.
"""

from __future__ import annotations

import ast
import re

from engine.builders.expressions import CONSTANTS, FUNCTIONS
from engine.script.writer import function

# The functions an expression calls that are Python's own.
_BUILT_IN = {"abs", "min", "max"}

# A power of simple operands (names, numbers, attributes), which Black
# writes without spaces: ``M**2``.
_SIMPLE_POWER = re.compile(r"(?<=[\w.]) \*\* (?=-?[\w.]+(?![\w.(\[]))")


class _ToPython(ast.NodeTransformer):
    def __init__(self, variables: set[str]):
        self.variables = variables
        self.uses_math = False

    def visit_Call(self, node: ast.Call):
        self.generic_visit(node)
        name = node.func.id
        if name in FUNCTIONS and name not in _BUILT_IN:
            node.func = self._math(name)
        return node

    def visit_Name(self, node: ast.Name):
        if node.id in CONSTANTS and node.id not in self.variables:
            return self._math(node.id)
        return node

    def _math(self, name: str) -> ast.Attribute:
        self.uses_math = True
        return ast.Attribute(
            value=ast.Name(id="math", ctx=ast.Load()),
            attr=name,
            ctx=ast.Load(),
        )


def python_expression(text: str, variables) -> tuple[str, bool]:
    """``text``, an expression the engine reads with ``variables``, as
    Python, and whether it uses ``math``."""
    tree = ast.parse(text.strip(), mode="eval")
    visitor = _ToPython(set(variables))
    tree = visitor.visit(tree)
    ast.fix_missing_locations(tree)
    return _SIMPLE_POWER.sub("**", ast.unparse(tree)), visitor.uses_math


def expression_function(name: str, text: str, variables) -> tuple[str, bool]:
    """``def name(variables): return <text as Python>``, and whether it
    uses ``math``."""
    variables = list(variables)
    source, uses_math = python_expression(text, variables)
    return function(name, variables, source), uses_math
