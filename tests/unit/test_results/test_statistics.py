"""The numbers a Monte Carlo study shows, worked out on made-up numbers."""

import math

import numpy as np
import pytest

from engine.results.statistics import describe, ellipses, sensitivity


def test_describe_gives_rocketpys_statistics_and_the_quartiles():
    values = [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0, 10.0]
    found = describe(values, seed=3)
    assert found["flights"] == 10
    assert found["mean"] == pytest.approx(5.5)
    assert found["median"] == pytest.approx(5.5)
    # The deviation of the flights, as RocketPy's np.std: not of a sample.
    assert found["std"] == pytest.approx(np.std(values))
    assert found["low_95"] == pytest.approx(np.quantile(values, 0.025))
    assert found["high_95"] == pytest.approx(np.quantile(values, 0.975))
    assert found["q1"] == pytest.approx(3.25)
    assert found["q3"] == pytest.approx(7.75)
    assert (found["lowest"], found["highest"]) == (1.0, 10.0)
    assert found["mean_low"] < 5.5 < found["mean_high"]


def test_the_interval_of_the_mean_is_the_same_with_the_same_seed():
    values = list(np.random.default_rng(0).normal(10, 2, 50))
    first = describe(values, seed=11)
    again = describe(values, seed=11)
    assert (first["mean_low"], first["mean_high"]) == (
        again["mean_low"],
        again["mean_high"],
    )
    narrower = describe(values, confidence=0.5, seed=11)
    assert (
        narrower["mean_high"] - narrower["mean_low"]
        < first["mean_high"] - first["mean_low"]
    )


def test_describe_counts_only_numbers():
    found = describe([None, float("nan"), 2.0, "x", 4.0])
    assert found["flights"] == 2
    assert found["mean"] == pytest.approx(3.0)
    nothing = describe([None])
    assert nothing["flights"] == 0
    assert nothing["mean"] is None and nothing["mean_low"] is None


def test_one_flight_has_no_interval_of_its_mean():
    found = describe([7.0])
    assert found["mean"] == 7.0
    assert found["mean_low"] is None and found["mean_high"] is None


def test_ellipses_of_points_along_the_east():
    """Points spread twice as far east as north: the semi-major axis lies
    along the east, sigma times the deviation."""
    rng = np.random.default_rng(1)
    east = rng.normal(100, 2, 4000)
    north = rng.normal(-50, 1, 4000)
    one, two, three = ellipses(east, north)
    assert [one["sigma"], two["sigma"], three["sigma"]] == [1, 2, 3]
    assert one["center_east"] == pytest.approx(100, abs=0.2)
    assert one["center_north"] == pytest.approx(-50, abs=0.1)
    assert one["semi_major"] == pytest.approx(2, rel=0.05)
    assert one["semi_minor"] == pytest.approx(1, rel=0.05)
    assert three["semi_major"] == pytest.approx(3 * one["semi_major"])
    assert abs(one["angle"]) < 3


def test_the_angle_is_counterclockwise_from_east():
    """Points along the line north = east: the semi-major axis at 45°."""
    rng = np.random.default_rng(2)
    along = rng.normal(0, 3, 4000)
    across = rng.normal(0, 0.5, 4000)
    east = (along - across) / math.sqrt(2)
    north = (along + across) / math.sqrt(2)
    (one, *_) = ellipses(east, north)
    assert one["angle"] == pytest.approx(45, abs=2)
    assert one["semi_major"] == pytest.approx(3, rel=0.05)
    (turned, *_) = ellipses(east, -north)
    assert turned["angle"] == pytest.approx(-45, abs=2)


def test_fewer_than_three_points_have_no_ellipse():
    assert ellipses([1.0, 2.0], [3.0, 4.0]) == []


def test_sensitivity_of_a_straight_line():
    """y = 3 a - 2 b + noise: each parameter's share is its (beta sd)² over
    the variance, as RocketPy's SensitivityModel gives it."""
    rng = np.random.default_rng(4)
    a = rng.normal(10, 1.0, 500)
    b = rng.normal(5, 2.0, 500)
    noise = rng.normal(0, 0.1, 500)
    y = 3 * a - 2 * b + noise
    model = sensitivity({"a": a, "b": b}, y)
    shares = {row["varied"]: row for row in model["parameters"]}
    explained_a = (3 * np.std(a)) ** 2
    explained_b = (2 * np.std(b)) ** 2
    total = explained_a + explained_b + 0.01
    assert shares["a"]["share"] == pytest.approx(explained_a / total, rel=0.02)
    assert shares["b"]["share"] == pytest.approx(explained_b / total, rel=0.02)
    assert shares["a"]["effect"] == pytest.approx(3 * np.std(a), rel=0.01)
    assert shares["b"]["effect"] == pytest.approx(-2 * np.std(b), rel=0.01)
    assert model["unexplained"] == pytest.approx(0.01 / total, rel=0.2)
    assert model["mean"] == pytest.approx(np.mean(y))
    assert model["std"] == pytest.approx(math.sqrt(total), rel=0.02)
    assert model["note"] is None


def test_a_result_no_parameter_explains_is_left_unexplained():
    rng = np.random.default_rng(5)
    model = sensitivity(
        {"a": rng.normal(0, 1, 400)}, rng.normal(0, 1, 400)
    )
    assert model["unexplained"] > 0.95
    assert model["parameters"][0]["share"] < 0.05


def test_too_few_flights_for_a_line():
    model = sensitivity({"a": [1.0, 2.0], "b": [3.0, 1.0]}, [1.0, 2.0])
    assert model["parameters"] == []
    assert "at least 4" in model["note"]
