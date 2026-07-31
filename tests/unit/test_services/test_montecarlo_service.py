"""Unit tests for the pure Monte Carlo dispersion math (no RocketPy)."""

import copy

import numpy as np
import pytest

from engine.services import montecarlo as mc
from tests.unit.flight_spec import MINIMAL_FLIGHT_SPEC

ZERO_CFG = {
    "sigma_inclination": 0.0,
    "sigma_heading": 0.0,
    "sigma_mass_rel": 0.0,
    "sigma_drag_rel": 0.0,
}
WIDE_CFG = {
    "sigma_inclination": 1.0,
    "sigma_heading": 2.0,
    "sigma_mass_rel": 0.02,
    "sigma_drag_rel": 0.05,
}


def test_perturb_zero_sigma_is_identity():
    rng = np.random.default_rng(0)
    spec = copy.deepcopy(MINIMAL_FLIGHT_SPEC)
    pspec, rec = mc.perturb(spec, ZERO_CFG, rng)
    assert pspec["inclination"] == pytest.approx(spec["inclination"])
    assert pspec["heading"] == pytest.approx(spec["heading"])
    assert pspec["rocket"]["mass"] == pytest.approx(spec["rocket"]["mass"])
    assert rec["drag_mult"] == pytest.approx(1.0)


def test_perturb_does_not_mutate_input_and_scales_drag():
    rng = np.random.default_rng(42)
    spec = copy.deepcopy(MINIMAL_FLIGHT_SPEC)
    before = copy.deepcopy(spec)
    pspec, rec = mc.perturb(spec, WIDE_CFG, rng)
    # original untouched
    assert spec == before
    # recorded inputs are all present and finite
    assert set(rec) == set(mc.INPUT_KEYS)
    assert all(np.isfinite(v) for v in rec.values())
    # drag curve got multiplied by the recorded factor
    nominal_y = before["rocket"]["power_off_drag"][0][1]
    assert pspec["rocket"]["power_off_drag"][0][1] == pytest.approx(
        nominal_y * rec["drag_mult"]
    )


def test_stats_of_known_sample():
    stats = mc._stat("apogee", [1.0, 2.0, 3.0, 4.0, 5.0])
    assert stats.mean == pytest.approx(3.0)
    assert stats.min == 1.0 and stats.max == 5.0
    assert stats.p50 == pytest.approx(3.0)
    assert stats.std == pytest.approx(np.std([1, 2, 3, 4, 5], ddof=1))
    assert stats.label == "Apogee" and stats.unit == "m"


def test_landing_ellipse_orientation_and_ring_scaling():
    rng = np.random.default_rng(7)
    # wide in x, narrow in y -> major axis ~horizontal, angle ~0 deg
    x = rng.normal(100.0, 50.0, 400).tolist()
    y = rng.normal(-20.0, 5.0, 400).tolist()
    ell = mc.landing_ellipse(x, y)
    assert ell is not None
    assert ell.center_x == pytest.approx(100.0, abs=8)
    assert ell.center_y == pytest.approx(-20.0, abs=3)
    assert abs(ell.angle_deg) < 10 or abs(abs(ell.angle_deg) - 180) < 10
    r1, r2, r3 = ell.rings
    assert r1.semi_major > r1.semi_minor
    # rings are 1/2/3-sigma: linear scaling
    assert r2.semi_major == pytest.approx(2 * r1.semi_major, rel=1e-6)
    assert r3.semi_major == pytest.approx(3 * r1.semi_major, rel=1e-6)


def test_landing_ellipse_degenerate_returns_none():
    assert mc.landing_ellipse([1.0, 2.0], [1.0, 2.0]) is None
    assert mc.landing_ellipse([], []) is None


def test_sensitivity_signs():
    apo = [1.0, 2.0, 3.0, 4.0, 5.0]
    inputs = {
        "inclination": [1.0, 2.0, 3.0, 4.0, 5.0],  # perfect +corr
        "heading": [5.0, 4.0, 3.0, 2.0, 1.0],  # perfect -corr
        "mass": [2.0, 2.0, 2.0, 2.0, 2.0],  # constant -> 0
        "drag_mult": [1.0, 1.0, 1.0, 1.0, 1.0],
    }
    outputs = {"apogee": apo, "landing_distance": apo}
    sens = {
        (s.parameter, s.target): s.correlation
        for s in mc.sensitivity(inputs, outputs)
    }
    assert sens[("inclination", "apogee")] == pytest.approx(1.0)
    assert sens[("heading", "apogee")] == pytest.approx(-1.0)
    assert sens[("mass", "apogee")] == 0.0


def test_summarize_shapes():
    outputs = {
        "apogee": [100.0, 110.0, 120.0],
        "x_impact": [1.0, 2.0, 3.0],
        "y_impact": [0.5, -0.5, 0.0],
        "landing_distance": [1.1, 2.1, 3.0],
        "max_speed": [200.0, 210.0, 205.0],
        "flight_time": [60.0, 61.0, 62.0],
    }
    inputs = {k: [1.0, 2.0, 3.0] for k in mc.INPUT_KEYS}
    stats, ellipse, sens = mc.summarize(inputs, outputs)
    assert {s.name for s in stats} == set(mc.OUTPUT_KEYS)
    assert ellipse is not None
    # one sensitivity row per (input, target)
    assert len(sens) == len(mc.INPUT_KEYS) * len(mc.SENSITIVITY_TARGETS)
