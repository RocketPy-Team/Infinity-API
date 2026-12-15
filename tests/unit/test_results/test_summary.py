"""The Summary of a solved Calisto, value by value against RocketPy.

Each value is checked against the RocketPy attribute, or the curve at the
event's time, that ``rocketpy/prints/flight_prints.py`` prints it from.
"""

import math

import numpy as np
import pytest

from engine.results.outputs import list_outputs
from engine.results.summary import CaseSummary, EventState, summarize


@pytest.fixture(scope="module")
def summary(flight):
    return summarize(flight)


def _event(summary, key):
    return next(event for event in summary.events if event.key == key)


def _close(value, expected):
    return value == pytest.approx(float(expected), rel=1e-9, abs=1e-9)


# Each quantity of an event, and the curve of Flight it is read from
CURVES = {
    "altitude_asl": "z",
    "height_agl": "altitude",
    "x": "x",
    "y": "y",
    "speed": "speed",
    "free_stream_speed": "free_stream_speed",
    "vertical_velocity": "vz",
    "mach_number": "mach_number",
    "acceleration": "acceleration",
    "angle_of_attack": "angle_of_attack",
    "stability_margin": "stability_margin",
    "reynolds_number": "reynolds_number",
    "dynamic_pressure": "dynamic_pressure",
    "kinetic_energy": "kinetic_energy",
    "drift": "drift",
    "bearing": "bearing",
    "latitude": "latitude",
    "longitude": "longitude",
}


def _untyped(schema, path="$"):
    """Positions of ``schema`` that accept anything, as the OpenAPI typing
    gate finds them."""
    found = []
    if isinstance(schema, dict):
        keys = {"type", "$ref", "anyOf", "oneOf", "allOf", "enum", "const"}
        for name, sub in schema.get("properties", {}).items():
            if isinstance(sub, dict) and not keys & sub.keys():
                found.append(f"{path}.{name}")
        for key, sub in schema.items():
            if isinstance(sub, (dict, list)):
                found += _untyped(sub, f"{path}.{key}")
    elif isinstance(schema, list):
        for index, sub in enumerate(schema):
            found += _untyped(sub, f"{path}[{index}]")
    return found


def test_summary_is_typed_and_serializes(summary):
    assert isinstance(summary, CaseSummary)
    assert _untyped(CaseSummary.model_json_schema()) == []
    again = CaseSummary.model_validate_json(summary.model_dump_json())
    assert again == summary


def test_events_in_time_order(summary):
    keys = [event.key for event in summary.events]
    assert keys == [
        "rail_departure",
        "burnout",
        "apogee",
        "parachute:Drogue",
        "parachute:Main",
        "impact",
    ]
    times = [event.time for event in summary.events]
    assert times == sorted(times)


def test_events_have_the_same_fields(summary):
    fields = set(EventState.model_fields)
    for event in summary.events:
        # Every event carries every quantity, a null one included
        assert set(event.model_dump()) == fields
    # The quantities are required in the schema, so the app always gets them
    required = set(EventState.model_json_schema()["required"])
    assert required == fields


def test_event_times(summary, flight):
    assert _close(
        _event(summary, "rail_departure").time, flight.out_of_rail_time
    )
    assert _close(
        _event(summary, "burnout").time, flight.rocket.motor.burn_out_time
    )
    assert _close(_event(summary, "apogee").time, flight.apogee_time)
    assert _close(_event(summary, "impact").time, flight.t_final)
    for ejected, parachute in flight.parachute_events:
        opened = _event(summary, f"parachute:{parachute.name}")
        assert _close(opened.time, ejected + parachute.lag)
        assert opened.name == f"{parachute.name} fully open"


def test_values_rocketpy_keeps_for_an_event(summary, flight):
    rail = _event(summary, "rail_departure")
    assert _close(rail.speed, flight.out_of_rail_velocity)
    assert _close(rail.stability_margin, flight.out_of_rail_stability_margin)

    apogee = _event(summary, "apogee")
    assert _close(apogee.altitude_asl, flight.apogee)
    assert _close(apogee.x, flight.apogee_x)
    assert _close(apogee.y, flight.apogee_y)
    assert _close(apogee.free_stream_speed, flight.apogee_freestream_speed)
    assert 1000 < apogee.height_agl < apogee.altitude_asl

    impact = _event(summary, "impact")
    assert _close(impact.altitude_asl, flight.z_impact)
    assert _close(impact.x, flight.x_impact)
    assert _close(impact.y, flight.y_impact)
    assert _close(impact.vertical_velocity, flight.impact_velocity)


def test_every_other_value_is_the_curve_at_the_event(summary, flight):
    kept = {
        "rail_departure": {"speed", "stability_margin"},
        "apogee": {"altitude_asl", "x", "y", "free_stream_speed"},
        "impact": {"altitude_asl", "x", "y", "vertical_velocity"},
    }
    for event in summary.events:
        for quantity, curve in CURVES.items():
            value = getattr(event, quantity)
            if quantity in kept.get(event.key, ()) or value is None:
                continue
            expected = getattr(flight, curve)(event.time)
            assert _close(value, expected), (event.key, quantity)
        if event.thrust_to_weight is not None:
            expected = flight.rocket.thrust_to_weight(event.time)
            assert _close(event.thrust_to_weight, expected)


def test_none_where_it_does_not_apply(summary, flight):
    burn_out = flight.rocket.motor.burn_out_time
    for event in summary.events:
        after_apogee = event.time > flight.apogee_time
        assert (event.angle_of_attack is None) == after_apogee, event.key
        assert (event.stability_margin is None) == after_apogee, event.key
        burnt_out = event.time >= burn_out
        assert (event.thrust_to_weight is None) == burnt_out, event.key
        # Everything else is known at every event of a simulated flight
        for quantity in set(CURVES) - {"angle_of_attack", "stability_margin"}:
            assert getattr(event, quantity) is not None, (event.key, quantity)
    rail = _event(summary, "rail_departure")
    assert rail.thrust_to_weight > 1


@pytest.mark.parametrize(
    "key, value, time",
    [
        ("speed", "max_speed", "max_speed_time"),
        ("mach_number", "max_mach_number", "max_mach_number_time"),
        (
            "reynolds_number",
            "max_reynolds_number",
            "max_reynolds_number_time",
        ),
        (
            "dynamic_pressure",
            "max_dynamic_pressure",
            "max_dynamic_pressure_time",
        ),
        (
            "total_pressure",
            "max_total_pressure",
            "max_total_pressure_time",
        ),
        ("acceleration", "max_acceleration", "max_acceleration_time"),
        (
            "acceleration_power_on",
            "max_acceleration_power_on",
            "max_acceleration_power_on_time",
        ),
        (
            "acceleration_power_off",
            "max_acceleration_power_off",
            "max_acceleration_power_off_time",
        ),
    ],
)
def test_maxima(summary, flight, key, value, time):
    extreme = next(m for m in summary.maxima if m.key == key)
    assert _close(extreme.value, getattr(flight, value))
    assert _close(extreme.time, getattr(flight, time))
    assert extreme.label.startswith("Maximum")


@pytest.mark.parametrize(
    "key",
    [
        "aerodynamic_normal_force",
        "aerodynamic_axial_force",
        "aerodynamic_lift",
        "aerodynamic_drag",
    ],
)
def test_largest_aerodynamic_forces(summary, flight, key):
    # As flight_prints.py: the largest sample of the curve
    curve = getattr(flight, key)
    index = int(np.argmax(curve[:, 1]))
    extreme = next(m for m in summary.maxima if m.key == key)
    assert _close(extreme.value, curve[index, 1])
    assert _close(extreme.time, curve[index, 0])
    assert extreme.unit == "N"


def test_maxima_keys_are_unique(summary):
    keys = [m.key for m in summary.maxima]
    assert len(keys) == len(set(keys)) == 12


def test_stability_gives_a_caliber_as_a_share_of_the_length(summary, flight):
    # The factor of RocketPy's own prints and plots: the diameter over the
    # rocket's length, in percent.
    rocket = flight.rocket
    assert rocket.length
    assert summary.stability.percent_of_length_per_caliber == pytest.approx(
        2 * rocket.radius / rocket.length * 100
    )


def test_stability_says_whether_the_rocket_is_axisymmetric(summary, flight):
    assert summary.stability.axisymmetric is flight.rocket.is_axisymmetric


@pytest.mark.parametrize("plane, suffix", [("pitch", ""), ("yaw", "_yaw")])
def test_stability_margins(summary, flight, plane, suffix):
    margins = getattr(summary.stability, plane)
    expected = {
        "ignition": "initial_stability_margin",
        "rail_departure": "out_of_rail_stability_margin",
        "lowest": "min_stability_margin",
        "highest": "max_stability_margin",
    }
    for field, attribute in expected.items():
        assert _close(
            getattr(margins, field), getattr(flight, attribute + suffix)
        )
    assert _close(
        margins.lowest_time,
        getattr(flight, f"min_stability_margin{suffix}_time"),
    )
    assert _close(
        margins.highest_time,
        getattr(flight, f"max_stability_margin{suffix}_time"),
    )


def test_pitch_oscillation(summary, flight):
    stability = summary.stability
    moments = [
        (
            stability.pitch_oscillation_at_rail_departure,
            flight.out_of_rail_time,
        ),
        (
            stability.pitch_oscillation_at_max_dynamic_pressure,
            flight.max_dynamic_pressure_time,
        ),
    ]
    for oscillation, time in moments:
        assert _close(oscillation.time, time)
        # RocketPy gives rad/s; the Summary, as flight_prints.py, Hz
        frequency = flight.pitch_natural_frequency.get_value_opt(time)
        assert _close(oscillation.natural_frequency, frequency / (2 * math.pi))
        ratio = flight.pitch_damping_ratio.get_value_opt(time)
        assert _close(oscillation.damping_ratio, ratio)
        assert oscillation.natural_frequency > 0


def test_rail(summary, flight):
    rail = summary.rail
    for name in (
        "effective_1rl",
        "effective_2rl",
        "frontal_surface_wind",
        "lateral_surface_wind",
        "max_rail_button1_normal_force",
        "max_rail_button1_shear_force",
        "max_rail_button2_normal_force",
        "max_rail_button2_shear_force",
        "max_rail_button1_bending_moment",
        "max_rail_button2_bending_moment",
    ):
        value = getattr(rail, name)
        assert value is not None, name
        assert _close(value, getattr(flight, name)), name


def test_parachutes(summary, flight):
    assert [p.name for p in summary.parachutes] == ["Drogue", "Main"]
    for parachute, (ejected, rocketpy_parachute) in zip(
        summary.parachutes, flight.parachute_events
    ):
        opened = ejected + rocketpy_parachute.lag
        assert parachute.key == f"parachute:{rocketpy_parachute.name}"
        assert _close(parachute.ejection_time, ejected)
        assert _close(parachute.open_time, opened)
        assert _close(
            parachute.free_stream_speed, flight.free_stream_speed(opened)
        )
        assert _close(parachute.altitude_asl, flight.z(opened))
        assert _close(parachute.height_agl, flight.altitude(opened))
    # The main opens near 800 m above the launch site, after the drogue
    drogue, main = summary.parachutes
    assert drogue.open_time < main.ejection_time
    assert 700 < main.height_agl < 800


def test_solver_counts(summary, flight):
    steps = len(flight.time_steps)
    evaluations = sum(flight.function_evaluations_per_time_step)
    assert summary.solver.time_steps == steps
    assert summary.solver.function_evaluations == evaluations
    assert _close(summary.solver.evaluations_per_step, evaluations / steps)


def test_no_activity_without_control(summary):
    assert summary.activity.controllers == []
    assert summary.activity.sensors == []
    assert summary.activity.events == []


def test_a_flight_ended_at_apogee_without_rail_buttons(
    build_calisto, fly_calisto
):
    flight = fly_calisto(
        *build_calisto(rail_buttons=False), terminate_on_apogee=True
    )
    summary = summarize(flight)
    # No parachute opened and the rocket did not land
    keys = [event.key for event in summary.events]
    assert keys == ["rail_departure", "burnout", "apogee"]
    assert summary.parachutes == []
    # The rail is still described, its button loads are not
    rail = summary.rail
    assert _close(rail.effective_1rl, flight.effective_1rl)
    assert rail.max_rail_button1_normal_force is None
    assert rail.max_rail_button1_bending_moment is None
    groups = {output.group for output in list_outputs(flight)}
    assert "Rail buttons" not in groups
