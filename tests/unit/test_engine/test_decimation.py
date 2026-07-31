"""Unit tests for LTTB curve decimation."""

import numpy as np
import pytest

from engine.decimation import lttb, lttb_indices


def test_returns_input_when_budget_exceeds_length():
    x = [0, 1, 2, 3]
    y = [0, 1, 4, 9]
    xo, yo = lttb(x, y, 10)
    assert xo == [0, 1, 2, 3]
    assert yo == [0, 1, 4, 9]


def test_output_length_matches_budget():
    x = np.linspace(0, 10, 1000)
    y = np.sin(x)
    xo, yo = lttb(x, y, 50)
    assert len(xo) == 50
    assert len(yo) == 50


def test_endpoints_are_preserved():
    x = np.linspace(0, 5, 500)
    y = np.cos(x) * x
    xo, yo = lttb(x, y, 25)
    assert xo[0] == pytest.approx(x[0])
    assert xo[-1] == pytest.approx(x[-1])
    assert yo[0] == pytest.approx(y[0])
    assert yo[-1] == pytest.approx(y[-1])


def test_tiny_budgets():
    x = [0, 1, 2, 3, 4]
    y = [0, 2, 4, 6, 8]
    assert lttb(x, y, 1) == ([0], [0])
    assert lttb(x, y, 2) == ([0, 4], [0, 8])


def test_indices_are_sorted_unique_and_span_full_range():
    x = np.linspace(0, 20, 800)
    y = np.sin(x) + 0.1 * x
    idx = lttb_indices(x, y, 40)
    assert idx[0] == 0
    assert idx[-1] == 799
    assert idx == sorted(idx)
    assert len(set(idx)) == len(idx)


def test_preserves_a_sharp_peak():
    # A flat line with one tall spike; decimation must keep the spike.
    x = np.arange(0, 1000, dtype=float)
    y = np.zeros(1000)
    y[500] = 100.0
    _, yo = lttb(x, y, 20)
    assert max(yo) == pytest.approx(100.0)


def test_empty_input():
    assert lttb([], [], 10) == ([], [])


def test_mismatched_lengths_raise():
    with pytest.raises(ValueError):
        lttb([0, 1, 2], [0, 1], 2)
