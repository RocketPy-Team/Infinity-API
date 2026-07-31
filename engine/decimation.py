"""Curve decimation for plot transport.

Curves are reduced *in the engine* before crossing the wire (ARCHITECTURE.md
sec.4) so the frontend never receives megapoint arrays. The default algorithm
is Largest-Triangle-Three-Buckets (LTTB), which preserves the visual shape
(peaks, troughs, slopes) of a time series far better than naive stride
sampling at the same point budget.

Tooltips must still read *true* values from the engine, not from these
decimated points (DESIGN.md sec.4.5).
"""

from __future__ import annotations

import numpy as np


def lttb_indices(x, y, n_out: int) -> list[int]:
    """Indices selected by Largest-Triangle-Three-Buckets.

    Returned indices always include the first and last sample. Selecting on
    indices (rather than values) lets several aligned series — e.g. the x/y/z
    of a 3-D trajectory — be sampled at the *same* points.
    """
    x_arr = np.asarray(x, dtype=float)
    y_arr = np.asarray(y, dtype=float)
    n = x_arr.shape[0]

    if n != y_arr.shape[0]:
        raise ValueError("x and y must have the same length")
    if n == 0:
        return []
    if n_out >= n:
        return list(range(n))
    if n_out <= 0:
        return []
    if n_out == 1:
        return [0]
    if n_out == 2:
        return [0, n - 1]

    indices = [0]
    every = (n - 2) / (n_out - 2)
    a = 0

    for i in range(n_out - 2):
        avg_start = int(np.floor((i + 1) * every)) + 1
        avg_end = min(int(np.floor((i + 2) * every)) + 1, n)
        avg_x = x_arr[avg_start:avg_end].mean()
        avg_y = y_arr[avg_start:avg_end].mean()

        range_start = int(np.floor(i * every)) + 1
        range_end = int(np.floor((i + 1) * every)) + 1
        cand_x = x_arr[range_start:range_end]
        cand_y = y_arr[range_start:range_end]

        ax, ay = x_arr[a], y_arr[a]
        areas = np.abs(
            (ax - avg_x) * (cand_y - ay) - (ax - cand_x) * (avg_y - ay)
        )
        chosen = range_start + int(np.argmax(areas))
        indices.append(chosen)
        a = chosen

    indices.append(n - 1)
    return indices


def lttb(x, y, n_out: int) -> tuple[list[float], list[float]]:
    """Largest-Triangle-Three-Buckets downsampling.

    Args:
        x: 1-D, monotonically increasing sample positions (e.g. time).
        y: 1-D sample values, same length as ``x``.
        n_out: target number of output points.

    Returns:
        ``(x_out, y_out)`` python float lists of length ``min(n_out, len(x))``.
        The first and last points are always preserved. If ``n_out >= len(x)``
        or ``n_out < 3`` the input is returned unchanged (or reduced to its
        endpoints when ``n_out`` is 1 or 2).
    """
    x_arr = np.asarray(x, dtype=float)
    y_arr = np.asarray(y, dtype=float)
    idx = lttb_indices(x_arr, y_arr, n_out)
    return x_arr[idx].tolist(), y_arr[idx].tolist()
