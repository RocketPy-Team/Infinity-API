"""Python written by the user, checked as it is typed, without running it.

The code is parsed and walked with :mod:`ast`; it is never compiled into
anything that runs, imported or evaluated. What is checked:

- that it parses;
- that it defines the functions RocketPy asks of it, each taking as many
  arguments as RocketPy passes (:class:`Wanted`);
- that the names it reaches through ``parts``, ``context`` (a sampled
  controller, a parachute trigger, a controller's switch), ``controls``,
  ``conditions`` and ``states`` (a continuous law, an effector) are names the
  rocket has (:class:`World`): parts, controls, sensors and their channels,
  controllers' and flight events' outputs, memory keys, the rocket's
  states, and through ``events`` the flight's events;
- that a command is given what it takes: a generic surface to switch on or
  off, a flight event or a sampled controller to turn on or off, a
  parachute for a parachute descent.

A name is followed through a plain alias, ``c = context.controls`` then
``c.air_brakes``, when the alias is given its value once and never again.
What cannot be told for sure (a name built at run time, an alias given two
values, a dictionary passed to a function) is not reported. A name that is
certainly wrong is an error, since RocketPy raises when the line runs; one
that may be right is a warning.

Positions are those an editor uses: lines from 1, columns from 1 in
characters, the end column just after the name.
"""

from __future__ import annotations

import ast
import difflib
from dataclasses import dataclass, field
from typing import Iterable, Iterator, Literal, Optional

from rocketpy.simulation.events.commands import Commands
from rocketpy.simulation.events.event_context import EventContext
from rocketpy.simulation.helpers.conditions import FlightConditions
from rocketpy.simulation.helpers.state import _State, _StateDot

Severity = Literal["error", "warning"]

# The names a context answers, from the installed RocketPy: its properties,
# ``record``, and the methods of the dictionary it is.
_CONTEXT_PROPERTIES = tuple(
    name
    for name, member in vars(EventContext).items()
    if isinstance(member, property)
)
_CONTEXT_NAMES = frozenset(
    {*_CONTEXT_PROPERTIES, "record", "bind", *dir(dict)}
)
_CONDITIONS_NAMES = frozenset(
    {
        *(name for name in vars(FlightConditions) if not name.startswith("_")),
        # Set on each instance
        "time",
        "rocket",
        "environment",
    }
)
_COMMANDS = tuple(
    name
    for name, member in vars(Commands).items()
    if not name.startswith("_") and callable(member) and name != "reset"
)
_STATE = _State._standard_names  # pylint: disable=protected-access
_STATE_DOT = _StateDot._standard_names  # pylint: disable=protected-access
# Read on any state besides its values by name.
_STATE_EXTRA = ("values", "names")
# What a plain dictionary, such as ``context.memory``, answers.
_DICT_METHODS = frozenset(
    name for name in dir(dict) if not name.startswith("_")
)
# The methods of a dictionary that read it without changing its keys.
_MEMORY_READS = frozenset({"get", "keys", "items", "values", "copy"})

# The names the scope gives every piece of code (``engine.builders.code``).
_GLOBALS = ("parts", "events", "np", "math")


@dataclass
class Finding:
    """One thing wrong with the code. ``line`` is None for the whole text."""

    message: str
    severity: Severity = "error"
    line: Optional[int] = None
    column: Optional[int] = None
    end_line: Optional[int] = None
    end_column: Optional[int] = None


@dataclass
class Wanted:
    """A function RocketPy asks of a piece of code.

    ``arguments`` are the names RocketPy's documentation gives what it
    passes, in order, and ``roles`` what each is to the check: ``context``
    (an event's context), ``controls`` (the control inputs, as a law gets
    them), ``conditions`` (the flight at this moment), ``states`` (the
    controller's own states) or ``value`` (a number or a vector). ``rule`` is
    how RocketPy checks the arguments: ``bind`` (``inspect.signature(f).bind``
    with as many as it passes) or ``trigger`` (a parachute's: one positional
    argument, or the deprecated three or four). ``refused`` is the message
    for a function RocketPy refuses when it is there at all, and ``unused``
    the warning for one the settings leave out, which RocketPy never
    calls."""

    name: str
    arguments: tuple[str, ...]
    roles: tuple[str, ...]
    required: bool = True
    rule: Literal["bind", "trigger"] = "bind"
    refused: Optional[str] = None
    unused: Optional[str] = None

    @property
    def signature(self) -> str:
        return f"{self.name}({', '.join(self.arguments)})"


@dataclass
class World:
    """What the rocket gives the code, by code name.

    ``parts`` maps each code name used by one part only to that part's name
    as given; ``shared`` holds the code names two parts (or two events)
    give, which are not checked. ``loaded`` are the code names ``parts`` already holds when this
    code is loaded (the parts built before it). ``controls`` maps the key of
    each part with controls to its controls (None when they are not known
    yet), ``control_names`` the name as given of each to its key, and
    ``turned`` a fin set's code name to the key of the control fins that turn
    it. ``sensors`` maps each sensor's key to its channels (None when not
    known) and ``sensor_names`` the name as given to the key. ``outputs`` maps
    each controller with outputs to them; ``own`` is the key whose outputs
    this code writes. ``memory`` is the memory the code starts with (its
    keys), or None when the code shares it with other code it cannot see.
    ``states`` are this controller's own states, ``phase_states`` the names
    the continuous controllers' states go by in the rocket's state.

    ``outputs`` holds the flight events' outputs too, by their code names.
    ``events`` maps each flight event's code name to its name as given, or
    is None when the flight's events are not known. ``kinds`` maps a part's
    code name to its kind (``continuous_controller`` for a continuous one),
    for what a command takes. ``own_what`` says what ``own`` is: a
    controller or an event."""

    parts: dict[str, str] = field(default_factory=dict)
    shared: set[str] = field(default_factory=set)
    loaded: set[str] = field(default_factory=set)
    controls: dict[str, Optional[tuple[str, ...]]] = field(
        default_factory=dict
    )
    control_names: dict[str, str] = field(default_factory=dict)
    turned: dict[str, str] = field(default_factory=dict)
    sensors: dict[str, Optional[tuple[str, ...]]] = field(default_factory=dict)
    sensor_names: dict[str, str] = field(default_factory=dict)
    outputs: dict[str, tuple[str, ...]] = field(default_factory=dict)
    own: Optional[str] = None
    memory: Optional[set[str]] = field(default_factory=set)
    states: tuple[str, ...] = ()
    phase_states: tuple[str, ...] = ()
    events: Optional[dict[str, str]] = None
    kinds: dict[str, str] = field(default_factory=dict)
    own_what: Literal["controller", "event"] = "controller"


def check_code(
    code: str, wanted: list[Wanted], world: World, *, what: str
) -> list[Finding]:
    """What is wrong with ``code``, which must or may define ``wanted``, for
    a rocket that gives ``world``. ``what`` names the code for people ("the
    controller", "the trigger")."""
    if not code.strip():
        needed = [w for w in wanted if w.required] or wanted[:1]
        functions = " and ".join(f"`def {w.signature}:`" for w in needed)
        return [
            Finding(
                f"Nothing is written yet: {what} must define {functions}. "
                "Start from the template."
            )
        ]
    try:
        tree = ast.parse(code)
    except SyntaxError as error:
        return [_unreadable(error)]
    return _Check(code, tree, wanted, world).findings()


# Python's reasons, in plain words where Python's own are terse.
_REASONS = {
    "invalid syntax": "Python cannot read this line",
    "unexpected indent": "this line is indented more than the lines above",
    "unindent does not match any outer indentation level": (
        "this line's indentation does not match any line above it"
    ),
    "unexpected EOF while parsing": "the text ends in the middle of a line",
    "expected ':'": "a ':' is missing at the end of this line",
}


def _unreadable(error: SyntaxError) -> Finding:
    reason = str(error.msg)
    for start, plain in _REASONS.items():
        if reason.startswith(start):
            reason = plain + reason[len(start) :]
            break
    reason = reason[:1].upper() + reason[1:]
    line = error.lineno
    return Finding(
        f"Line {line}: {reason.rstrip('.')}." if line else f"{reason}.",
        line=line,
        column=error.offset if line else None,
    )


# ---- the check ----


def _bound_names(nodes: Iterable[ast.AST], skip: tuple = ()) -> dict[str, int]:
    """How many times each name is given a value among ``nodes``: assigned,
    deleted, a loop's or a ``with``'s target, an argument of a function,
    imported, declared global, the name of a function or a class. ``skip``
    are nodes not to count: a function's own arguments, the function
    itself."""
    counts: dict[str, int] = {}

    def add(name: str) -> None:
        counts[name] = counts.get(name, 0) + 1

    for child in nodes:
        if child in skip:
            continue
        if isinstance(child, ast.Name) and not isinstance(child.ctx, ast.Load):
            add(child.id)
        elif isinstance(child, ast.arg):
            add(child.arg)
        elif isinstance(child, ast.alias):
            add((child.asname or child.name).split(".")[0])
        elif isinstance(child, (ast.Global, ast.Nonlocal)):
            for name in child.names:
                add(name)
        elif isinstance(child, ast.ExceptHandler) and child.name:
            add(child.name)
        elif isinstance(
            child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
        ):
            add(child.name)
        elif isinstance(child, (ast.MatchAs, ast.MatchStar)) and child.name:
            add(child.name)
    return counts


def _arguments(function) -> list[ast.arg]:
    args = function.args
    return [*args.posonlyargs, *args.args]


def _plain_aliases(
    nodes: Iterable[ast.AST], bound: dict[str, int]
) -> dict[str, ast.AST]:
    """The names among ``nodes`` given a value once, by ``name = value``,
    and nowhere else (``bound`` counts where each name is given one)."""
    aliases = {}
    for child in nodes:
        if isinstance(child, ast.Assign) and len(child.targets) == 1:
            target, value = child.targets[0], child.value
        elif isinstance(child, ast.AnnAssign) and child.value is not None:
            target, value = child.target, child.value
        else:
            continue
        if isinstance(target, ast.Name) and bound.get(target.id) == 1:
            aliases[target.id] = value
    return aliases


Segment = tuple  # ("root", role), ("attr", name), ("key", text),
# ("index", number), ("part", code name), ("any",)


class _Scope:
    """How names are read inside one function, or in the module: the roles
    of its arguments and of the globals, its plain aliases, and the scope
    around it, whose aliases it sees unless it gives their names values."""

    def __init__(self, roles: dict, aliases: dict, outer=None, own=()):
        self.roles = roles
        self.aliases = aliases
        self.outer = outer
        self.own = set(own)
        self._resolving: set[str] = set()

    def path(self, node: ast.AST) -> Optional[tuple]:
        """The path ``node`` reads, from a root (``context``, ``parts``,
        ...), or None when it does not start from one or cannot be told."""
        if isinstance(node, ast.Name):
            return self.name(node.id)
        if isinstance(node, ast.Attribute):
            base = self.path(node.value)
            return None if base is None else (*base, ("attr", node.attr))
        if isinstance(node, ast.Subscript):
            base = self.path(node.value)
            if base is None:
                return None
            return (*base, self._key(node.slice))
        return None

    def name(self, name: str) -> Optional[tuple]:
        if name in self.roles:
            return (("root", self.roles[name]),)
        if name in self.aliases:
            if name in self._resolving:
                return None
            self._resolving.add(name)
            try:
                return self.path(self.aliases[name])
            finally:
                self._resolving.discard(name)
        if self.outer is not None and name not in self.own:
            return self.outer.name(name)
        return None

    def _key(self, node: ast.AST) -> Segment:
        if isinstance(node, ast.Constant):
            if isinstance(node.value, str):
                return ("key", node.value)
            if type(node.value) is int:
                return ("index", node.value)
        if (
            isinstance(node, ast.UnaryOp)
            and isinstance(node.op, ast.USub)
            and isinstance(node.operand, ast.Constant)
            and type(node.operand.value) is int
        ):
            return ("index", -node.operand.value)
        inner = self.path(node)
        if (
            inner is not None
            and len(inner) == 2
            and inner[0] == ("root", "parts")
            and inner[1][0] == "attr"
        ):
            return ("part", inner[1][1])
        return ("any",)


def _listed(names: Iterable[str]) -> str:
    names = list(names)
    return ", ".join(names) if names else "none"


def _close(name: str, names: Iterable[str]) -> str:
    """ " Did you mean 'x'?" when a name is close to ``name``."""
    found = difflib.get_close_matches(name, list(names), n=1, cutoff=0.6)
    return f" Did you mean '{found[0]}'?" if found else ""


_FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)


class _Check:  # pylint: disable=too-many-instance-attributes
    def __init__(self, code, tree, wanted, world):
        self.lines = code.splitlines()
        self.tree = tree
        self.wanted = {w.name: w for w in wanted}
        self.world = world
        self.found: list[Finding] = []
        self.seen: set[tuple] = set()
        loaded = list(_module_level(tree))
        # The names the text gives values to outside its functions, and
        # those its functions declare global
        self.module_bound = _bound_names(loaded)
        for node in ast.walk(tree):
            if isinstance(node, ast.Global):
                for name in node.names:
                    self.module_bound[name] = 2
        roles = {
            name: name for name in _GLOBALS if name not in self.module_bound
        }
        self.module = _Scope(roles, _plain_aliases(loaded, self.module_bound))
        self.loaded = loaded

    # ---- the whole text ----

    def findings(self) -> list[Finding]:
        units, others = self._units()
        # The memory each function reads and writes: the functions of one
        # piece of code share it, so a key one writes another may read.
        uses = []
        for name, wanted in self.wanted.items():
            function = units.get(name)
            if function is None:
                if wanted.required and name not in self.module_bound:
                    self._missing(wanted)
                continue
            if wanted.refused:
                self._at(function, wanted.refused)
            elif wanted.unused:
                self._at(function, wanted.unused, "warning")
            if isinstance(function, ast.AsyncFunctionDef):
                self._at(
                    function,
                    f"`{wanted.name}` must be a plain `def`: RocketPy calls "
                    "it and does not wait for an `async def`.",
                )
            self._arguments(wanted, function)
            use = self._walk_function(function, wanted)
            if use is not None:
                uses.append(use)
        for function in others:
            self._walk_function(function, None)
        for node in self.loaded:
            self._node(node, self.module, load_time=True)
        if self.world.memory is not None and all(u[0] for u in uses):
            for index, (_, reads, writes, tested) in enumerate(uses):
                elsewhere = {
                    key
                    for other, use in enumerate(uses)
                    if other != index
                    for key, _ in use[2]
                }
                self._memory_report(reads, writes, tested, elsewhere)
        return sorted(self.found, key=lambda f: (f.line or 0, f.column or 0))

    def _units(self):
        """The wanted functions defined at the top of the text (``def`` or
        ``name = lambda``), by name, and every other function not inside
        one. A wanted name given a constant is said to be no function."""
        units = {}
        for statement in self.tree.body:
            if (
                isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef))
                and statement.name in self.wanted
            ):
                units[statement.name] = statement
            elif (
                isinstance(statement, ast.Assign)
                and len(statement.targets) == 1
                and isinstance(statement.targets[0], ast.Name)
                and statement.targets[0].id in self.wanted
            ):
                name = statement.targets[0].id
                if isinstance(statement.value, ast.Lambda):
                    units[name] = statement.value
                elif isinstance(statement.value, ast.Constant):
                    self._add(
                        Finding(
                            f"`{name}` must be a function: "
                            f"`def {self.wanted[name].signature}:`."
                        ),
                        statement.targets[0],
                    )
        chosen = set(map(id, units.values()))
        others = [
            node
            for node in self.loaded
            if isinstance(node, _FUNCTIONS) and id(node) not in chosen
        ]
        return units, others

    def _missing(self, wanted: Wanted) -> None:
        defined = {
            statement.name: statement
            for statement in self.tree.body
            if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef))
        }
        message = (
            f"Define the function `{wanted.name}`: "
            f"`def {wanted.signature}:`."
        )
        close = difflib.get_close_matches(
            wanted.name, [n for n in defined if n not in self.wanted], n=1
        )
        if close:
            self._at(
                defined[close[0]],
                f"{message} Is `{close[0]}` meant to be `{wanted.name}`?",
            )
            return
        self._add(Finding(message))

    def _arguments(self, wanted: Wanted, function) -> None:
        """Whether ``function`` takes what RocketPy passes, as RocketPy
        checks it."""
        args = function.args
        positional = _arguments(function)
        required = len(positional) - len(args.defaults)
        keyword_only = any(d is None for d in args.kw_defaults)
        count = len(wanted.arguments)
        if wanted.rule == "trigger":
            if args.vararg is not None or len(positional) >= 3:
                self._at(
                    function,
                    f"`{wanted.name}` takes the old arguments (p, h, y) of "
                    "RocketPy's triggers, which still work but will be "
                    f"removed: write `def {wanted.signature}:` and read "
                    "context.pressure, context.height_agl and context.state.",
                    "warning",
                )
                return
            fits = len(positional) == 1 and not keyword_only
        else:
            fits = (
                not keyword_only
                and required <= count
                and (count <= len(positional) or args.vararg is not None)
            )
        if fits:
            return
        plural = "argument" if count == 1 else "arguments"
        given = len(positional)
        self._at(
            function,
            f"`{wanted.name}` must take {count} {plural}, "
            f"`def {wanted.signature}:`, and it takes {given}.",
        )

    def _at(self, function, message: str, severity: Severity = "error"):
        """A finding on the name of ``function``, or where a lambda
        starts."""
        line = function.lineno
        if isinstance(function, ast.Lambda):
            column = self._column(line, function.col_offset)
            self._add(Finding(message, severity, line, column + 1))
            return
        text = self.lines[line - 1] if line <= len(self.lines) else ""
        start = text.find(function.name)
        if start < 0:
            self._add(Finding(message, severity, line))
            return
        end = start + len(function.name)
        self._add(Finding(message, severity, line, start + 1, line, end + 1))

    # ---- one function ----

    def _walk_function(self, function, wanted: Optional[Wanted]):
        """Check the names ``function`` reads. For a wanted function, while
        the memory is checked, how it uses the memory (see
        :meth:`_memory_uses`)."""
        args = function.args
        own_arguments = (
            *_arguments(function),
            *args.kwonlyargs,
            *(a for a in (args.vararg, args.kwarg) if a is not None),
        )
        body = (
            function.body
            if isinstance(function.body, list)
            else [function.body]
        )
        nodes = [node for statement in body for node in ast.walk(statement)]
        # Its own arguments are not among the nodes: those of the functions
        # inside it are
        bound = _bound_names(nodes)
        roles = {}
        if wanted is not None:
            for argument, role in zip(_arguments(function), wanted.roles):
                if role != "value" and not bound.get(argument.arg):
                    roles[argument.arg] = role
        own = {*bound, *(a.arg for a in own_arguments)}
        aliases = {
            name: value
            for name, value in _plain_aliases(nodes, bound).items()
            if name not in roles
        }
        scope = _Scope(roles, aliases, self.module, own - set(aliases))
        for node in nodes:
            self._node(node, scope, load_time=False)
        if wanted is not None and self.world.memory is not None:
            return self._memory_uses(nodes, scope)
        return None

    # ---- one name ----

    def _node(self, node, scope: _Scope, load_time: bool) -> None:
        if isinstance(node, (ast.Attribute, ast.Subscript)):
            path = scope.path(node)
            if path is not None and len(path) > 1:
                context = getattr(node, "ctx", ast.Load())
                self._path(path, node, context, load_time)
        elif isinstance(node, ast.Call):
            self._call(node, scope)

    def _path(self, path, node, ctx, load_time: bool) -> None:
        root = path[0][1]
        rest = path[1:]
        store = isinstance(ctx, (ast.Store, ast.Del))
        match root:
            case "parts":
                self._part(rest, node, store, load_time)
            case "events":
                self._event(rest, node, store)
            case "context":
                self._context(rest, node, store)
            case "controls":
                self._controls(rest, node, store, "controls")
            case "conditions":
                self._conditions(rest, node, "conditions")
            case "states":
                self._states(rest, node)

    def _part(self, rest, node, store: bool, load_time: bool) -> None:
        if len(rest) != 1:
            return
        kind, name = rest[0][0], rest[0][-1]
        world = self.world
        if kind != "attr":
            self._add(
                Finding(
                    "Reach a part by its code name as parts.<code name>, "
                    "such as "
                    f"parts.{next(iter(world.parts), 'nose_cone')}.",
                ),
                node,
            )
            return
        if name in world.shared or name.startswith("_"):
            return
        if store:
            self._add(
                Finding(
                    f"parts.{name} cannot be given a value: the parts are "
                    "those of the rocket."
                ),
                node,
            )
            return
        if name not in world.parts:
            self._add(
                Finding(
                    f"The rocket has no part with the code name '{name}'."
                    f"{_close(name, world.parts)} The code names are: "
                    f"{_listed(world.parts)}."
                ),
                node,
            )
            return
        if load_time and name not in world.loaded:
            self._add(
                Finding(
                    f"parts.{name} is read when the rocket is being built, "
                    f"before '{world.parts[name]}' is: read it inside the "
                    "function, which runs during the flight."
                ),
                node,
            )

    def _event(self, rest, node, store: bool) -> None:
        """``events.<code name>``: a flight event, when the flight's events
        are known."""
        events = self.world.events
        if events is None or len(rest) != 1 or rest[0][0] != "attr":
            return
        name = rest[0][1]
        if name.startswith("_") or name in self.world.shared:
            return
        if store:
            self._add(
                Finding(
                    f"events.{name} cannot be given a value: the events are "
                    "those of the flight."
                ),
                node,
            )
            return
        if name not in events:
            known = (
                f"The code names are: {_listed(events)}."
                if events
                else "The flight has no events yet."
            )
            self._add(
                Finding(
                    f"The flight has no event with the code name '{name}'."
                    f"{_close(name, events)} {known}"
                ),
                node,
            )

    def _context(self, rest, node, store: bool) -> None:
        first = rest[0]
        if first[0] != "attr":
            return
        name = first[1]
        if name.startswith("_"):
            return
        if len(rest) == 1:
            if name not in _CONTEXT_NAMES:
                self._add(
                    Finding(
                        f"The context has no '{name}'."
                        f"{_close(name, _CONTEXT_PROPERTIES)}"
                        f"{_context_hint(name)} It has: "
                        f"{_listed(_CONTEXT_PROPERTIES)}, and record()."
                    ),
                    node,
                )
            elif store:
                self._add(
                    Finding(
                        f"context.{name} cannot be given a value. Keep values "
                        f'of your own in context.memory["{name}"].'
                    ),
                    node,
                )
            return
        more = rest[1:]
        match name:
            case "controls":
                self._controls(more, node, store, "context.controls")
            case "sensors":
                self._sensors(more, node, store)
            case "outputs":
                self._outputs(more, node, store)
            case "state" | "previous_state":
                self._state(more, node, f"context.{name}", _STATE)
            case "state_dot":
                self._state(more, node, "context.state_dot", _STATE_DOT)
            case "conditions":
                self._conditions(more, node, "context.conditions")
            case "commands":
                if len(more) == 1 and more[0][0] == "attr":
                    command = more[0][1]
                    if (
                        command not in _COMMANDS
                        and command
                        not in {
                            "reset",
                            "changes_trajectory",
                        }
                        and not command.startswith("_")
                    ):
                        self._add(
                            Finding(
                                f"context.commands has no '{command}'."
                                f"{_close(command, _COMMANDS)} It has: "
                                f"{_listed(_COMMANDS)}."
                            ),
                            node,
                        )

    def _controls(self, rest, node, store: bool, written: str) -> None:
        world = self.world
        key_segment = rest[0]
        key = self._control_key(
            key_segment, node, written, report=len(rest) == 1
        )
        if key is None:
            return
        if len(rest) == 1:
            if store:
                self._add(
                    Finding(
                        f"Set a control of the part, such as "
                        f"{written}.{key}.<control> = ..., not the part."
                    ),
                    node,
                )
            return
        if len(rest) != 2:
            return
        kind = rest[1][0]
        if kind not in ("attr", "key"):
            return
        control = rest[1][1]
        if kind == "attr" and (control == "update" or control.startswith("_")):
            return
        controls = world.controls[key]
        if controls is None or control in controls:
            return
        self._add(
            Finding(
                f"'{key}' has no control named '{control}'."
                f"{_close(control, controls)} Its controls are: "
                f"{_listed(controls)}."
            ),
            node,
        )

    def _control_key(
        self, segment, node, written: str, report: bool
    ) -> Optional[str]:
        """The key of the part with controls ``segment`` names, or None
        (after saying what is wrong, when sure and ``report``: the key is
        judged at the node that ends with it, not again at each name after
        it)."""
        world = self.world
        add = self._add if report else lambda *_: None
        kind = segment[0]
        if kind == "attr":
            key = segment[1]
            if key.startswith("_") or key in world.shared:
                return None
            if key in world.controls:
                return key
            add(Finding(self._no_controls(key, written)), node)
            return None
        if kind == "key":
            name = segment[1]
            if name in world.control_names:
                return world.control_names[name]
            known = _listed(f"'{n}'" for n in world.control_names)
            add(
                Finding(
                    f"No part with controls is named '{name}'."
                    f"{_close(name, world.control_names)} The parts with "
                    f"controls are: {known}."
                ),
                node,
            )
            return None
        if kind == "part":
            name = segment[1]
            if name in world.shared or name not in world.parts:
                return None
            key = world.turned.get(name, name)
            if key in world.controls:
                return key
            add(
                Finding(
                    f"'{world.parts[name]}' has no controls. The parts "
                    f"with controls are: {_listed(world.controls)}."
                ),
                node,
            )
        return None

    def _no_controls(self, key: str, written: str) -> str:
        world = self.world
        known = _listed(world.controls)
        if key in world.turned:
            turner = world.turned[key]
            return (
                f"The fin set '{world.parts[key]}' is turned by "
                f"'{world.parts.get(turner, turner)}': its controls are "
                f"{written}.{turner}.<control>."
            )
        if key in world.parts:
            return (
                f"'{world.parts[key]}' has no controls. The parts with "
                f"controls are: {known}."
            )
        if not world.controls:
            return (
                f"No part has controls named '{key}': this rocket has no "
                "part with controls yet."
            )
        return (
            f"No part has controls named '{key}'.{_close(key, world.controls)}"
            f" The parts with controls are: {known}."
        )

    def _sensors(self, rest, node, store: bool) -> None:
        world = self.world
        if store:
            self._add(Finding("Sensor readings cannot be written."), node)
            return
        kind = rest[0][0]
        add = self._add if len(rest) == 1 else lambda *_: None
        if kind == "attr":
            key = rest[0][1]
            if key.startswith("_") or key in world.shared:
                return
            if key not in world.sensors:
                if key in world.parts:
                    message = f"'{world.parts[key]}' is not a sensor."
                else:
                    message = (
                        f"The rocket has no sensor named '{key}'."
                        f"{_close(key, world.sensors)}"
                    )
                add(
                    Finding(
                        f"{message} Its sensors are: "
                        f"{_listed(world.sensors)}."
                    ),
                    node,
                )
                return
        elif kind == "key":
            name = rest[0][1]
            if name not in world.sensor_names:
                known = _listed(f"'{n}'" for n in world.sensor_names)
                add(
                    Finding(
                        f"The rocket has no sensor named '{name}'."
                        f"{_close(name, world.sensor_names)} Its sensors "
                        f"are: {known}."
                    ),
                    node,
                )
                return
            key = world.sensor_names[name]
        else:
            return
        if len(rest) != 2 or rest[1][0] not in ("attr", "key"):
            return
        channel = rest[1][1]
        channels = world.sensors[key]
        if channels is None or channel in channels or channel.startswith("_"):
            return
        self._add(
            Finding(
                f"The sensor '{key}' has no reading named '{channel}'."
                f"{_close(channel, channels)} Its readings are: "
                f"{_listed(channels)}."
            ),
            node,
        )

    def _outputs(self, rest, node, store: bool) -> None:
        world = self.world
        if rest[0][0] != "attr":
            return
        key = rest[0][1]
        if key.startswith("_") or key in world.shared:
            return
        writes = store and len(rest) == 2
        if key not in world.outputs:
            if key == world.own:
                if len(rest) == 1:
                    self._add(
                        Finding(
                            f"This {world.own_what} has no outputs: list "
                            f"context.outputs.{key}.<output> among its "
                            "outputs first."
                        ),
                        node,
                    )
            elif len(rest) != 2:
                pass  # judged with the output's name
            elif writes:
                own = (
                    f"context.outputs.{world.own}.<output>"
                    if world.own in world.outputs
                    else "none"
                )
                self._add(
                    Finding(
                        f"Only the controller or event '{key}' can write "
                        f"its outputs. The outputs this code writes: {own}."
                    ),
                    node,
                )
            elif world.events is None:
                self._add(
                    Finding(
                        f"No controller of this rocket shares outputs as "
                        f"'{key}': this works only if a flight event of that "
                        "name does. The controllers with outputs are: "
                        f"{_listed(world.outputs)}.",
                        "warning",
                    ),
                    node.value,
                )
            else:
                self._add(
                    Finding(
                        f"No controller or flight event shares outputs as "
                        f"'{key}'.{_close(key, world.outputs)} Those with "
                        f"outputs are: {_listed(world.outputs)}."
                    ),
                    node.value,
                )
            return
        if len(rest) == 1:
            if store:
                self._add(
                    Finding(
                        f"Write an output, such as "
                        f"context.outputs.{key}.<output> = ..., not the "
                        "controller."
                    ),
                    node,
                )
            return
        if len(rest) != 2 or rest[1][0] not in ("attr", "key"):
            return
        output = rest[1][1]
        outputs = world.outputs[key]
        if output.startswith("_"):
            return
        if output not in outputs:
            self._add(
                Finding(
                    f"'{key}' has no output named '{output}'."
                    f"{_close(output, outputs)} Its outputs are: "
                    f"{_listed(outputs)}."
                ),
                node,
            )
        elif writes and key != world.own:
            owner = world.parts.get(key) or (world.events or {}).get(key, key)
            self._add(
                Finding(
                    f"The output '{key}.{output}' is written only by "
                    f"'{owner}', which declared it: other code reads it."
                ),
                node,
            )

    def _state(self, rest, node, written: str, standard) -> None:
        if len(rest) != 1 or rest[0][0] != "attr":
            return
        name = rest[0][1]
        phase = self.world.phase_states
        if standard is _STATE_DOT:
            phase = tuple(f"{state}_dot" for state in phase)
        known = (*standard, *phase)
        if name in known or name in _STATE_EXTRA or name.startswith("_"):
            return
        self._add(
            Finding(
                f"{written} has no '{name}'.{_close(name, known)}"
                f"{_state_hint(name)} Its names are: {_listed(known)}."
            ),
            node,
        )

    def _conditions(self, rest, node, written: str) -> None:
        if rest[0][0] != "attr":
            return
        name = rest[0][1]
        if len(rest) == 1:
            if name not in _CONDITIONS_NAMES and not name.startswith("_"):
                known = sorted(_CONDITIONS_NAMES)
                self._add(
                    Finding(
                        f"{written} has no '{name}'.{_close(name, known)} "
                        f"It has: {_listed(known)}."
                    ),
                    node,
                )
            return
        if name == "state":
            self._state(rest[1:], node, f"{written}.state", _STATE)

    def _states(self, rest, node) -> None:
        states = self.world.states
        if len(rest) != 1:
            return
        kind, value = rest[0][0], rest[0][-1]
        if kind == "index":
            if -len(states) <= value < len(states):
                return
            if states:
                listed = ", ".join(
                    f"states[{i}] for '{s}'" for i, s in enumerate(states)
                )
                message = (
                    f"states[{value}] does not exist: this controller has "
                    f"{len(states)} state{'s' if len(states) > 1 else ''}, "
                    f"{listed}."
                )
            else:
                message = (
                    f"states[{value}] does not exist: this controller has no "
                    "states."
                )
            self._add(Finding(message), node)
        elif kind == "attr" and value in states:
            index = states.index(value)
            self._add(
                Finding(
                    f"states holds the values in the order of the states: "
                    f"write states[{index}] for '{value}'."
                ),
                node,
            )

    def _call(self, node: ast.Call, scope: _Scope) -> None:
        """``<controls of a part>.update({...})``: the keys of the
        dictionary are controls of that part. ``context.commands.<command>
        (...)``: see :meth:`_command`."""
        function = node.func
        if isinstance(function, ast.Attribute):
            path = scope.path(function.value)
            if path == (("root", "context"), ("attr", "commands")) or path == (
                ("root", "context"),
                ("attr", "event"),
                ("attr", "commands"),
            ):
                self._command(function.attr, node, scope)
                return
        if not (
            isinstance(function, ast.Attribute)
            and function.attr == "update"
            and len(node.args) == 1
            and isinstance(node.args[0], ast.Dict)
        ):
            return
        path = scope.path(function.value)
        if path is None:
            return
        root = path[0][1]
        if root == "context" and path[1:2] == (("attr", "controls"),):
            rest = path[2:]
        elif root == "controls":
            rest = path[1:]
        else:
            return
        if len(rest) != 1:
            return
        world = self.world
        segment = rest[0]
        if segment[0] == "attr":
            key = segment[1]
        elif segment[0] == "key":
            key = world.control_names.get(segment[1])
        elif segment[0] == "part":
            key = world.turned.get(segment[1], segment[1])
        else:
            return
        controls = world.controls.get(key)
        if controls is None or key in world.shared:
            return
        for item in node.args[0].keys:
            if (
                isinstance(item, ast.Constant)
                and isinstance(item.value, str)
                and item.value not in controls
            ):
                self._add(
                    Finding(
                        f"'{key}' has no control named '{item.value}'."
                        f"{_close(item.value, controls)} Its controls are: "
                        f"{_listed(controls)}."
                    ),
                    item,
                )

    def _command(self, command: str, node: ast.Call, scope: _Scope) -> None:
        """What a command is given: a generic surface to switch on or off,
        a flight event or a sampled controller to turn on or off, a
        parachute for a parachute descent. Only what is sure is said: a part
        or an event named in the code, or a name given as text."""
        if command in ("activate_surface", "deactivate_surface"):
            wanted, words = {"generic_surface"}, "a generic surface"
            hint = "parts.<code name> of a generic surface"
            argument = node.args[0] if node.args else _keyword(node, "surface")
        elif command in ("enable_event", "disable_event"):
            wanted = {"controller", "event"}
            words = "a flight event or a sampled controller"
            hint = (
                "events.<code name>, or parts.<code name> of a sampled "
                "controller"
            )
            argument = node.args[0] if node.args else _keyword(node, "event")
        elif command == "set_dynamics":
            wanted, words = {"parachute"}, "a parachute as parachute="
            hint = "parachute=parts.<code name> of a parachute"
            argument = _keyword(node, "parachute")
        else:
            return
        if argument is None:
            return
        if isinstance(argument, ast.Constant) and isinstance(
            argument.value, str
        ):
            self._add(
                Finding(
                    f"`{command}` takes the object itself, not its name as "
                    f"text: {hint}."
                ),
                argument,
            )
            return
        path = scope.path(argument)
        if path is None or len(path) != 2 or path[1][0] != "attr":
            return
        root, name = path[0][1], path[1][1]
        world = self.world
        if root == "events":
            if "event" in wanted or world.events is None:
                return
            what = "a flight event"
            given = world.events.get(name, name)
        elif root == "parts":
            if name in world.shared or name not in world.kinds:
                return
            kind = world.kinds[name]
            if kind in wanted:
                return
            what = _KIND_WORDS.get(kind, "not one")
            given = world.parts.get(name, name)
        else:
            return
        self._add(
            Finding(f"`{command}` takes {words}, and '{given}' is {what}."),
            argument,
        )

    # ---- memory ----

    def _memory_uses(self, nodes, scope: _Scope):
        """How one function uses ``context.memory``: (followed, reads,
        writes, tested), each read and write a (key, node). ``followed`` is
        False when the memory goes somewhere the check cannot follow, and
        then nothing is said of it."""
        parents = {}
        for node in nodes:
            for child in ast.iter_child_nodes(node):
                parents[child] = node
        memory_paths = {
            (("root", "context"), ("attr", "memory")),
            (("root", "context"), ("attr", "event"), ("attr", "memory")),
        }
        reads, writes, tested = [], [], set()
        for node in nodes:
            if not isinstance(node, (ast.Name, ast.Attribute)):
                continue
            if not isinstance(getattr(node, "ctx", None), ast.Load):
                continue
            if scope.path(node) not in memory_paths:
                continue
            use = self._memory_use(node, parents.get(node), parents, scope)
            if use is None:
                return (False, [], [], set())  # cannot be followed
            kind, key, where = use
            if kind == "read":
                reads.append((key, where))
            elif kind == "write":
                writes.append((key, where))
            elif kind == "test":
                tested.add(key)
            elif kind == "both":
                reads.append((key, where))
                writes.append((key, where))
        return (True, reads, writes, tested)

    def _memory_report(self, reads, writes, tested, elsewhere) -> None:
        """The keys one function reads from ``context.memory``: one the
        memory does not start with is an error unless the code writes it or
        tests for it, and a warning when the code writes it only after
        reading it. A key another function of the same code writes
        (``elsewhere``) is not said: which runs first is RocketPy's."""
        start = self.world.memory or set()
        for key, where in reads:
            if key in start or key in tested or key in elsewhere:
                continue
            place = (where.lineno, where.col_offset)
            if any(
                k == key and (w.lineno, w.col_offset) < place
                for k, w in writes
            ):
                continue
            later = any(k == key for k, _ in writes)
            known = _listed(f"'{k}'" for k in sorted(start))
            if later:
                self._add(
                    Finding(
                        f'context.memory["{key}"] is read before this code '
                        "writes it, and the memory does not start with it: "
                        "reading it fails if it runs before the write. The "
                        f"memory starts with: {known}.",
                        "warning",
                    ),
                    where,
                )
            else:
                self._add(
                    Finding(
                        f"The memory has no '{key}' and this code never "
                        f"writes it.{_close(key, start)} The memory starts "
                        f'with: {known}. Use context.memory.get("{key}", '
                        "<value>) for a value that may not be there yet."
                    ),
                    where,
                )

    def _memory_use(self, node, parent, parents, scope: _Scope):
        """How the memory at ``node`` is used: ("read" | "write" | "both" |
        "test" | "none", key, node of the key), or None when it cannot be
        followed."""
        if isinstance(parent, (ast.Assign, ast.AnnAssign)) and (
            parent.value is node
        ):
            targets = (
                parent.targets
                if isinstance(parent, ast.Assign)
                else [parent.target]
            )
            if all(
                isinstance(t, ast.Name) and t.id in scope.aliases
                for t in targets
            ):
                return ("none", None, node)  # an alias, followed by itself
            return None
        if isinstance(parent, ast.Subscript) and parent.value is node:
            key = parent.slice
            if not (
                isinstance(key, ast.Constant) and isinstance(key.value, str)
            ):
                return None
            above = parents.get(parent)
            if isinstance(above, ast.AugAssign) and above.target is parent:
                return ("both", key.value, key)
            if isinstance(parent.ctx, ast.Store):
                return ("write", key.value, key)
            if isinstance(parent.ctx, ast.Del):
                return ("none", None, key)
            return ("read", key.value, key)
        if isinstance(parent, ast.Attribute) and parent.value is node:
            method = parent.attr
            if method not in _DICT_METHODS:
                self._add(
                    Finding(
                        "context.memory is a dictionary: read and write its "
                        f'values as context.memory["{method}"].'
                    ),
                    parent,
                )
                return ("none", None, parent)
            call = parents.get(parent)
            if method in _MEMORY_READS:
                return ("none", None, parent)
            if (
                method == "setdefault"
                and isinstance(call, ast.Call)
                and call.args
                and isinstance(call.args[0], ast.Constant)
                and isinstance(call.args[0].value, str)
            ):
                return ("write", call.args[0].value, call.args[0])
            return None
        if (
            isinstance(parent, ast.Compare)
            and node in parent.comparators
            and isinstance(parent.left, ast.Constant)
            and isinstance(parent.left.value, str)
            and all(isinstance(op, (ast.In, ast.NotIn)) for op in parent.ops)
        ):
            return ("test", parent.left.value, parent)
        return None

    # ---- placing what is found ----

    def _add(self, finding: Finding, node: Optional[ast.AST] = None):
        if node is not None and finding.line is None:
            self._place(finding, node)
        place = (finding.line, finding.column, finding.message)
        if place in self.seen:
            return
        self.seen.add(place)
        self.found.append(finding)

    def _place(self, finding: Finding, node: ast.AST) -> None:
        """At the name ``node`` ends with: the attribute of an attribute, the
        key of a subscript, else the node itself."""
        if isinstance(node, ast.Attribute) and node.end_lineno is not None:
            line = node.end_lineno
            end = self._column(line, node.end_col_offset)
            start = end - len(node.attr)
        elif isinstance(node, ast.Subscript):
            self._place(finding, node.slice)
            return
        else:
            line = node.lineno
            start = self._column(line, node.col_offset)
            end_line = getattr(node, "end_lineno", None)
            if end_line == line:
                end = self._column(line, node.end_col_offset)
            else:
                end = None
        finding.line = line
        finding.column = start + 1
        finding.end_line = line if end is not None else None
        finding.end_column = end + 1 if end is not None else None

    def _column(self, line: int, offset: int) -> int:
        """``ast``'s offset, in bytes of UTF-8, as a count of characters."""
        if not 1 <= line <= len(self.lines):
            return offset
        text = self.lines[line - 1].encode("utf-8")
        return len(text[:offset].decode("utf-8", errors="ignore"))


def _module_level(tree: ast.Module) -> Iterator[ast.AST]:
    """The nodes of the text that run as it is loaded: outside every
    function and lambda (their default values included)."""
    stack = list(tree.body)
    while stack:
        node = stack.pop()
        yield node
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            stack.extend(node.decorator_list)
            stack.extend(node.args.defaults)
            stack.extend(d for d in node.args.kw_defaults if d is not None)
            continue
        if isinstance(node, ast.Lambda):
            stack.extend(node.args.defaults)
            continue
        stack.extend(ast.iter_child_nodes(node))


def _keyword(node: ast.Call, name: str) -> Optional[ast.AST]:
    """The value given to the argument ``name`` of a call by keyword."""
    for given in node.keywords:
        if given.arg == name:
            return given.value
    return None


# What a part is, by its kind, for a command given the wrong one.
_KIND_WORDS = {
    "nose": "a nose cone",
    "fins": "a fin set",
    "tail": "a tail",
    "rail_buttons": "rail buttons",
    "generic_surface": "a generic surface",
    "parachute": "a parachute",
    "air_brakes": "air brakes",
    "control_fins": "control fins",
    "thrust_effector": "a thrust effector",
    "force_effector": "a force effector",
    "sensor": "a sensor",
    "controller": "a sampled controller",
    "continuous_controller": (
        "a continuous controller, which acts at every instant and cannot be "
        "turned on or off"
    ),
}


def _context_hint(name: str) -> str:
    hints = {
        "altitude": " The altitude above sea level is context.state.z; the "
        "height above the ground, context.height_agl.",
        "height": " The height above the ground is context.height_agl.",
        "velocity": " The velocities are context.state.vx, vy and vz.",
        "acceleration": " The accelerations are context.state_dot.ax, ay "
        "and az.",
        "controllers": " Other controllers' values are in " "context.outputs.",
    }
    return hints.get(name, "")


def _state_hint(name: str) -> str:
    if name in ("altitude", "height", "h"):
        return (
            " The altitude above sea level is z; the height above the "
            "ground is context.height_agl."
        )
    if name in ("ax", "ay", "az"):
        return " The accelerations are in context.state_dot."
    return ""
