"""The atmosphere the Environment page draws, against RocketPy's own
``Environment``."""

import numpy as np
import pytest
from rocketpy import Environment

from engine.builders.environment import build_environment
from engine.results.environment import (
    environment_profile,
    pad_conditions,
    sample_profile,
    wind_levels,
)
from engine.specs.environment import EnvironmentSpec

SPACEPORT = {"latitude": 32.99, "longitude": -106.97, "elevation": 1400.0}


def _spec(**changes) -> EnvironmentSpec:
    return EnvironmentSpec.model_validate({**SPACEPORT, **changes})


def test_the_standard_atmosphere_agrees_with_rocketpy():
    profile = environment_profile(_spec(), points=5)
    assert profile.problems == []
    assert profile.heights == pytest.approx(np.linspace(1400, 80000, 5))

    rocketpy = Environment(**SPACEPORT)
    for i, height in enumerate(profile.heights):
        assert profile.pressure[i] == pytest.approx(rocketpy.pressure(height))
        assert profile.temperature[i] == pytest.approx(
            rocketpy.temperature(height)
        )
        assert profile.density[i] == pytest.approx(rocketpy.density(height))
        assert profile.speed_of_sound[i] == pytest.approx(
            rocketpy.speed_of_sound(height)
        )
        assert profile.dynamic_viscosity[i] == pytest.approx(
            rocketpy.dynamic_viscosity(height)
        )
    # No wind, so no direction
    assert profile.wind_speed == [0.0] * 5
    assert profile.wind_direction == [None] * 5
    assert profile.levels == []


def test_the_pad_is_the_site_with_its_gravity():
    profile = environment_profile(_spec(), points=3)
    rocketpy = Environment(**SPACEPORT)
    pad = profile.pad
    assert pad.height == 1400
    assert pad.pressure == pytest.approx(rocketpy.pressure(1400))
    assert pad.pressure == pytest.approx(85596.7, abs=1)
    assert pad.temperature == pytest.approx(rocketpy.temperature(1400))
    assert pad.gravity == pytest.approx(rocketpy.gravity(1400))
    assert profile.gravity == pad.gravity
    assert pad.pressure == profile.pressure[0]


def test_a_custom_wind_table_with_a_gust():
    spec = _spec(
        max_expected_height=10000,
        atmosphere={
            "kind": "custom",
            "wind_u": [[0, 3], [1400, 0], [5000, 10], [20000, 10]],
            "wind_v": 0,
        },
        wind_gust={"wind_gust_x": 0, "wind_gust_y": 5},
    )
    environment = build_environment(spec)
    sampled = sample_profile(environment, [1400, 5000])

    # At the pad: the gust alone, blowing north, so from the south
    assert sampled["wind_u"] == [0.0, 10.0]
    assert sampled["wind_v"] == [5.0, 5.0]
    assert sampled["wind_speed"] == pytest.approx([5.0, 125**0.5])
    direction = np.degrees(np.arctan2(10, 5)) + 180
    assert sampled["wind_direction"] == pytest.approx([180.0, direction])
    # The speed is RocketPy's, which counts the gust
    assert sampled["wind_speed"][1] == pytest.approx(
        environment.wind_speed(5000)
    )
    # And the direction is where RocketPy's heading points from
    assert sampled["wind_direction"][1] == pytest.approx(
        (environment.wind_heading(5000) - 180) % 360
    )

    # Markers at the rows of the table, within what is drawn
    assert wind_levels(environment, 1400, 10000) == [1400.0, 5000.0]
    assert environment_profile(spec, points=4).levels == [1400.0, 5000.0]


def test_a_wind_from_the_west_blows_from_270():
    spec = _spec(atmosphere={"kind": "custom", "wind_u": 4, "wind_v": 0})
    pad = pad_conditions(build_environment(spec))
    assert (pad.wind_speed, pad.wind_direction) == (4.0, 270.0)


def test_an_atmosphere_not_fetched_has_a_problem_and_gravity():
    profile = environment_profile(
        _spec(atmosphere={"kind": "forecast", "model": "GFS"})
    )
    (found,) = profile.problems
    assert (found.stage, found.field) == ("environment", "atmosphere")
    assert "has not been fetched" in found.message
    assert profile.heights == profile.pressure == []
    assert profile.pad is None
    assert profile.gravity == pytest.approx(
        Environment(**SPACEPORT).gravity(1400)
    )


def test_gravity_given_by_the_user_is_the_one_at_the_pad():
    profile = environment_profile(
        _spec(
            gravity=9.7,
            atmosphere={"kind": "sounding", "url": "https://x.uwyo.edu"},
        )
    )
    assert profile.problems and profile.gravity == pytest.approx(9.7)


def test_a_gravity_that_cannot_be_built_gives_none():
    profile = environment_profile(_spec(gravity=[[0, 9.8]]))
    (found,) = profile.problems
    assert found.field == "gravity"
    assert profile.gravity is None
