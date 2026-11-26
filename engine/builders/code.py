"""Python written by the user: compiling it, and the names it can use.

Controllers, parachute triggers, effectors and flight events carry Python as
text (``code`` fields of the specs). One :class:`CodeScope` is made for a case
being built. Every piece of code is compiled into its own namespace, so pieces
do not see each other's helpers, but all of them share:

- ``parts``: the RocketPy object built for each part of the rocket, by its
  code name (``parts.air_brakes``);
- ``events``: each flight event, by its code name (``events.coast_phase``);
- ``np`` and ``math``;
- RocketPy's names for the dynamics of a flight phase (``PARACHUTE_DYNAMICS``,
  ``SIX_DOF_DYNAMICS`` and the others).

``parts`` and ``events`` are filled as the case is built and are read when the
code *runs*, during the flight, so code can name a part or an event that is
built after it.

Code runs only in the desktop sidecar, which is the user's own machine. The
hosted API never runs code it is sent (see :func:`code_allowed`).
"""

from __future__ import annotations

import functools
import math
import os
import traceback
from typing import Callable, Optional

from engine.specs.common import BuildError, Stage, problem


def code_allowed() -> bool:
    """Whether this process may run code written by the user: only the desktop
    sidecar, as for the console route."""
    return os.getenv("SIDECAR_MODE") == "1"


class Names:
    """Objects reached by name as attributes: ``parts.air_brakes``.

    Asking for a name that is not there says which names are, since that is
    the mistake a person makes."""

    def __init__(self, what: str):
        object.__setattr__(self, "_what", what)
        object.__setattr__(self, "_items", {})

    def _add(self, name: str, obj) -> None:
        self._items[name] = obj

    def __getattr__(self, name: str):
        items = object.__getattribute__(self, "_items")
        if name in items:
            return items[name]
        what = object.__getattribute__(self, "_what")
        known = ", ".join(sorted(items)) or "none"
        raise AttributeError(
            f"There is no {what} named '{name}'. The names are: {known}."
        )

    def __setattr__(self, name, value):
        raise AttributeError(
            f"'{name}' cannot be assigned: these names are set by the model."
        )

    def __dir__(self):
        return sorted(self._items)

    def __contains__(self, name: str) -> bool:
        return name in self._items

    def __iter__(self):
        return iter(self._items)


class UserCodeError(Exception):
    """An error raised by the user's code while the flight ran. Carries where
    the code belongs, so the run can fail with a problem on that part."""

    def __init__(
        self,
        stage: Stage,
        part: Optional[str],
        label: str,
        line: Optional[int],
        original: BaseException,
        field: str = "code",
    ):
        self.field = field
        self.stage = stage
        self.part = part
        self.label = label
        self.line = line
        self.original = original
        where = f"{label}, line {line}" if line else label
        super().__init__(f"{where}: {type(original).__name__}: {original}")

    def to_problem(self):
        return problem(self.stage, str(self), part=self.part, field=self.field)


def _line_in(filename: str, error: BaseException) -> Optional[int]:
    """The last line of ``filename`` in the traceback of ``error``."""
    line = None
    for frame in traceback.extract_tb(error.__traceback__):
        if frame.filename == filename:
            line = frame.lineno
    return line


class CodeScope:
    """What the user's code of one case shares. See the module docstring."""

    def __init__(self):
        import numpy as np
        from rocketpy.simulation.helpers import dynamics

        self.parts = Names("part")
        self.events = Names("flight event")
        self._base = {
            "__builtins__": __builtins__,
            "np": np,
            "math": math,
            "parts": self.parts,
            "events": self.events,
        }
        for name in dir(dynamics):
            if name.endswith("_DYNAMICS") and name.isupper():
                self._base[name] = getattr(dynamics, name)

    def functions(
        self,
        code: str,
        wanted: dict[str, bool],
        *,
        stage: Stage,
        part: Optional[str],
        label: str,
        field: str = "code",
    ) -> dict[str, Optional[Callable]]:
        """Compile ``code`` and return the functions it defines.

        ``wanted`` maps the name of each function the code may define to
        whether it must. ``label`` names the code for people ("Apogee
        controller"). ``field`` is the field of the spec that holds the code:
        ``"code"`` for a part's own, ``"enable_on"`` for a condition. Every
        returned function is wrapped so that an error it raises during the
        flight becomes a :class:`UserCodeError` that knows its part and line.

        Raises :class:`engine.specs.common.BuildError` when code may not run
        here, does not compile, raises while being loaded, or lacks a function
        it must define.
        """

        def fail(message: str):
            raise BuildError([problem(stage, message, part=part, field=field)])

        if not code_allowed():
            fail(
                f"{label} is written in Python, which this engine does not "
                "run. Code runs only in the desktop application."
            )
        filename = f"<{label}>"
        try:
            compiled = compile(code, filename, "exec")
        except SyntaxError as error:
            fail(f"{label}, line {error.lineno}: {error.msg}.")
        namespace = dict(self._base)
        try:
            exec(compiled, namespace)  # pylint: disable=exec-used
        except Exception as error:  # noqa: BLE001 - any error is the user's
            line = _line_in(filename, error)
            where = f"{label}, line {line}" if line else label
            fail(f"{where}: {type(error).__name__}: {error}")

        found: dict[str, Optional[Callable]] = {}
        for name, needed in wanted.items():
            function = namespace.get(name)
            if function is None:
                if needed:
                    fail(f"{label} must define a function named `{name}`.")
                found[name] = None
            elif not callable(function):
                fail(f"In {label}, `{name}` must be a function.")
            else:
                found[name] = self._guarded(
                    function, filename, stage, part, label, field
                )
        return found

    @staticmethod
    def _guarded(function, filename, stage, part, label, field="code"):
        """``function``, raising :class:`UserCodeError` in place of whatever it
        raises. ``functools.wraps`` keeps its signature, which RocketPy checks.
        """

        @functools.wraps(function)
        def guarded(*args, **kwargs):
            try:
                return function(*args, **kwargs)
            except UserCodeError:
                raise
            except (
                Exception
            ) as error:  # noqa: BLE001 - any error is the user's
                raise UserCodeError(
                    stage,
                    part,
                    label,
                    _line_in(filename, error),
                    error,
                    field,
                ) from error

        return guarded


def when_argument(
    when,
    scope: CodeScope,
    *,
    stage: Stage,
    part: Optional[str],
    label: str,
    field: str = "code",
):
    """A ``When`` of a spec as RocketPy takes ``enable_on`` and
    ``disable_on``: ``None`` for never, ``"burnout"`` or ``"apogee"``, a time
    in s, or a function of the context. A ``When`` written in code defines
    ``condition(context)``."""
    if when.kind == "never":
        return None
    if when.kind == "time":
        return when.time
    if when.kind == "code":
        return scope.functions(
            when.code,
            {"condition": True},
            stage=stage,
            part=part,
            label=label,
            field=field,
        )["condition"]
    return when.kind  # "burnout" and "apogee" are RocketPy's own names
