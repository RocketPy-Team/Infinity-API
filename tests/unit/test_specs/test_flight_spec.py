import copy

import pytest
from pydantic import ValidationError

from engine.specs.flight import FlightSpec
from tests.unit.test_specs.calisto import CALISTO_CASE

CALISTO = CALISTO_CASE["flight"]

EVENT = {
    "id": "deploy-at-500",
    "name": "Deploy at 500 m",
    "code": "def crossing(context):\n    return context.height_agl - 500\n\n"
    "def callback(context):\n    context.record('deployed', True)\n",
    "trigger": {"kind": "apogee"},
    "trigger_only_once": True,
    "exact_time": {"solver": "brentq", "target": 0.0},
    "enable_on": {"kind": "time", "time": 2.0},
    "disable_on": {"kind": "code", "code": "def disable_on(context): ..."},
    "memory": {"count": 0, "label": "first"},
    "outputs": ["deployed_at"],
    "priority": 2,
}

START_FROM_STATE = {
    "kind": "state",
    "time": 3.0,
    "position": [10.0, 20.0, 300.0],
    "velocity": [1.0, 2.0, 120.0],
    "attitude": {"inclination": 84.0, "heading": 2.0, "roll": 0.0},
    "rates": [0.0, 0.0, 0.1],
}


def _flight(**changes) -> dict:
    data = copy.deepcopy(CALISTO)
    data.update(copy.deepcopy(changes))
    return data


def _round_trips(spec: FlightSpec) -> None:
    dumped = spec.model_dump(mode="json")
    again = FlightSpec.model_validate(dumped)
    assert again == spec
    assert again.model_dump(mode="json") == dumped


def test_calisto_flight_parses_and_round_trips():
    spec = FlightSpec.model_validate(CALISTO)
    assert (spec.rail_length, spec.inclination, spec.heading) == (5.2, 85, 0)
    assert spec.start.kind == "rail"
    _round_trips(spec)


def test_a_flight_with_a_start_state_and_events_round_trips():
    other = {
        "id": "log",
        "name": "Log",
        "code": "def callback(context): ...",
        "sampling_rate": 10,
    }
    spec = FlightSpec.model_validate(
        _flight(
            start=START_FROM_STATE,
            atol=[1e-3] * 6 + [1e-6] * 4 + [1e-3] * 3,
            rtol=1e-5,
            max_time_step=0.1,
            ode_solver="DOP853",
            equations_of_motion="solid_propulsion",
            events=[EVENT, other],
        )
    )
    assert spec.start.attitude.roll == 0
    assert spec.events[0].trigger.kind == "apogee"
    assert spec.events[1].trigger.kind == "every_check"
    _round_trips(spec)


def test_rocketpys_defaults():
    spec = FlightSpec(rail_length=1.0)
    assert spec.name == "Flight"
    assert (spec.inclination, spec.heading) == (80, 90)
    assert spec.terminate_on_apogee is False
    assert spec.max_time == 600
    assert spec.max_time_step is None
    assert spec.min_time_step == 0
    assert (spec.rtol, spec.atol) == (1e-6, None)
    assert spec.time_overshoot is True
    assert spec.ode_solver == "LSODA"
    assert spec.equations_of_motion == "standard"
    assert spec.events == []


def test_rocketpys_event_defaults():
    spec = FlightSpec.model_validate(
        _flight(events=[{"id": "e", "name": "E", "code": ""}])
    )
    event = spec.events[0]
    assert event.trigger.kind == "every_check"
    assert event.sampling_rate is None
    assert event.trigger_only_once is False
    assert event.time_overshootable is True
    assert event.enabled is True
    assert (event.enable_on.kind, event.disable_on.kind) == ("never", "never")
    assert (event.memory, event.outputs, event.priority) == ({}, [], 4)
    assert event.exact_time is None


@pytest.mark.parametrize(
    "trigger",
    [
        {"kind": "every_check"},
        {"kind": "condition"},
        {"kind": "apogee"},
        {"kind": "burnout"},
        {"kind": "time", "time": 4.5},
    ],
    ids=lambda trigger: trigger["kind"],
)
def test_every_event_trigger(trigger):
    event = {**EVENT, "trigger": trigger}
    spec = FlightSpec.model_validate(_flight(events=[event]))
    assert spec.events[0].trigger.kind == trigger["kind"]


def test_event_ids_are_unique():
    other = {**EVENT, "name": "Other"}
    with pytest.raises(ValidationError, match="Two events have the id"):
        FlightSpec.model_validate(_flight(events=[EVENT, other]))


def test_event_code_names_are_unique():
    other = {**EVENT, "id": "other", "name": "deploy at 500 M"}
    with pytest.raises(ValidationError, match="code name 'deploy_at_500_m'"):
        FlightSpec.model_validate(_flight(events=[EVENT, other]))


def test_an_exact_time_is_for_an_event_checked_at_every_step():
    event = {**EVENT, "sampling_rate": 20}
    with pytest.raises(ValidationError, match="remove the sampling rate"):
        FlightSpec.model_validate(_flight(events=[event]))


@pytest.mark.parametrize("outputs", [["deployed at"], ["x", "x"], ["None"]])
def test_event_output_names_are_checked(outputs):
    event = {**EVENT, "outputs": outputs}
    with pytest.raises(ValidationError, match="cannot be used|only once"):
        FlightSpec.model_validate(_flight(events=[event]))


@pytest.mark.parametrize(
    "changes",
    [
        {"rail_length": 0},
        {"inclination": 95},
        {"max_time": 0},
        {"rtol": []},
        {"atol": [1e-3, -1e-6]},
        {"ode_solver": "Euler"},
        {"equations_of_motion": "3dof"},
        {"events": [{**EVENT, "priority": 5}]},
        {"events": [{**EVENT, "exact_time": {"solver": "newton"}}]},
    ],
    ids=lambda changes: next(iter(changes)),
)
def test_values_out_of_range_are_rejected(changes):
    with pytest.raises(ValidationError):
        FlightSpec.model_validate(_flight(**changes))


def test_a_start_state_needs_its_whole_state():
    start = {k: v for k, v in START_FROM_STATE.items() if k != "rates"}
    with pytest.raises(ValidationError, match="rates"):
        FlightSpec.model_validate(_flight(start=start))


@pytest.mark.parametrize(
    "data",
    [
        _flight(verbose=True),
        _flight(start={"kind": "rail", "length": 5.2}),
        _flight(events=[{**EVENT, "callback": "def callback(context): ..."}]),
    ],
    ids=["flight", "start", "event"],
)
def test_an_unknown_field_is_rejected(data):
    with pytest.raises(ValidationError, match="Extra inputs"):
        FlightSpec.model_validate(data)
