"""A Calisto with a controller, a sensor and a flight event: the Summary's
activity and the "Control" outputs.

Built with RocketPy's control API: air brakes moved by a sampled
``Controller`` that records values, a ``Barometer``, a
``ContinuousController`` that integrates the climb as a state, and an
``Event`` that fires after burnout, writes an output and records the
barometer. Its rail buttons have no height, so RocketPy computes no bending
moments for them.
"""

import pytest
from rocketpy import Barometer, ContinuousController, Event

from engine.results.outputs import get_output, list_outputs
from engine.results.summary import summarize


def brake(context):
    """Half open after burnout while climbing, closed otherwise."""
    climbing = context.time > 3.9 and context.state.vz > 0
    level = 0.5 if climbing else 0.0
    context.controls.air_brakes.deployment_level = level
    # A number, read as an output; a text, which is not
    context.record(height=context.height_agl, mode="coast")


def watch(context):
    context.outputs.coast_monitor.vertical_speed = context.state.vz
    context.record(pressure=context.sensors.barometer.pressure)


def climb(states, controls, conditions):
    return [conditions.state.vz]


@pytest.fixture(scope="module")
def controlled_flight(build_calisto, fly_calisto):
    environment, rocket = build_calisto()
    rocket.add_air_brakes(
        drag_coefficient_curve=[
            [0, 0, 0],
            [1, 0, 1.0],
            [0, 2, 0],
            [1, 2, 1.0],
        ],
        controller_function=brake,
        sampling_rate=10,
        name="Air Brakes",
        controller_name="Brake Controller",
    )
    rocket.add_sensor(Barometer(sampling_rate=20, name="Barometer"), 0.5)
    rocket.add_controller(
        ContinuousController(
            states=("climb",), state_derivative=climb, name="Climb Observer"
        )
    )
    monitor = Event(
        watch,
        trigger="burnout",
        sampling_rate=5,
        outputs=("vertical_speed",),
        name="Coast Monitor",
    )
    return fly_calisto(environment, rocket, custom_events=[monitor])


@pytest.fixture(scope="module")
def summary(controlled_flight):
    return summarize(controlled_flight)


@pytest.fixture(scope="module")
def control_outputs(controlled_flight):
    return {
        o.name: o
        for o in list_outputs(controlled_flight)
        if o.group == "Control"
    }


def test_controllers(summary, controlled_flight):
    sampled, continuous = summary.activity.controllers
    controller = controlled_flight.controllers[0]
    assert sampled.name == "Brake Controller"
    assert sampled.continuous is False
    assert sampled.sampling_rate == 10
    assert sampled.runs == len(controller.triggered_times)
    assert sampled.runs > 100
    assert sampled.first_run == pytest.approx(controller.triggered_times[0])
    assert sampled.last_run == pytest.approx(controller.triggered_times[-1])

    assert continuous.name == "Climb Observer"
    assert continuous.continuous is True
    assert continuous.sampling_rate is None
    assert continuous.runs is None


def test_sensors(summary, controlled_flight):
    (sensor,) = summary.activity.sensors
    assert sensor.name == "Barometer"
    assert sensor.kind == "Barometer"
    assert sensor.sampling_rate == 20
    readings = controlled_flight.sensor_history["Barometer"].pressure
    assert sensor.readings == len(readings.y_array)
    assert sensor.readings > 100


def test_flight_events(summary, controlled_flight):
    (event,) = summary.activity.events
    monitor = controlled_flight.custom_events[0]
    assert event.name == "Coast Monitor"
    assert event.sampling_rate == 5
    assert event.times_fired == len(monitor.triggered_times)
    assert event.first_time == pytest.approx(monitor.triggered_times[0])
    assert event.last_time == pytest.approx(monitor.triggered_times[-1])
    # It fires from burnout on
    assert event.first_time >= controlled_flight.rocket.motor.burn_out_time


def test_control_outputs_are_listed(control_outputs):
    assert set(control_outputs) == {
        "controls.air_brakes.deployment_level",
        "state_history.climb_observer.climb",
        "sensor_history.barometer.pressure",
        "event_outputs.coast_monitor.vertical_speed",
        "records.brake_controller.height",
        "records.coast_monitor.pressure",
    }
    assert control_outputs["sensor_history.barometer.pressure"].unit == "Pa"
    label = control_outputs["controls.air_brakes.deployment_level"].label
    assert label == "Air Brakes: deployment level"


def test_a_record_that_is_not_a_number_is_left_out(
    control_outputs, controlled_flight
):
    records = controlled_flight.records["Brake Controller"]
    assert records["mode"][0][1] == "coast"
    assert "records.brake_controller.mode" not in control_outputs


def test_control_outputs_are_rocketpy_s_histories(
    control_outputs, controlled_flight
):
    flight = controlled_flight
    histories = {
        "controls.air_brakes.deployment_level": (
            flight.controls.air_brakes.deployment_level
        ),
        "state_history.climb_observer.climb": (
            flight.state_history.climb_observer.climb
        ),
        "sensor_history.barometer.pressure": (
            flight.sensor_history.barometer.pressure
        ),
    }
    for name, function in histories.items():
        curve = get_output(flight, name, max_points=10_000)
        assert curve.x == pytest.approx(list(function.x_array)), name
        assert curve.y == pytest.approx(list(function.y_array)), name

    points = {
        "event_outputs.coast_monitor.vertical_speed": (
            flight.event_outputs["Coast Monitor"]["vertical_speed"]
        ),
        "records.brake_controller.height": (
            flight.records["Brake Controller"]["height"]
        ),
        "records.coast_monitor.pressure": (
            flight.records["Coast Monitor"]["pressure"]
        ),
    }
    for name, written in points.items():
        curve = get_output(flight, name, max_points=10_000)
        assert curve.x == pytest.approx([float(t) for t, _ in written]), name
        assert curve.y == pytest.approx([float(v) for _, v in written]), name

    deployment = get_output(flight, "controls.air_brakes.deployment_level")
    assert max(deployment.y) == pytest.approx(0.5)


def test_every_output_is_fetchable(controlled_flight):
    for output in list_outputs(controlled_flight):
        curve = get_output(controlled_flight, output.name, max_points=100)
        assert 0 < curve.n_points <= 100, output.name


def test_no_bending_moments_without_button_height(summary, controlled_flight):
    assert summary.rail.max_rail_button1_bending_moment is None
    assert summary.rail.max_rail_button2_bending_moment is None
    assert summary.rail.max_rail_button1_normal_force is not None
    names = {o.name for o in list_outputs(controlled_flight)}
    assert "rail_button1_normal_force" in names
    assert "rail_button1_bending_moment" not in names
