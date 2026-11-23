"""The flight configuration: the rail, how the flight starts, the solver and
the flight's events (``design/DECISIONS.md`` 13.6).

Field names are the arguments of RocketPy's ``Flight`` and ``Event``, with
RocketPy's defaults. A flight event's ``code`` defines ``callback(context)``,
and ``trigger(context)``, ``crossing(context)`` and ``crossing_rate(context)``
when its settings need them (14.4).
"""

from __future__ import annotations

from typing import Annotated, Literal, Optional, Union

from pydantic import Field, field_validator, model_validator

from engine.specs.common import (
    Id,
    MemoryValue,
    SpecModel,
    Vector3,
    When,
    WhenNever,
    check_names,
    check_unique,
    code_name,
)

# How the flight starts


class StartOnRail(SpecModel):
    """At rest on the rail, at its inclination and heading."""

    kind: Literal["rail"] = "rail"


class Attitude(SpecModel):
    """The rocket's attitude as angles, in degrees, like the rail's; the
    engine turns them into the Euler parameters RocketPy's
    ``initial_solution`` takes."""

    inclination: float
    heading: float
    roll: float


class StartFromState(SpecModel):
    """From a given state, RocketPy's ``initial_solution``: the time in s,
    the position (east, north, up) in m from the launch point, the velocity
    in m/s in the same axes, the attitude, and the angular rates (w1, w2, w3)
    in rad/s in the rocket's axes."""

    kind: Literal["state"] = "state"
    time: float = Field(ge=0)
    position: Vector3
    velocity: Vector3
    attitude: Attitude
    rates: Vector3


Start = Annotated[
    Union[StartOnRail, StartFromState], Field(discriminator="kind")
]

# A tolerance of the solver: one for every state, or one per state.
_Positive = Annotated[float, Field(gt=0)]
Tolerance = Union[_Positive, Annotated[list[_Positive], Field(min_length=1)]]


# Flight events


class TriggerEveryCheck(SpecModel):
    """No trigger: the event fires every time it is checked (RocketPy's
    ``trigger=None``)."""

    kind: Literal["every_check"] = "every_check"


class TriggerCondition(SpecModel):
    """The code defines ``trigger(context)``, which returns True to fire."""

    kind: Literal["condition"] = "condition"


class TriggerApogee(SpecModel):
    kind: Literal["apogee"] = "apogee"


class TriggerBurnout(SpecModel):
    kind: Literal["burnout"] = "burnout"


class TriggerTime(SpecModel):
    """Fires from this time of the flight on, in s."""

    kind: Literal["time"] = "time"
    time: float = Field(ge=0)


EventTrigger = Annotated[
    Union[
        TriggerEveryCheck,
        TriggerCondition,
        TriggerApogee,
        TriggerBurnout,
        TriggerTime,
    ],
    Field(discriminator="kind"),
]


class ExactTime(SpecModel):
    """Find the moment the event happened between two solver steps: the
    moment ``crossing(context)``, from the code, crosses ``target``.
    RocketPy's ``exact_time_config``; the "cubic_hermite" solver also needs
    ``crossing_rate(context)``, its rate of change."""

    solver: Literal["brentq", "linear", "cubic_hermite"] = "brentq"
    target: float = 0.0


class FlightEventSpec(SpecModel):
    """RocketPy's ``Event``, given to the flight."""

    id: Id
    name: str = Field(min_length=1)
    code: str
    trigger: EventTrigger = Field(default_factory=TriggerEveryCheck)
    trigger_only_once: bool = False
    # In Hz. None: checked at the end of every solver step.
    sampling_rate: Optional[float] = Field(None, gt=0)
    time_overshootable: bool = True
    exact_time: Optional[ExactTime] = None
    enabled: bool = True
    enable_on: When = Field(default_factory=WhenNever)
    disable_on: When = Field(default_factory=WhenNever)
    memory: dict[str, MemoryValue] = Field(default_factory=dict)
    outputs: list[str] = Field(default_factory=list)
    # Lower first, among the events due at the same time. RocketPy's own:
    # 0 rail, apogee and landing, 1 sensors, 2 parachutes, 3 controllers.
    priority: Literal[0, 1, 2, 3, 4] = 4

    @field_validator("outputs")
    @classmethod
    def _output_names(cls, value):
        check_names(value, "output")
        return value

    @model_validator(mode="after")
    def _exact_time_unsampled(self):
        if self.exact_time is not None and self.sampling_rate is not None:
            raise ValueError(
                "An exact time is found only for an event checked at every "
                "solver step: remove the sampling rate or the exact time."
            )
        return self


# The flight configuration


class FlightSpec(SpecModel):
    """RocketPy's ``Flight``, without its rocket and environment."""

    name: str = Field("Flight", min_length=1)
    rail_length: float = Field(gt=0)
    # In degrees, from the ground.
    inclination: float = Field(80.0, ge=0, le=90)
    # In degrees, from north towards east.
    heading: float = 90.0
    start: Start = Field(default_factory=StartOnRail)
    terminate_on_apogee: bool = False
    # In s.
    max_time: float = Field(600.0, gt=0)
    ode_solver: Literal["RK23", "RK45", "DOP853", "Radau", "BDF", "LSODA"] = (
        "LSODA"
    )
    rtol: Tolerance = 1e-6
    # None: RocketPy's, 1e-3 for positions, velocities and rates and 1e-6
    # for the Euler parameters.
    atol: Optional[Tolerance] = None
    # In s. None: no limit (RocketPy's default, infinity).
    max_time_step: Optional[float] = Field(None, gt=0)
    min_time_step: float = Field(0.0, ge=0)
    time_overshoot: bool = True
    equations_of_motion: Literal["standard", "solid_propulsion"] = "standard"
    events: list[FlightEventSpec] = Field(default_factory=list)

    @model_validator(mode="after")
    def _check_events(self):
        check_unique(
            [event.id for event in self.events],
            "Two events have the id '{}': each event needs its own.",
        )
        check_unique(
            [code_name(event.name) for event in self.events],
            "Two events have names that give the code name '{}': rename "
            "one.",
        )
        return self
