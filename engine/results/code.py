"""What the code editor asks of the engine while a person writes Python for
a rocket that may still be unfinished: each part's code name, what a piece of
code must define and can use, a template to start from, and what is wrong
with the text as it is.

Nothing here runs the code: it is read with :mod:`ast` only
(``engine.builders.code_check``), so this works in the hosted API too.

The pieces of code are those ``engine.builders.rocket`` compiles:

- ``controller``: a sampled controller's ``controller(context)``, or a
  continuous controller's ``law(states, controls, conditions)`` and
  ``state_derivative(states, controls, conditions)``;
- ``trigger``: a parachute's ``trigger(context)``;
- ``thrust_effector``: ``thrust_and_nozzle(thrust, nozzle, *controls,
  conditions)``;
- ``force_effector``: ``force_and_moment(*controls, conditions)``;
- ``enable_on`` and ``disable_on``: a sampled controller's switch written as
  code, ``condition(context)``;
- ``event``: a flight event's ``callback(context)``, and ``trigger(context)``,
  ``crossing(context)`` and ``crossing_rate(context)`` as its settings ask
  (``engine.builders.flight``); a flight event's ``enable_on`` and
  ``disable_on`` are written as a controller's are.

The flight's events come with the parts when they are known, so that code of
either kind lists the events' outputs and finds ``events.<code name>``.

What each can use is what the installed RocketPy gives it: the event context
(``rocketpy.EventContext``) for the functions of the context, the flight's
conditions (``rocketpy.control.FlightConditions``) and the control inputs
(``ControlsView``) for a law and an effector, and for all of them the names
of ``engine.builders.code.CodeScope``.
"""

from __future__ import annotations

import keyword
from collections import Counter
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator
from pydantic_core.core_schema import ValidationInfo

from engine.builders.code_check import Finding, Wanted, World, check_code
from engine.specs.common import Id, code_name
from engine.views.interface import ApiBaseView

CodeWhat = Literal[
    "controller",
    "trigger",
    "thrust_effector",
    "force_effector",
    "enable_on",
    "disable_on",
    "event",
]

# The piece of code a part holds when ``what`` is not given.
_DEFAULT_WHAT = {
    "controller": "controller",
    "parachute": "trigger",
    "thrust_effector": "thrust_effector",
    "force_effector": "force_effector",
}

# The pieces each kind of part holds, and the words for a person.
_PIECES = {
    "controller": ("controller", "enable_on", "disable_on"),
    "parachute": ("trigger",),
    "thrust_effector": ("thrust_effector",),
    "force_effector": ("force_effector",),
}

# The pieces a flight event holds: its own, and its switches.
_EVENT_PIECES = ("event", "enable_on", "disable_on")


# ---- the request ----


class CodePart(BaseModel):
    """A part of the rocket as far as it is known, with what matters to
    code. Everything but ``id`` may be missing or null; fields this does not
    know are ignored."""

    model_config = ConfigDict(extra="ignore")

    id: Id
    name: Optional[str] = None
    kind: Optional[str] = None
    # A sensor's: barometer, accelerometer, gyroscope, gnss.
    sensor_kind: Optional[str] = None
    # A fin set's.
    fins_kind: Optional[str] = None
    # How many fins a fin set has.
    n: Optional[int] = None
    # True for a fin set of 3 or more built as single fins.
    one_by_one: Optional[bool] = None
    # The id of the fin set control fins turn.
    fins: Optional[str] = None
    # The controls of a generic surface or an effector, and their
    # (low, high) limits.
    controls: Optional[list[str]] = None
    control_limits: Optional[dict[str, Optional[list[Optional[float]]]]] = None
    # A generic surface's: whether it is the linear model.
    linear: Optional[bool] = None
    # Control fins': (low, high) of each fin, rad.
    deflection_limits: Optional[list[Optional[float]]] = None
    # Air brakes': whether their deployment is kept within 0 and 1.
    clamp: Optional[bool] = None
    # A sampled controller's.
    outputs: Optional[list[str]] = None
    memory: Optional[dict[str, Any]] = None
    # A continuous controller's.
    states: Optional[list[str]] = None
    controller_kind: Optional[str] = None
    # Hz.
    sampling_rate: Optional[float] = None


class CodeTrigger(BaseModel):
    """When a flight event fires: ``every_check``, ``condition``,
    ``apogee``, ``burnout`` or ``time`` (from ``time``, in s)."""

    model_config = ConfigDict(extra="ignore")

    kind: Optional[str] = None
    time: Optional[float] = None


class CodeExactTime(BaseModel):
    """How a flight event's exact moment is searched for."""

    model_config = ConfigDict(extra="ignore")

    solver: Optional[str] = None
    target: Optional[float] = None


class CodeEvent(BaseModel):
    """A flight event as far as it is known, with what matters to code: a
    ``FlightEventSpec`` that may be unfinished. Everything but ``id`` may be
    missing or null; fields this does not know are ignored."""

    model_config = ConfigDict(extra="ignore")

    id: Id
    name: Optional[str] = None
    trigger: Optional[CodeTrigger] = None
    # Hz. None: checked at the end of every solver step.
    sampling_rate: Optional[float] = None
    exact_time: Optional[CodeExactTime] = None
    memory: Optional[dict[str, Any]] = None
    outputs: Optional[list[str]] = None


class CodeRequest(BaseModel):
    """The rocket's parts as far as they are known, the flight's events
    when they are (None: not told), and the code being written: ``code``,
    the piece ``what`` of the part whose id is ``part``, or of the event
    whose id is ``event``. With neither, only the code names come back.
    ``what`` may be left out for a part that holds one piece of code (a
    controller's own, a parachute's trigger, an effector's) and for an
    event's own code."""

    model_config = ConfigDict(extra="ignore")

    parts: list[CodePart] = Field(default_factory=list)
    events: Optional[list[CodeEvent]] = None
    part: Optional[Id] = None
    event: Optional[Id] = None
    what: Optional[CodeWhat] = None
    code: str = ""

    @field_validator("part")
    @classmethod
    def _part_is_given(cls, value, info: ValidationInfo):
        parts = info.data.get("parts")
        if value is None or parts is None:
            return value
        found = next((p for p in parts if p.id == value), None)
        if found is None:
            raise ValueError(
                f"There is no part with the id '{value}' among the parts."
            )
        if found.kind not in _PIECES:
            raise ValueError(
                f"'{found.name or value}' holds no code: code is written "
                "for controllers, parachutes and effectors."
            )
        return value

    @field_validator("event")
    @classmethod
    def _event_is_given(cls, value, info: ValidationInfo):
        if value is None:
            return value
        if info.data.get("part") is not None:
            raise ValueError(
                "Code is of a part or of an event: give 'part' or 'event', "
                "not both."
            )
        events = info.data.get("events") or []
        if not any(e.id == value for e in events):
            raise ValueError(
                f"There is no event with the id '{value}' among the events."
            )
        return value

    @field_validator("what")
    @classmethod
    def _what_fits_the_part(cls, value, info: ValidationInfo):
        if value is not None and info.data.get("event") is not None:
            if value not in _EVENT_PIECES:
                raise ValueError(
                    f"A flight event has no {value.replace('_', ' ')} code: "
                    f"its code is {_or(_EVENT_PIECES)}."
                )
            return value
        parts, part = info.data.get("parts"), info.data.get("part")
        if value is None or part is None or parts is None:
            return value
        found = next(p for p in parts if p.id == part)
        pieces = _PIECES[found.kind]
        if found.kind == "controller" and _continuous(found):
            pieces = ("controller",)
        if value not in pieces:
            raise ValueError(
                f"'{found.name or part}' has no {value.replace('_', ' ')} "
                f"code: its code is {_or(pieces)}."
            )
        return value


def _or(pieces) -> str:
    pieces = [f"'{p}'" for p in pieces]
    if len(pieces) == 1:
        return pieces[0]
    return f"{', '.join(pieces[:-1])} or {pieces[-1]}"


def _continuous(part: CodePart) -> bool:
    return part.controller_kind == "continuous"


# ---- the answer ----


class CodeClash(BaseModel):
    """A code name two or more parts give, which the rocket refuses; or
    two flight events, or an event and a controller, whose records and
    outputs would go by the same name. ``parts`` and ``events`` are their
    ids."""

    code_name: str
    parts: list[str]
    events: list[str] = Field(default_factory=list)


class CodeFunction(BaseModel):
    """A function the code defines: whether it must, its arguments as
    RocketPy passes them, and when RocketPy calls it."""

    name: str
    signature: str
    required: bool
    about: str


class CodeSymbol(BaseModel):
    """Something the code can use, to list beside the editor. ``insert`` is
    the text to put at the cursor; ``unit`` is SI, None for no unit."""

    group: str
    insert: str
    about: str
    unit: Optional[str] = None


class CodeProblem(BaseModel):
    """Something wrong with the code. ``line`` (from 1) is None for the
    whole text; ``column`` counts characters from 1, ``end_column`` is just
    after the name the problem is about, when it is about one."""

    line: Optional[int] = None
    column: Optional[int] = None
    end_line: Optional[int] = None
    end_column: Optional[int] = None
    message: str
    severity: Literal["error", "warning"] = "error"


class CodeHelp(ApiBaseView):
    """Each part's code name by its id (None for a part without a name
    yet), each flight event's in ``event_names``, and the code names two
    share. For a piece of code (``part`` or ``event``, and ``what``): the
    functions it defines, a template to start from, the names it can use in
    the order a person looks for them, and its problems."""

    message: str = "Code checked"
    code_names: dict[str, Optional[str]] = Field(default_factory=dict)
    event_names: dict[str, Optional[str]] = Field(default_factory=dict)
    clashes: list[CodeClash] = Field(default_factory=list)
    part: Optional[str] = None
    event: Optional[str] = None
    what: Optional[CodeWhat] = None
    functions: list[CodeFunction] = Field(default_factory=list)
    template: Optional[str] = None
    names: list[CodeSymbol] = Field(default_factory=list)
    problems: list[CodeProblem] = Field(default_factory=list)


# ---- the rocket as code sees it ----


def _code_name(part) -> Optional[str]:
    """The code name of a part or an event, None while it has no name."""
    name = (part.name or "").strip()
    return code_name(name) if name else None


def _limits(pair) -> Optional[tuple[float, float]]:
    if pair is None or len(pair) != 2 or None in pair:
        return None
    return (float(pair[0]), float(pair[1]))


class _Rocket:
    """The parts as code reaches them: names, controls, sensors, outputs
    and states, from the parts as far as they are known; and the flight's
    events, when they are known (None when not)."""

    def __init__(
        self, parts: list[CodePart], events: Optional[list[CodeEvent]] = None
    ):
        self.parts = parts
        self.events = events
        self.event_by_id = {}
        for event in events or []:
            self.event_by_id.setdefault(event.id, event)
        self.event_code = {e.id: _code_name(e) for e in events or []}
        counts = Counter(name for name in self.event_code.values() if name)
        self.event_shared = {n for n, count in counts.items() if count > 1}
        self.by_id = {}
        for part in parts:
            self.by_id.setdefault(part.id, part)
        self.code = {part.id: _code_name(part) for part in parts}
        counts = Counter(name for name in self.code.values() if name)
        self.shared = {name for name, count in counts.items() if count > 1}
        self.named = {}
        for part in parts:
            name = self.code[part.id]
            if name and name not in self.shared:
                self.named[name] = part
        # A fin set's id to the control fins that turn it
        self.turned_by = {}
        for part in parts:
            if part.kind == "control_fins" and part.fins in self.by_id:
                self.turned_by.setdefault(part.fins, part)

    def key(self, part: CodePart) -> Optional[str]:
        name = self.code.get(part.id)
        return name if name and name not in self.shared else None

    def event_key(self, event: CodeEvent) -> Optional[str]:
        name = self.event_code.get(event.id)
        return name if name and name not in self.event_shared else None

    def named_events(self) -> list[tuple[str, CodeEvent]]:
        """(code name, event) of each event with a code name of its own."""
        found = []
        for event in self.events or []:
            key = self.event_key(event)
            if key is not None:
                found.append((key, event))
        return found

    def event_outputs(self) -> list[tuple[str, CodeEvent, list[str]]]:
        return [
            (key, event, list(event.outputs))
            for key, event in self.named_events()
            if event.outputs
        ]

    def kinds(self) -> dict[str, str]:
        """Each part's kind by its code name, a continuous controller told
        apart from a sampled one."""
        kinds = {}
        for code, part in self.named.items():
            kind = part.kind or ""
            if kind == "controller" and _continuous(part):
                kind = "continuous_controller"
            kinds[code] = kind
        for fins_id, turner in self.turned_by.items():
            fins_key = self.key(self.by_id[fins_id])
            if fins_key:
                kinds[fins_key] = "control_fins"
        return kinds

    def sampled_controllers(self) -> list[tuple[str, CodePart]]:
        return [
            (key, part)
            for key, part in self.named.items()
            if part.kind == "controller" and not _continuous(part)
        ]

    def controls(self, part: CodePart):
        """The controls of ``part`` with the (low, high) of each, or None
        when it has controls not known yet; [] for none."""
        match part.kind:
            case "air_brakes":
                limits = None if part.clamp is False else (0.0, 1.0)
                return [("deployment_level", limits)]
            case "control_fins":
                n = part.n
                fins = self.by_id.get(part.fins) if part.fins else None
                if fins is not None and fins.n is not None:
                    n = fins.n
                if n is None:
                    return None
                limits = _limits(part.deflection_limits)
                return [(f"fin_{i + 1}", limits) for i in range(n)]
            case "generic_surface" | "thrust_effector" | "force_effector":
                given = part.control_limits or {}
                return [
                    (c, _limits(given.get(c))) for c in part.controls or []
                ]
        return []

    def controllables(self) -> list[tuple[str, CodePart, Optional[list]]]:
        """(key, part, controls) of each part with controls."""
        found = []
        for part in self.parts:
            key = self.key(part)
            controls = self.controls(part)
            if key is not None and controls != []:
                found.append((key, part, controls))
        return found

    def sensors(self) -> list[tuple[str, CodePart, Optional[list]]]:
        """(key, part, channels) of each sensor: channels as (name, unit,
        about), None for a sensor whose kind is not chosen yet."""
        found = []
        for part in self.parts:
            key = self.key(part)
            if part.kind == "sensor" and key is not None:
                found.append((key, part, _CHANNELS.get(part.sensor_kind)))
        return found

    def outputs(self) -> list[tuple[str, CodePart, list[str]]]:
        found = []
        for part in self.parts:
            key = self.key(part)
            if (
                part.kind == "controller"
                and not _continuous(part)
                and part.outputs
                and key is not None
            ):
                found.append((key, part, list(part.outputs)))
        return found

    def phase_states(self) -> list[tuple[str, CodePart, str]]:
        """(name in the rocket's state, controller, state) of the states of
        the continuous controllers."""
        found = []
        for part in self.parts:
            key = self.key(part)
            if part.kind == "controller" and _continuous(part) and key:
                for state in part.states or []:
                    found.append((f"{key}_{state}", part, state))
        return found

    def loaded_before(self, part: CodePart) -> set[str]:
        """The code names ``parts`` holds when ``part`` is built: those of
        the parts built before it (a fin set turned by control fins is
        built with them)."""
        loaded = set()
        for other in self.parts:
            if other.id == part.id:
                break
            if other.kind == "fins" and other.id in self.turned_by:
                continue
            for name in (
                self.code.get(other.id),
                (
                    self.code.get(other.fins)
                    if other.kind == "control_fins"
                    else None
                ),
            ):
                if name:
                    loaded.add(name)
        return loaded

    def world(self, part: CodePart, what: str) -> World:
        context = what in ("controller", "enable_on", "disable_on")
        sampled = part.kind == "controller" and not _continuous(part)
        if what == "controller" and sampled:
            memory = set(part.memory or {})
        elif what == "trigger":
            memory = set()  # the parachute's own, which starts empty
        else:
            memory = None
        return self._world(
            loaded=self.loaded_before(part),
            own=self.key(part) if context and sampled else None,
            memory=memory,
            states=tuple(part.states or ()) if _continuous(part) else (),
        )

    def event_world(self, event: CodeEvent, what: str) -> World:
        """What a flight event's code reaches. Events are built after the
        whole rocket, so every part is there when its code is loaded. Its
        switches share its memory with RocketPy, which the check cannot
        see."""
        return self._world(
            loaded=set(self.named) | set(self.shared),
            own=self.event_key(event),
            memory=set(event.memory or {}) if what == "event" else None,
            states=(),
            own_what="event",
        )

    def _world(self, loaded, own, memory, states, own_what="controller"):
        controls = self.controllables()
        sensors = self.sensors()
        turned = {}
        for fins_id, turner in self.turned_by.items():
            fins_key = self.key(self.by_id[fins_id])
            turner_key = self.key(turner)
            if fins_key and turner_key:
                turned[fins_key] = turner_key
        outputs = {key: tuple(o) for key, _, o in self.event_outputs()}
        outputs.update({key: tuple(o) for key, _, o in self.outputs()})
        return World(
            parts={n: p.name.strip() for n, p in self.named.items()},
            shared=set(self.shared) | set(self.event_shared),
            loaded=loaded,
            controls={
                key: None if c is None else tuple(n for n, _ in c)
                for key, _, c in controls
            },
            control_names={p.name: key for key, p, _ in controls},
            turned=turned,
            sensors={
                key: None if c is None else tuple(n for n, *_ in c)
                for key, _, c in sensors
            },
            sensor_names={p.name: key for key, p, _ in sensors},
            outputs=outputs,
            own=own,
            memory=memory,
            states=states,
            phase_states=tuple(n for n, *_ in self.phase_states()),
            events=(
                None
                if self.events is None
                else {k: e.name.strip() for k, e in self.named_events()}
            ),
            kinds=self.kinds(),
            own_what=own_what,
        )


# What a sensor reads, by its kind: RocketPy's ``channels``, with words.
_CHANNELS = {
    "barometer": [("pressure", "Pa", "pressure")],
    "accelerometer": [
        (f"a{axis}", "m/s^2", f"acceleration along the sensor's {axis} axis")
        for axis in "xyz"
    ],
    "gyroscope": [
        (
            f"w{axis}",
            "rad/s",
            f"angular velocity about the sensor's {axis} axis",
        )
        for axis in "xyz"
    ],
    "gnss": [
        ("latitude", "°", "latitude"),
        ("longitude", "°", "longitude"),
        ("altitude", "m", "altitude"),
    ],
}

# RocketPy's class for each kind of part, for the list of parts.
_CLASSES = {
    "nose": "NoseCone",
    "tail": "Tail",
    "rail_buttons": "RailButtons",
    "generic_surface": "GenericSurface",
    "parachute": "Parachute",
    "air_brakes": "AirBrakes",
    "control_fins": "ControlFins",
    "thrust_effector": "ThrustEffector",
    "force_effector": "ForceEffector",
}
_FIN_CLASSES = {
    "trapezoidal": "TrapezoidalFins",
    "elliptical": "EllipticalFins",
    "free_form": "FreeFormFins",
}
_SENSOR_CLASSES = {
    "barometer": "Barometer",
    "accelerometer": "Accelerometer",
    "gyroscope": "Gyroscope",
    "gnss": "GnssReceiver",
}


# ---- the answer for a request ----


def code_help(request: CodeRequest) -> CodeHelp:
    """The code names of the parts and events and, for a piece of code,
    what helps write it."""
    rocket = _Rocket(request.parts, request.events)
    answer = CodeHelp(
        code_names=dict(rocket.code),
        event_names=dict(rocket.event_code),
        clashes=_clashes(rocket),
    )
    if request.part is not None:
        part = rocket.by_id[request.part]
        what = request.what or _DEFAULT_WHAT[part.kind]
        piece = _Piece(rocket, part, what)
        found = {"part": part.id}
    elif request.event is not None:
        event = rocket.event_by_id[request.event]
        what = request.what or "event"
        piece = _EventPiece(rocket, event, what)
        found = {"event": event.id}
    else:
        return answer
    findings = check_code(
        request.code, piece.wanted, piece.world, what=piece.label
    )
    return answer.model_copy(
        update={
            **found,
            "what": what,
            "functions": piece.functions(),
            "template": piece.template(),
            "names": piece.names(),
            "problems": [_problem(f) for f in findings],
        }
    )


def _clashes(rocket: _Rocket) -> list[CodeClash]:
    """Code names two parts share, and those two events share or an event
    shares with a controller: RocketPy files records and outputs under an
    event's or a controller's code name."""
    clashes = {}
    for part in rocket.parts:
        name = rocket.code[part.id]
        if name in rocket.shared:
            clashes.setdefault(name, ([], []))[0].append(part.id)
    controllers = {}
    for part in rocket.parts:
        name = rocket.code[part.id]
        if part.kind == "controller" and name:
            controllers.setdefault(name, []).append(part.id)
    for event in rocket.events or []:
        name = rocket.event_code[event.id]
        if name in rocket.event_shared or (name and name in controllers):
            parts, events = clashes.setdefault(name, ([], []))
            events.append(event.id)
            for part_id in controllers.get(name, []):
                if part_id not in parts:
                    parts.append(part_id)
    return [
        CodeClash(code_name=name, parts=parts, events=events)
        for name, (parts, events) in clashes.items()
    ]


def _problem(finding: Finding) -> CodeProblem:
    return CodeProblem(
        line=finding.line,
        column=finding.column,
        end_line=finding.end_line,
        end_column=finding.end_column,
        message=finding.message,
        severity=finding.severity,
    )


def _rate(part: CodePart) -> str:
    """How often RocketPy calls the code of ``part``, in words."""
    rate = part.sampling_rate
    if rate is None or not rate > 0:
        return "at its sampling rate"
    return f"{rate:g} times a second"


def _limits_words(limits) -> str:
    if limits is None:
        return "no limits"
    return f"kept within {limits[0]:g} to {limits[1]:g}"


class _Piece:  # pylint: disable=too-many-instance-attributes
    """One piece of code of one part: what it defines and can use."""

    def __init__(self, rocket: _Rocket, part: CodePart, what: str):
        self.rocket = rocket
        self.part = part
        self.what = what
        self.key = rocket.key(part)
        self.world = rocket.world(part, what)
        self.controls = [
            (name, limits)
            for name, limits in (rocket.controls(part) or [])
            if what in ("thrust_effector", "force_effector")
        ]
        self.family = {
            "controller": "law" if _continuous(part) else "context",
            "trigger": "context",
            "enable_on": "context",
            "disable_on": "context",
            "thrust_effector": "thrust",
            "force_effector": "force",
        }[what]
        self.wanted = self._wanted()

    @property
    def label(self) -> str:
        return {
            "controller": "the controller",
            "trigger": "the parachute's trigger",
            "thrust_effector": "the thrust effector",
            "force_effector": "the force effector",
            "enable_on": "the controller's switch on",
            "disable_on": "the controller's switch off",
        }[self.what]

    # ---- functions ----

    def _wanted(self) -> list[Wanted]:
        controls = tuple(name for name, _ in self.controls)
        values = tuple("value" for _ in controls)
        match self.family:
            case "context" if self.what == "trigger":
                return [
                    Wanted(
                        "trigger", ("context",), ("context",), rule="trigger"
                    )
                ]
            case "context" if self.what == "controller":
                return [Wanted("controller", ("context",), ("context",))]
            case "context":
                return [Wanted("condition", ("context",), ("context",))]
            case "law":
                states = bool(self.part.states)
                arguments = ("states", "controls", "conditions")
                return [
                    Wanted("law", arguments, arguments, required=not states),
                    Wanted(
                        "state_derivative",
                        arguments,
                        arguments,
                        required=states,
                        refused=(
                            None
                            if states
                            else (
                                "`state_derivative` is for a controller with "
                                "states, and this one has none: name its states "
                                "first, or take the function out."
                            )
                        ),
                    ),
                ]
            case "thrust":
                return [
                    Wanted(
                        "thrust_and_nozzle",
                        ("thrust", "nozzle", *controls, "conditions"),
                        ("value", "value", *values, "conditions"),
                    )
                ]
        return [
            Wanted(
                "force_and_moment",
                (*controls, "conditions"),
                (*values, "conditions"),
            )
        ]

    def functions(self) -> list[CodeFunction]:
        return [
            CodeFunction(
                name=w.name,
                signature=w.signature,
                required=w.required,
                about=self._about(w.name),
            )
            for w in self.wanted
            if w.refused is None and w.unused is None
        ]

    def _about(self, name: str) -> str:
        rate = _rate(self.part)
        states = ", ".join(f"'{s}'" for s in self.part.states or [])
        controls = ", ".join(f"'{n}'" for n, _ in self.controls)
        values = (
            f" the value of each control ({controls}), in that order,"
            if controls
            else ""
        )
        return {
            "controller": (
                f"RocketPy calls it {rate} while the controller is on, with "
                "the flight's context: read the rocket's state and sensors "
                "from it and set controls as context.controls.<part>."
                "<control>. What it returns is ignored."
            ),
            "law": (
                "RocketPy calls it at every instant of the flight, inside "
                "the equations of motion, with the controller's own states "
                "(in order), the control inputs to set as controls.<part>."
                "<control>, and the flight's conditions. It must depend on "
                "its arguments alone; what it returns is ignored."
                + (
                    " It may be left out: the controller then only "
                    "integrates its states."
                    if self.part.states
                    else ""
                )
            ),
            "state_derivative": (
                "RocketPy calls it at every instant with the same arguments "
                "as the law. It returns the derivative with respect to time "
                f"of each state ({states}), one value per state in their "
                "order, as a list even for one."
            ),
            "trigger": (
                f"RocketPy checks it {rate} with the flight's context. Once "
                "it returns True the parachute opens, after its lag, and it "
                "is not checked again."
            ),
            "condition": (
                f"RocketPy checks it {rate} while the controller is off: "
                "once it returns True the controller is switched on."
                if self.what == "enable_on"
                else "RocketPy checks it after every run of the controller: "
                "once it returns True the controller is switched off."
            )
            + " An error in it does not stop the flight: RocketPy warns and "
            "takes it as False.",
            "thrust_and_nozzle": (
                "RocketPy calls it at every instant with the thrust so far "
                "(N) and where the nozzle exit is (m from the center of dry "
                f"mass), both in the body frame,{values} and the flight's "
                "conditions. It returns (thrust, nozzle) after the effector, "
                "each three numbers in the body frame."
            ),
            "force_and_moment": (
                f"RocketPy calls it at every instant with{values or ''} the "
                "flight's conditions. It returns (force, moment), each three "
                "numbers in the body frame: the force in N, the moment in N m "
                "about the center of dry mass (for an effector placed on the "
                "rocket, only its own torque)."
            ),
        }[name]

    # ---- names ----

    def names(self) -> list[CodeSymbol]:
        groups = {
            "context": (
                {
                    "controller": [
                        self._controls_names,
                        self._sensor_names,
                        self._flight_names,
                        self._memory_names,
                        self._own_outputs,
                        self._other_outputs,
                        self._event_outputs,
                        self._state_names,
                        self._record_names,
                        self._part_names,
                        self._other_names,
                    ],
                    "trigger": [
                        self._flight_names,
                        self._sensor_names,
                        self._other_outputs,
                        self._event_outputs,
                        self._memory_names,
                        self._state_names,
                        self._controls_names,
                        self._record_names,
                        self._part_names,
                        self._other_names,
                    ],
                }.get(
                    self.what,
                    [
                        self._flight_names,
                        self._sensor_names,
                        self._memory_names,
                        self._other_outputs,
                        self._event_outputs,
                        self._state_names,
                        self._part_names,
                        self._other_names,
                    ],
                )
            ),
            "law": [
                self._own_states,
                self._controls_names,
                self._flight_names,
                self._state_names,
                self._part_names,
                self._other_names,
            ],
        }.get(
            self.family,
            [
                self._arguments,
                self._flight_names,
                self._state_names,
                self._part_names,
                self._other_names,
            ],
        )
        return [name for group in groups for name in group()]

    @property
    def _on(self) -> str:
        """What the flight values are read on: the context, or the
        conditions a law or an effector is given."""
        return "context" if self.family == "context" else "conditions"

    def _controls_names(self) -> list[CodeSymbol]:
        group = "Controls it can set"
        view = "context.controls" if self.family == "context" else "controls"
        names = []
        for key, part, controls in self.rocket.controllables():
            title = part.name.strip()
            if part.kind == "air_brakes":
                limits = controls[0][1]
                kept = (
                    "kept within 0 to 1"
                    if limits
                    else "not kept within limits"
                )
                names.append(
                    CodeSymbol(
                        group=group,
                        insert=f"{view}.{key}.deployment_level",
                        about=f"How far '{title}' are deployed, from 0 "
                        f"(closed) to 1 (open); {kept}.",
                    )
                )
            elif part.kind == "control_fins":
                if controls is None:
                    names.append(
                        CodeSymbol(
                            group=group,
                            insert=f"{view}.{key}.fin_1",
                            about=f"The deflection of each fin of '{title}' "
                            "(fin_1, fin_2, ...), in rad: how many fins "
                            "its fin set has is not given yet.",
                            unit="rad",
                        )
                    )
                    continue
                for number, (control, limits) in enumerate(controls, 1):
                    names.append(
                        CodeSymbol(
                            group=group,
                            insert=f"{view}.{key}.{control}",
                            about=f"The deflection of fin {number} of "
                            f"'{title}'; {_limits_words(limits)}.",
                            unit="rad",
                        )
                    )
                names.append(
                    CodeSymbol(
                        group=group,
                        insert=f"{view}.{key}.update(parts.{key}."
                        "deflections(roll=0.0, pitch=0.0, yaw=0.0))",
                        about=f"Sets every fin of '{title}' at once from a "
                        "roll, a pitch and a yaw command, in rad.",
                        unit="rad",
                    )
                )
            else:
                for control, limits in controls:
                    names.append(
                        CodeSymbol(
                            group=group,
                            insert=f"{view}.{key}.{control}",
                            about=f"The control '{control}' of '{title}'; "
                            f"{_limits_words(limits)}.",
                        )
                    )
        return names

    def _sensor_names(self) -> list[CodeSymbol]:
        names = []
        for key, part, channels in self.rocket.sensors():
            title = part.name.strip()
            rate = (
                f", read {part.sampling_rate:g} times a second"
                if part.sampling_rate
                else ""
            )
            if channels is None:
                names.append(
                    CodeSymbol(
                        group="Sensors",
                        insert=f"context.sensors.{key}",
                        about=f"The readings of '{title}', which depend on "
                        "its kind, not chosen yet.",
                    )
                )
                continue
            for channel, unit, about in channels:
                names.append(
                    CodeSymbol(
                        group="Sensors",
                        insert=f"context.sensors.{key}.{channel}",
                        about=f"The latest {about} of '{title}'{rate}.",
                        unit=unit,
                    )
                )
        return names

    def _flight_names(self) -> list[CodeSymbol]:
        on = self._on
        flight = [
            ("time", "Time since the flight started.", "s"),
            ("state.x", "Position towards the East.", "m"),
            ("state.y", "Position towards the North.", "m"),
            ("state.z", "Altitude above sea level.", "m"),
            ("height_agl", "Height above the ground.", "m"),
            ("state.vx", "Velocity towards the East.", "m/s"),
            ("state.vy", "Velocity towards the North.", "m/s"),
            ("state.vz", "Velocity upwards.", "m/s"),
            *(
                (
                    f"state.e{i}",
                    f"Component {i} of the attitude quaternion.",
                    None,
                )
                for i in range(4)
            ),
            ("state.w1", "Angular velocity about the body x axis.", "rad/s"),
            ("state.w2", "Angular velocity about the body y axis.", "rad/s"),
            (
                "state.w3",
                "Angular velocity about the body z axis, the rocket's own "
                "(its roll rate).",
                "rad/s",
            ),
        ]
        if on == "context":
            flight += [
                (
                    f"state_dot.a{axis}",
                    f"Acceleration towards the {where}; reading it works "
                    "out the equations of motion.",
                    "m/s^2",
                )
                for axis, where in zip("xyz", ("East", "North", "sky"))
            ]
            flight += [
                (
                    f"state_dot.alpha{i}",
                    f"Angular acceleration about the rocket's body {axis} "
                    "axis.",
                    "rad/s^2",
                )
                for i, axis in zip((1, 2, 3), "xyz")
            ]
        flight += [
            ("pressure", "Air pressure at the rocket's altitude.", "Pa"),
            ("density", "Air density at the rocket's altitude.", "kg/m^3"),
            (
                "speed_of_sound",
                "Speed of sound at the rocket's altitude.",
                "m/s",
            ),
            ("mach", "Mach number of the air relative to the rocket.", None),
            (
                "wind_velocity",
                "Wind velocity at the rocket's altitude, in the Earth frame "
                "(x East, y North, z up).",
                "m/s",
            ),
            (
                "stream_velocity",
                "Velocity of the air relative to the rocket, in the body "
                "frame.",
                "m/s",
            ),
            (
                "stream_speed",
                "Speed of the air relative to the rocket.",
                "m/s",
            ),
        ]
        if on == "context":
            flight += [
                (
                    "dt",
                    "Time since this code was last called (1 / sampling "
                    "rate the first time).",
                    "s",
                ),
                ("sampling_rate", "How often this code is called.", "Hz"),
                (
                    "previous_time",
                    "Time of the previous call, None the first time.",
                    "s",
                ),
                (
                    "previous_state",
                    "The state at the previous call, None the first time.",
                    None,
                ),
                (
                    "phase_name",
                    "The flight phase: 'initial_phase', 'free_flight', or "
                    "'<parachute name>_parachute_descent'.",
                    None,
                ),
                (
                    "conditions",
                    "The air data and the state as one object, the "
                    "conditions an effector is given.",
                    None,
                ),
            ]
        else:
            flight += [
                (
                    "dynamic_viscosity",
                    "Dynamic viscosity of the air at the rocket's altitude.",
                    "Pa s",
                ),
                (
                    "body_to_earth",
                    "Rotation from the body frame to the Earth frame: "
                    "conditions.body_to_earth @ vector.",
                    None,
                ),
                (
                    "earth_to_body",
                    "Rotation from the Earth frame to the body frame.",
                    None,
                ),
            ]
        return [
            CodeSymbol(group="Flight", insert=f"{on}.{name}", about=a, unit=u)
            for name, a, u in flight
        ]

    def _memory_names(self) -> list[CodeSymbol]:
        if self.what == "trigger":
            return [
                CodeSymbol(
                    group="Memory",
                    insert='context.memory.get("name", 0.0)',
                    about="The trigger's own dictionary, kept from one "
                    "check to the next. It starts empty: read a value that "
                    "may not be there yet with .get.",
                )
            ]
        names = [
            CodeSymbol(
                group="Memory",
                insert=f'context.memory["{key}"]',
                about=f"Starts every flight as {value!r}, and keeps what "
                "the controller writes from one call to the next.",
            )
            for key, value in (self.part.memory or {}).items()
        ]
        names.append(
            CodeSymbol(
                group="Memory",
                insert='context.memory.get("name", 0.0)',
                about="The controller's memory, a dictionary kept from one "
                "call to the next: read a value that may not be there yet "
                "with .get, write one as context.memory[\"name\"] = value.",
            )
        )
        return names

    def _own_outputs(self) -> list[CodeSymbol]:
        if self.key is None:
            return []
        return [
            CodeSymbol(
                group="Outputs it shares",
                insert=f"context.outputs.{self.key}.{output}",
                about="A value this controller shares: write it here, and "
                "other code reads it. It keeps its value until written "
                "again, and starts every flight as None.",
            )
            for output in self.part.outputs or []
        ]

    def _other_outputs(self) -> list[CodeSymbol]:
        return [
            CodeSymbol(
                group="Other controllers' outputs",
                insert=f"context.outputs.{key}.{output}",
                about=f"Written by '{part.name.strip()}', None until it "
                "first does.",
            )
            for key, part, outputs in self.rocket.outputs()
            if key != self.key
            for output in outputs
        ]

    def _event_outputs(self) -> list[CodeSymbol]:
        """The flight events' outputs, but this event's own."""
        own = getattr(self, "event", None)
        return [
            CodeSymbol(
                group=self._EVENT_OUTPUTS,
                insert=f"context.outputs.{key}.{output}",
                about=f"Written by the flight event '{event.name.strip()}', "
                "None until it first does.",
            )
            for key, event, outputs in self.rocket.event_outputs()
            if event is not own
            for output in outputs
        ]

    _EVENT_OUTPUTS = "Events' outputs"

    def _state_names(self) -> list[CodeSymbol]:
        on = self._on
        return [
            CodeSymbol(
                group="States of continuous controllers",
                insert=f"{on}.state.{name}",
                about=f"The state '{state}' of '{part.name.strip()}', "
                "integrated with the flight while its equations follow it.",
            )
            for name, part, state in self.rocket.phase_states()
        ]

    def _record_names(self) -> list[CodeSymbol]:
        names = [
            CodeSymbol(
                group="Records and commands",
                insert="context.record(name=value)",
                about="Keeps values with their time, to look at after the "
                "flight.",
            )
        ]
        if self.what == "controller":
            names += [
                CodeSymbol(
                    group="Records and commands",
                    insert="context.commands.disable()",
                    about="Switches this controller off from now on.",
                ),
                CodeSymbol(
                    group="Records and commands",
                    insert="context.commands.terminate_flight()",
                    about="Ends the flight now.",
                ),
            ]
        return names

    def _own_states(self) -> list[CodeSymbol]:
        return [
            CodeSymbol(
                group="Its states",
                insert=f"states[{index}]",
                about=f"The state '{state}', which starts the flight at 0 "
                "and changes as state_derivative says.",
            )
            for index, state in enumerate(self.part.states or [])
        ]

    def _arguments(self) -> list[CodeSymbol]:
        group = "Its arguments"
        names = []
        if self.family == "thrust":
            names += [
                CodeSymbol(
                    group=group,
                    insert="thrust",
                    about="The thrust so far, three numbers in the body "
                    "frame: [0, 0, T] for the motor alone.",
                    unit="N",
                ),
                CodeSymbol(
                    group=group,
                    insert="nozzle",
                    about="Where the nozzle exit is so far, from the center "
                    "of dry mass, in the body frame.",
                    unit="m",
                ),
            ]
        for control, limits in self.controls:
            names.append(
                CodeSymbol(
                    group=group,
                    insert=control,
                    about=f"The value of the control '{control}' as a "
                    f"controller set it; {_limits_words(limits)}.",
                )
            )
        names.append(
            CodeSymbol(
                group=group,
                insert="conditions",
                about="The flight at this moment: its state and the air "
                "around the rocket (see Flight).",
            )
        )
        return names

    def _part_names(self) -> list[CodeSymbol]:
        names = []
        for code, part in self.rocket.named.items():
            title = part.name.strip()
            turner = self.rocket.turned_by.get(part.id)
            if part.kind == "fins" and turner is not None:
                about = (
                    f"The ControlFins of '{turner.name or turner.id}', "
                    f"which turn the fin set '{title}'."
                )
            elif part.kind == "fins" and (
                part.n in (1, 2) or (part.one_by_one and part.n)
            ):
                # Built one by one, as RocketPy's fin sets need 3 fins
                fin = _FIN_CLASSES.get(part.fins_kind, "Fins")[:-1]
                fins = (
                    f"parts.{code}[0]"
                    if part.n == 1
                    else (
                        f"parts.{code}[0] and parts.{code}[1]"
                        if part.n == 2
                        else f"parts.{code}[0] to parts.{code}[{part.n - 1}]"
                    )
                )
                about = (
                    f"A tuple of the RocketPy {fin} built for each fin of "
                    f"'{title}', in order: {fins}."
                )
            else:
                about = f"The RocketPy {_class(part)} built for '{title}'."
            names.append(
                CodeSymbol(group="Parts", insert=f"parts.{code}", about=about)
            )
        return names

    def _other_names(self) -> list[CodeSymbol]:
        names = [
            CodeSymbol(group="Other", insert="np", about="NumPy."),
            CodeSymbol(group="Other", insert="math", about="Python's math."),
        ]
        on = self._on
        names += [
            CodeSymbol(
                group="Other",
                insert=f"{on}.rocket",
                about="The rocket being flown: read it, do not change it.",
            ),
            CodeSymbol(
                group="Other",
                insert=f"{on}.environment",
                about="The environment it flies in, such as "
                f"{on}.environment.wind_velocity_x(z).",
            ),
        ]
        if on == "conditions":
            names.append(
                CodeSymbol(
                    group="Other",
                    insert="conditions.states_of(parts.name)",
                    about="The values of the states of a part with states "
                    "of its own, in their order.",
                )
            )
        names.append(
            CodeSymbol(
                group="Other",
                insert="events",
                about="The flight's events, by their code names: "
                "events.<code name>.",
            )
        )
        names += [
            CodeSymbol(
                group="Other",
                insert=name,
                about=about,
            )
            for name, about in _dynamics()
        ]
        return names

    # ---- the template ----

    def template(self) -> str:
        return {
            "context": self._context_template,
            "law": self._law_template,
            "thrust": self._thrust_template,
            "force": self._force_template,
        }[self.family]()

    def _context_template(self) -> str:
        if self.what == "trigger":
            return (
                "def trigger(context):\n"
                f"    # RocketPy checks this {_rate(self.part)}: once it "
                "returns True,\n"
                "    # the parachute opens, after its lag.\n"
                "    # Open on the way down, below 500 m above the ground\n"
                "    return context.state.vz < 0 and context.height_agl < "
                "500\n"
            )
        if self.what == "enable_on":
            return (
                "def condition(context):\n"
                f"    # Checked {_rate(self.part)} while the controller is "
                "off: once\n"
                "    # it returns True, the controller is switched on.\n"
                "    # On once the motor has burnt out\n"
                "    return context.time >= "
                "context.rocket.motor.burn_out_time\n"
            )
        if self.what == "disable_on":
            return (
                "def condition(context):\n"
                "    # Checked after every run of the controller: once it\n"
                "    # returns True, the controller is switched off.\n"
                "    # Off at apogee, once the rocket stops going up\n"
                "    return context.state.vz < 0\n"
            )
        return self._controller_template()

    def _controller_template(self) -> str:
        lines = [
            "def controller(context):",
            f"    # RocketPy calls this {_rate(self.part)} while the "
            "controller is on.",
            "    # Vertical speed, in m/s, and height above the ground, in m",
            "    vz = context.state.vz",
            "    height = context.height_agl",
        ]
        recorded = ["vz=vz", "height=height"]
        sensor = self._first_sensor()
        if sensor is not None:
            key, part, (channel, unit, about) = sensor
            lines += [
                f"    # The latest {about} of '{part.name.strip()}', in "
                f"{unit}",
                f"    {channel} = context.sensors.{key}.{channel}",
            ]
            recorded.append(f"{channel}={channel}")
        memory = self.part.memory or {}
        if memory:
            first, value = next(iter(memory.items()))
            number = isinstance(value, (int, float)) and not isinstance(
                value, bool
            )
            lines.append(
                "    # The memory keeps values from one run to the next"
            )
            if number:
                lines.append(
                    f'    context.memory["{first}"] = '
                    f'max(context.memory["{first}"], height)'
                )
            else:
                lines.append(
                    f'    {_variable(first)} = context.memory["{first}"]'
                )
        else:
            lines += [
                "    # The memory keeps values from one run to the next",
                '    context.memory["runs"] = context.memory.get("runs", 0) '
                "+ 1",
            ]
        lines += self._controller_controls()
        for key, part, outputs in self.rocket.outputs():
            if key == self.key:
                continue
            lines += [
                f"    # A value '{part.name.strip()}' shares",
                f"    {_variable(outputs[0])} = "
                f"context.outputs.{key}.{outputs[0]}",
            ]
            break
        if self.key is not None and self.part.outputs:
            output = self.part.outputs[0]
            lines += [
                "    # Share a value with other controllers",
                f"    context.outputs.{self.key}.{output} = vz",
            ]
        lines += [
            "    # Keep values to look at after the flight",
            f"    context.record({', '.join(recorded)})",
        ]
        return "\n".join(lines) + "\n"

    def _first_sensor(self):
        """The first sensor whose readings are known, a barometer first."""
        sensors = [s for s in self.rocket.sensors() if s[2] is not None]
        sensors.sort(key=lambda s: s[1].sensor_kind != "barometer")
        if not sensors:
            return None
        key, part, channels = sensors[0]
        return (
            key,
            part,
            channels[-1 if part.sensor_kind == "gyroscope" else 0],
        )

    def _controller_controls(self) -> list[str]:
        controllables = self.rocket.controllables()
        if not controllables:
            return [
                "    # This rocket has no part with controls yet: add air "
                "brakes, control",
                "    # fins, or a generic surface or an effector with "
                "controls, and set",
                "    # them here as context.controls.<part>.<control>.",
            ]
        key, part, controls = controllables[0]
        title = part.name.strip()
        if part.kind == "air_brakes":
            return [
                f"    # Open '{title}' on the way up, from 0 (closed) to 1 "
                "(open)",
                "    if vz > 0:",
                f"        context.controls.{key}.deployment_level = 0.5",
                "    else:",
                f"        context.controls.{key}.deployment_level = 0",
            ]
        if part.kind == "control_fins":
            return [
                f"    # Turn the fins of '{title}' against the roll rate, "
                "in rad",
                "    roll = -0.01 * context.state.w3",
                f"    context.controls.{key}.update(parts.{key}."
                "deflections(roll=roll))",
            ]
        if not controls:
            return [
                f"    # Set the controls of '{title}' here, as "
                f"context.controls.{key}.<control>",
            ]
        control = controls[0][0]
        return [
            f"    # Set the control '{control}' of '{title}'",
            f"    context.controls.{key}.{control} = 0.0",
        ]

    def _law_template(self) -> str:
        states = list(self.part.states or [])
        lines = [
            "def law(states, controls, conditions):",
            "    # RocketPy calls this at every instant of the flight, "
            "inside the",
            "    # equations of motion: it must depend on its arguments "
            "alone.",
            "    # Roll rate, in rad/s",
            "    w3 = conditions.state.w3",
        ]
        if states:
            lines += [
                f"    # The state '{states[0]}'",
                f"    {_variable(states[0])} = states[0]",
            ]
        controllables = self.rocket.controllables()
        if not controllables:
            lines += [
                "    # This rocket has no part with controls yet: set them "
                "here as",
                "    # controls.<part>.<control>.",
                "    pass",
            ]
        else:
            key, part, controls = controllables[0]
            title = part.name.strip()
            if part.kind == "air_brakes":
                lines += [
                    f"    # Open '{title}' on the way up, from 0 to 1",
                    f"    if conditions.state.vz > 0:",
                    f"        controls.{key}.deployment_level = 0.5",
                    "    else:",
                    f"        controls.{key}.deployment_level = 0",
                ]
            elif part.kind == "control_fins":
                lines += [
                    f"    # Turn the fins of '{title}' against the roll "
                    "rate, in rad",
                    f"    controls.{key}.update(parts.{key}.deflections("
                    "roll=-0.01 * w3))",
                ]
            elif controls:
                lines += [
                    f"    # Set the control '{controls[0][0]}' of '{title}'",
                    f"    controls.{key}.{controls[0][0]} = 0.0",
                ]
            else:
                lines += [
                    f"    # Set the controls of '{title}' here, as "
                    f"controls.{key}.<control>",
                    "    pass",
                ]
        text = "\n".join(lines) + "\n"
        if states:
            rates = ", ".join(
                ["conditions.state.w3", *("0.0" for _ in states[1:])]
            )
            text += (
                "\n\n"
                "def state_derivative(states, controls, conditions):\n"
                "    # The derivative of each state with respect to time, "
                "in the order\n"
                "    # of the states, as a list even for one\n"
                f"    return [{rates}]\n"
            )
        return text

    def _thrust_template(self) -> str:
        controls = [name for name, _ in self.controls]
        arguments = ", ".join(["thrust", "nozzle", *controls, "conditions"])
        lines = [
            f"def thrust_and_nozzle({arguments}):",
            "    # RocketPy calls this at every instant with the thrust so "
            "far, in N,",
            "    # and where the nozzle exit is, in m, both in the body "
            "frame. It",
            "    # returns both after the effector.",
        ]
        if controls:
            lines += [
                f"    # Tilt the thrust by '{controls[0]}', in rad, about "
                "the body x axis",
                "    force = abs(thrust)",
                f"    tilted = (0.0, -force * math.sin({controls[0]}), "
                f"force * math.cos({controls[0]}))",
                "    return tilted, nozzle",
            ]
        else:
            lines += [
                "    # With no controls, the thrust goes on as it was",
                "    return thrust, nozzle",
            ]
        return "\n".join(lines) + "\n"

    def _force_template(self) -> str:
        controls = [name for name, _ in self.controls]
        arguments = ", ".join([*controls, "conditions"])
        lines = [
            f"def force_and_moment({arguments}):",
            "    # RocketPy calls this at every instant. It returns (force, "
            "moment),",
            "    # in the body frame: the force in N, the moment in N m.",
            "    force = (0.0, 0.0, 0.0)",
        ]
        if controls:
            lines += [
                f"    # A torque about the rocket's axis, from "
                f"'{controls[0]}'",
                f"    moment = (0.0, 0.0, 1.0 * {controls[0]})",
            ]
        else:
            lines.append("    moment = (0.0, 0.0, 0.0)")
        lines.append("    return force, moment")
        return "\n".join(lines) + "\n"


def _event_rate(event: CodeEvent) -> str:
    """How often RocketPy checks a flight event, in words."""
    rate = event.sampling_rate
    if rate is None or not rate > 0:
        return "at the end of every solver step"
    return f"{rate:g} times a second"


# How the exact moment of an event is searched for, in words.
_SEARCHES = {
    "brentq": "Brent's method",
    "linear": "a straight line between the ends of the step",
    "cubic_hermite": "a cubic Hermite curve, from crossing and crossing_rate",
}


class _EventPiece(_Piece):  # pylint: disable=too-many-instance-attributes
    """One piece of code of one flight event: its own (``event``), or a
    switch written as code (``enable_on``, ``disable_on``)."""

    _EVENT_OUTPUTS = "Other events' outputs"

    # pylint: disable-next=super-init-not-called
    def __init__(self, rocket: _Rocket, event: CodeEvent, what: str):
        self.rocket = rocket
        self.event = event
        # What the names a piece shares with a controller's read of it: a
        # name, a memory, outputs.
        self.part = event
        self.what = what
        self.key = rocket.event_key(event)
        self.world = rocket.event_world(event, what)
        self.controls = []
        self.family = "context"
        self.wanted = self._wanted()

    # ---- its settings ----

    @property
    def _trigger(self) -> str:
        trigger = self.event.trigger
        return (trigger.kind if trigger else None) or "every_check"

    @property
    def _exact(self) -> Optional[CodeExactTime]:
        return self.event.exact_time

    @property
    def _solver(self) -> str:
        exact = self._exact
        return (exact.solver if exact else None) or "brentq"

    @property
    def _target(self) -> float:
        exact = self._exact
        target = exact.target if exact else None
        return 0.0 if target is None else float(target)

    def _fires(self) -> str:
        """When the event fires, in words: "fires at apogee"."""
        trigger = self.event.trigger
        match self._trigger:
            case "condition":
                return "fires when its trigger returns True"
            case "apogee":
                return "fires at apogee"
            case "burnout":
                return "fires at burnout"
            case "time":
                time = trigger.time if trigger else None
                return (
                    "fires from a time of the flight"
                    if time is None
                    else f"fires from t = {time:g} s"
                )
        return "fires every time it is checked, with no condition"

    @property
    def label(self) -> str:
        return {
            "event": "the event",
            "enable_on": "the event's switch on",
            "disable_on": "the event's switch off",
        }[self.what]

    # ---- functions ----

    def _wanted(self) -> list[Wanted]:
        context = ("context",)
        if self.what != "event":
            return [Wanted("condition", context, context)]
        condition = self._trigger == "condition"
        exact = self._exact is not None
        hermite = exact and self._solver == "cubic_hermite"
        if self.event.sampling_rate is not None:
            not_searched = (
                "the exact moment is searched for only in an event checked "
                "at every solver step."
            )
        else:
            not_searched = (
                "the exact moment is not searched for. Choose how it is "
                "searched for in the event's sheet for RocketPy to call it."
            )
        return [
            Wanted(
                "trigger",
                context,
                context,
                required=condition,
                unused=(
                    None
                    if condition
                    else f"`trigger` is not used: this event "
                    f"{self._fires()}. Choose \"On a condition\" in its "
                    "sheet for RocketPy to call it."
                ),
            ),
            Wanted(
                "crossing",
                context,
                context,
                required=exact,
                unused=(
                    None
                    if exact
                    else f"`crossing` is not used: {not_searched}"
                ),
            ),
            Wanted(
                "crossing_rate",
                context,
                context,
                required=hermite,
                unused=(
                    None
                    if hermite
                    else (
                        "`crossing_rate` is not used: only the cubic Hermite "
                        "search reads it."
                        if exact
                        else f"`crossing_rate` is not used: {not_searched}"
                    )
                ),
            ),
            Wanted("callback", context, context),
        ]

    def _about(self, name: str) -> str:
        rate = _event_rate(self.event)
        exact = self._exact is not None
        at = " at the exact moment crossing finds" if exact else ""
        return {
            "trigger": (
                f"RocketPy checks it {rate} while the event is on, with the "
                "flight's context. When it returns True the event fires and "
                f"the callback runs{at}."
            ),
            "callback": (
                f"RocketPy runs it each time the event fires (this one "
                f"{self._fires()}, checked {rate}), with the flight's "
                f"context{at}. It changes the course of the flight with "
                "context.commands, keeps values with context.record and "
                "writes the event's outputs. What it returns is ignored."
            ),
            "crossing": (
                "Once the event fires, RocketPy searches the last solver step "
                "for the moment this reaches the target, "
                f"{self._target:g}, by {_SEARCHES.get(self._solver, 'its search')}"
                ", and runs the callback at that moment. It is given the "
                "context of each moment it tries, and returns a number."
            ),
            "crossing_rate": (
                "How fast crossing changes, per second, at the same moment: "
                "the cubic Hermite search reads it beside crossing."
            ),
            "condition": (
                f"RocketPy checks it {rate} while the event is off: once it "
                "returns True the event is turned on."
                if self.what == "enable_on"
                else "RocketPy checks it after each time the event fires: once "
                "it returns True the event is turned off."
            )
            + " An error in it does not stop the flight: RocketPy warns and "
            "takes it as False.",
        }[name]

    # ---- names ----

    def names(self) -> list[CodeSymbol]:
        if self.what == "event":
            groups = [
                self._change_names,
                self._switch_names,
                self._controls_names,
                self._sensor_names,
                self._flight_names,
                self._memory_names,
                self._own_outputs,
                self._other_outputs,
                self._event_outputs,
                self._state_names,
                self._record_names,
                self._part_names,
                self._other_names,
            ]
        else:
            groups = [
                self._flight_names,
                self._sensor_names,
                self._memory_names,
                self._other_outputs,
                self._event_outputs,
                self._state_names,
                self._part_names,
                self._other_names,
            ]
        return [name for group in groups for name in group()]

    def _change_names(self) -> list[CodeSymbol]:
        group = "Change the flight"
        command = "context.commands"
        names = [
            CodeSymbol(
                group=group,
                insert=f"{command}.terminate_flight()",
                about="Ends the flight at this moment.",
            ),
            CodeSymbol(
                group=group,
                insert=f'{command}.start_flight_phase("coast")',
                about="Starts a phase of the flight with this name, read as "
                "context.phase_name and kept in the results. It flies the "
                "same equations, unless set_dynamics is called too. With "
                "lag=1.0 it starts 1 s later.",
            ),
        ]
        for key, part in self.rocket.named.items():
            if part.kind == "parachute":
                names.append(
                    CodeSymbol(
                        group=group,
                        insert=f"{command}.set_dynamics(PARACHUTE_DYNAMICS, "
                        f"parachute=parts.{key})",
                        about="Flies the rest of the flight as a descent "
                        f"under '{part.name.strip()}': its drag only, with "
                        "the attitude held as it is.",
                    )
                )
        names.append(
            CodeSymbol(
                group=group,
                insert=f"{command}.set_dynamics(SIX_DOF_DYNAMICS)",
                about="Flies the rest of the flight with RocketPy's equations "
                "of free flight, in six degrees of freedom, such as after a "
                "descent under a parachute.",
            )
        )
        for key, part in self.rocket.named.items():
            if part.kind != "generic_surface":
                continue
            title = part.name.strip()
            names += [
                CodeSymbol(
                    group=group,
                    insert=f"{command}.activate_surface(parts.{key})",
                    about=f"Switches '{title}' on: it makes force from this "
                    "moment on. Set it to start the flight switched off for "
                    "this to matter.",
                ),
                CodeSymbol(
                    group=group,
                    insert=f"{command}.deactivate_surface(parts.{key})",
                    about=f"Switches '{title}' off: it makes no force from "
                    "this moment on, for the rest of this flight.",
                ),
            ]
        return names

    def _switch_names(self) -> list[CodeSymbol]:
        group = "Other events and controllers"
        command = "context.commands"
        found = [
            (f"events.{key}", f"the flight event '{event.name.strip()}'")
            for key, event in self.rocket.named_events()
            if event is not self.event
        ] + [
            (f"parts.{key}", f"the controller '{part.name.strip()}'")
            for key, part in self.rocket.sampled_controllers()
        ]
        names = []
        for name, words in found:
            names += [
                CodeSymbol(
                    group=group,
                    insert=f"{command}.enable_event({name})",
                    about=f"Turns {words} on from now on.",
                ),
                CodeSymbol(
                    group=group,
                    insert=f"{command}.disable_event({name})",
                    about=f"Turns {words} off from now on.",
                ),
            ]
        return names

    def _memory_names(self) -> list[CodeSymbol]:
        names = [
            CodeSymbol(
                group="Memory",
                insert=f'context.memory["{key}"]',
                about=f"Starts every flight as {value!r}, and keeps what the "
                "event's functions write from one check to the next.",
            )
            for key, value in (self.event.memory or {}).items()
        ]
        names.append(
            CodeSymbol(
                group="Memory",
                insert='context.memory.get("name", 0.0)',
                about="The event's memory, a dictionary its functions share "
                "and keep from one check to the next: read a value that may "
                "not be there yet with .get, write one as "
                'context.memory["name"] = value.',
            )
        )
        return names

    def _own_outputs(self) -> list[CodeSymbol]:
        if self.key is None:
            return []
        return [
            CodeSymbol(
                group="Outputs it shares",
                insert=f"context.outputs.{self.key}.{output}",
                about="A value this event shares: write it here, and other "
                "code reads it. It keeps its value until written again, and "
                "starts every flight as None.",
            )
            for output in self.event.outputs or []
        ]

    def _other_outputs(self) -> list[CodeSymbol]:
        return [
            CodeSymbol(
                group="Controllers' outputs",
                insert=f"context.outputs.{key}.{output}",
                about=f"Written by the controller '{part.name.strip()}', "
                "None until it first does.",
            )
            for key, part, outputs in self.rocket.outputs()
            for output in outputs
        ]

    def _record_names(self) -> list[CodeSymbol]:
        return [
            CodeSymbol(
                group="Records and commands",
                insert="context.record(name=value)",
                about="Keeps values with their time, to look at after the "
                "flight.",
            ),
            CodeSymbol(
                group="Records and commands",
                insert="context.commands.disable()",
                about="Turns this event off from now on. Its switch on can "
                "turn it on again.",
            ),
        ]

    # ---- the template ----

    def template(self) -> str:
        rate = _event_rate(self.event)
        if self.what == "enable_on":
            return (
                "def condition(context):\n"
                f"    # Checked {rate} while the event is off:\n"
                "    # once it returns True, the event is turned on.\n"
                "    # On once the motor has burnt out\n"
                "    return context.time >= "
                "context.rocket.motor.burn_out_time\n"
            )
        if self.what == "disable_on":
            return (
                "def condition(context):\n"
                "    # Checked after each time the event fires: once it\n"
                "    # returns True, the event is turned off.\n"
                "    # Off once the rocket is coming down\n"
                "    return context.state.vz < 0\n"
            )
        pieces = []
        if self._trigger == "condition":
            pieces.append(
                "def trigger(context):\n"
                f"    # RocketPy checks this {rate}:\n"
                "    # once it returns True, the event fires.\n"
                "    # On the way down, below 500 m above the ground\n"
                "    return context.state.vz < 0 and context.height_agl < "
                "500\n"
            )
        if self._exact is not None:
            target = self._target
            pieces.append(
                "def crossing(context):\n"
                "    # A number that reaches the target, "
                f"{target:g}, at the moment\n"
                "    # the event happens: here 500 m above the ground\n"
                f"    return context.height_agl - {500 - target:g}\n"
            )
            if self._solver == "cubic_hermite":
                pieces.append(
                    "def crossing_rate(context):\n"
                    "    # How fast crossing changes, per second\n"
                    "    return context.state.vz\n"
                )
        pieces.append(self._callback_template())
        return "\n\n".join(pieces)

    def _callback_template(self) -> str:
        at = (
            ", at the exact\n    # moment crossing finds"
            if self._exact is not None
            else ""
        )
        lines = [
            "def callback(context):",
            f"    # RocketPy runs this when the event fires{at}.",
        ]
        memory = self.event.memory or {}
        if memory:
            first, value = next(iter(memory.items()))
            number = isinstance(value, (int, float)) and not isinstance(
                value, bool
            )
            lines.append(
                "    # The memory keeps values from one check to the next"
            )
            if number:
                lines.append(
                    f'    context.memory["{first}"] = '
                    f'max(context.memory["{first}"], context.height_agl)'
                )
            else:
                lines.append(
                    f'    {_variable(first)} = context.memory["{first}"]'
                )
        if self.key is not None and self.event.outputs:
            output = self.event.outputs[0]
            lines += [
                "    # Share a value with other events and controllers",
                f"    context.outputs.{self.key}.{output} = context.state.vz",
            ]
        lines += [
            "    # Keep values to look at after the flight",
            "    context.record(height=context.height_agl, "
            "speed=context.stream_speed)",
            "    # Change the course of the flight with context.commands, "
            "such as",
            '    # context.commands.start_flight_phase("coast")',
        ]
        return "\n".join(lines) + "\n"


def _variable(name: str) -> str:
    """``name`` as a Python variable: a memory key or an output may be any
    text."""
    text = "".join(c if c.isalnum() or c == "_" else "_" for c in name)
    if not text or text[0].isdigit():
        text = f"value_{text}"
    return f"{text}_" if keyword.iskeyword(text) else text


def _class(part: CodePart) -> str:
    if part.kind == "fins":
        return _FIN_CLASSES.get(part.fins_kind, "Fins")
    if part.kind == "sensor":
        return _SENSOR_CLASSES.get(part.sensor_kind, "Sensor")
    if part.kind == "controller":
        return "ContinuousController" if _continuous(part) else "Controller"
    if part.kind == "generic_surface" and part.linear:
        return "LinearGenericSurface"
    return _CLASSES.get(part.kind, "object")


def _dynamics() -> list[tuple[str, str]]:
    """RocketPy's names for the equations of a flight phase, as the scope
    of the code gives them (``CodeScope``)."""
    from rocketpy.simulation.helpers import (  # pylint: disable=import-outside-toplevel
        dynamics,
    )

    found = []
    for name in dir(dynamics):
        if not (name.endswith("_DYNAMICS") and name.isupper()):
            continue
        value = getattr(dynamics, name)
        if isinstance(value, dict):
            about = "Every set of RocketPy's equations of motion, by name."
        else:
            phase = getattr(value, "name", name).replace("_", " ")
            about = (
                f"RocketPy's equations of motion for a {phase} phase, for "
                "context.commands.set_dynamics(...)."
            )
        found.append((name, about))
    return found
