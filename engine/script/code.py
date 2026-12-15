"""The Python a case carries (controllers, triggers, effectors, flight
events), as it goes into the notebook: each piece pasted as it was written,
at the top level of its cell.

In the engine each piece runs in a namespace of its own; in a notebook they
all share one. So the pieces are read here, without running them: what each
defines at its top level, and which names it reads. A piece that does not
define the function it must, or that defines a name another piece reads or
one the notebook's own code uses, cannot be pasted as it is and is a
problem.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass, field
from typing import Optional

from engine.specs.common import Problem, Stage, problem


@dataclass
class Piece:
    """One piece of the user's code: where it belongs, how messages name
    it, and the functions it may define (each to whether it must)."""

    stage: Stage
    part: Optional[str]
    field: str
    label: str
    code: str
    wanted: dict[str, bool]
    defined: set[str] = field(default_factory=set)
    # Names bound by an import alone, which give the same object wherever
    # they are imported again.
    imported: set[str] = field(default_factory=set)
    read: set[str] = field(default_factory=set)
    error: Optional[str] = None

    def __post_init__(self):
        try:
            tree = ast.parse(self.code, filename=f"<{self.label}>")
        except SyntaxError as error:
            self.error = f"{self.label}, line {error.lineno}: {error.msg}."
            return
        assigned, imported = _top_level_names(tree)
        self.defined = assigned | imported
        self.imported = imported - assigned
        self.read = {
            node.id
            for node in ast.walk(tree)
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load)
        }

    def has(self, name: str) -> bool:
        return name in self.defined

    def problem(self, message: str) -> Problem:
        return problem(self.stage, message, part=self.part, field=self.field)


# What binds names in a scope of its own, not at the top level.
_OWN_SCOPES = (
    ast.Lambda,
    ast.ListComp,
    ast.SetComp,
    ast.DictComp,
    ast.GeneratorExp,
)


def _top_level_names(tree: ast.Module) -> tuple[set[str], set[str]]:
    """The names bound at the top level of ``tree``: by an assignment, a
    definition or a loop, and by an import."""
    assigned: set[str] = set()
    imported: set[str] = set()
    stack = list(tree.body)
    while stack:
        node = stack.pop()
        if isinstance(
            node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
        ):
            assigned.add(node.name)
            continue
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                if alias.name != "*":
                    imported.add(alias.asname or alias.name.split(".")[0])
            continue
        if isinstance(node, _OWN_SCOPES):
            continue
        if isinstance(node, ast.Name) and isinstance(
            node.ctx, (ast.Store, ast.Del)
        ):
            assigned.add(node.id)
        if isinstance(node, ast.Global):
            assigned.update(node.names)
        stack.extend(ast.iter_child_nodes(node))
    return assigned, imported


def piece_problems(
    pieces: list[Piece], fixed: set[str], library: set[str]
) -> list[Problem]:
    """Why ``pieces``, in the order they are pasted, cannot share one
    namespace: one that does not compile, one that lacks a function it
    must define, one that binds a name of ``fixed`` (the notebook's own
    variables), or of ``library`` (what the notebook imports) other than
    by importing it, and one that defines a name an earlier piece defines
    and reads, which would then read the later one's."""
    found: list[Problem] = []
    for piece in pieces:
        if piece.error is not None:
            found.append(piece.problem(piece.error))
            continue
        for name, needed in piece.wanted.items():
            if needed and not piece.has(name):
                found.append(
                    piece.problem(
                        f"{piece.label} must define a function named "
                        f"`{name}`."
                    )
                )
        taken = sorted(
            (piece.defined & fixed)
            | ((piece.defined - piece.imported) & library)
        )
        if taken:
            found.append(
                piece.problem(
                    f"{piece.label} defines `{taken[0]}`, which the "
                    "notebook uses for its own: rename it, so the code "
                    "can be written as a notebook."
                )
            )
    for k, later in enumerate(pieces):
        for earlier in pieces[:k]:
            shared = sorted(
                (later.defined & earlier.defined & earlier.read)
                - (later.imported & earlier.imported)
            )
            if shared:
                found.append(
                    later.problem(
                        f"{later.label} defines `{shared[0]}`, as "
                        f"{earlier.label} does, which uses it. In a "
                        "notebook the two share their names, so "
                        f"{earlier.label} would use this one's: rename "
                        "one of them."
                    )
                )
                break
    return found


def pasted(piece: Piece) -> str:
    """The piece as it goes into a cell: as written, without the blank
    lines around it."""
    return piece.code.strip("\n").rstrip()
