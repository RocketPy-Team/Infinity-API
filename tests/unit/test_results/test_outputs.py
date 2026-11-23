"""Every output of a solved Calisto: listed, named, grouped and fetchable."""

from typing import get_args

import numpy as np
import pytest
from rocketpy import Flight
from rocketpy.mathutils.function import Function

from engine.exceptions import EngineValidationError
from engine.results.outputs import (
    FLIGHT_OUTPUTS,
    OutputGroup,
    OutputInfo,
    get_output,
    list_outputs,
)
from engine.views.summary import Curve


@pytest.fixture(scope="module")
def outputs(flight):
    return list_outputs(flight)


def _curves_of_flight():
    """The curves of ``Flight``, its ``@funcify_method`` properties, as this
    RocketPy defines them."""
    return [
        name
        for cls in Flight.__mro__
        for name, member in vars(cls).items()
        if type(member).__name__ == "funcify_method_decorator"
    ]


def test_at_least_90_time_curves(outputs):
    time_curves = [o for o in outputs if o.x_label == "Time (s)"]
    assert len(time_curves) >= 90


def test_every_curve_of_flight_is_listed(outputs, flight):
    listed = {o.name: o for o in outputs}
    names = _curves_of_flight()
    assert len(names) >= 90
    for name in names:
        function = getattr(flight, name)
        assert name in listed, name
        # Against time or frequency, as RocketPy labels its axis
        assert listed[name].x_label == function.__inputs__[0], name


def test_four_frequency_responses(outputs):
    frequency = [o for o in outputs if o.group == "Frequency response"]
    assert {o.name for o in frequency} == {
        "attitude_frequency_response",
        "omega1_frequency_response",
        "omega2_frequency_response",
        "omega3_frequency_response",
    }
    assert all(o.x_label == "Frequency (Hz)" for o in frequency)


def test_names_unique_and_groups_allowed(outputs):
    names = [o.name for o in outputs]
    assert len(names) == len(set(names))
    allowed = set(get_args(OutputGroup))
    assert {o.group for o in outputs} <= allowed
    # Without control, every group but Control has something in it
    assert {o.group for o in outputs} == allowed - {"Control"}


def test_labels_are_plain_words(outputs):
    for output in outputs:
        assert isinstance(output, OutputInfo)
        assert output.label and output.label[0].isupper(), output.name
        assert "_" not in output.label, output.name


def test_every_output_is_fetchable(outputs, flight):
    for output in outputs:
        curve = get_output(flight, output.name, max_points=200)
        assert isinstance(curve, Curve)
        assert curve.name == output.name
        assert curve.n_points == len(curve.x) == len(curve.y) <= 200
        assert curve.n_points > 0
        assert curve.x_label == output.x_label
        assert curve.y_label.startswith(output.label)
        assert np.all(np.diff(curve.x) > 0), output.name


def test_a_curve_is_rocketpy_s_samples_decimated(flight):
    curve = get_output(flight, "z", max_points=100)
    assert curve.decimated
    assert curve.source_points == len(flight.z.x_array)
    assert curve.y_label == "Altitude above sea level (m)"
    # The first and last samples are kept; every point is one of RocketPy's
    assert curve.x[0] == flight.z.x_array[0]
    assert curve.x[-1] == flight.z.x_array[-1]
    for t, z in zip(curve.x, curve.y):
        assert z == pytest.approx(flight.z(t))
    assert max(curve.y) == pytest.approx(flight.apogee, abs=1)


def test_rail_button_curves(outputs, flight):
    rail = {o.name for o in outputs if o.group == "Rail buttons"}
    assert rail == {
        "rail_button1_normal_force",
        "rail_button1_shear_force",
        "rail_button2_normal_force",
        "rail_button2_shear_force",
        "rail_button1_bending_moment",
        "rail_button2_bending_moment",
    }
    curve = get_output(flight, "rail_button1_normal_force")
    assert curve.x[-1] == pytest.approx(flight.out_of_rail_time)


def test_outputs_the_engine_adds(flight):
    total_mass = get_output(flight, "total_mass", max_points=10_000)
    assert total_mass.x[0] == pytest.approx(flight.time[0])
    assert total_mass.x[-1] == pytest.approx(flight.t_final)
    for t, mass in zip(total_mass.x, total_mass.y):
        assert mass == pytest.approx(flight.rocket.total_mass(t))

    temperature = get_output(flight, "air_temperature", max_points=10_000)
    for t, value in zip(temperature.x, temperature.y):
        expected = flight.env.temperature(flight.z(t))
        assert value == pytest.approx(expected)

    thrust = get_output(flight, "thrust", max_points=10_000)
    assert max(thrust.y) == pytest.approx(2200.0)
    assert thrust.y[-1] == 0


def test_the_table_names_curves_of_flight(flight):
    for name in FLIGHT_OUTPUTS:
        assert isinstance(getattr(flight, name), Function), name


def test_unknown_output_raises(flight):
    with pytest.raises(EngineValidationError):
        get_output(flight, "not_an_output")
