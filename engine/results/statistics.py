"""The numbers a Monte Carlo study shows of its flights: statistics of each
result, ellipses of points on the ground, and the sensitivity of each
result to the varied parameters.

They are RocketPy's own: the statistics of ``MonteCarlo.processed_results``
and ``MonteCarlo.estimate_confidence_interval``, the ellipses of
``rocketpy.tools.calculate_confidence_ellipse``, and the model of
``rocketpy.sensitivity.SensitivityModel``. They are worked out here from
plain lists, so that a result is the same however its flights were flown.
RocketPy's ``SensitivityModel`` fits its line with ``statsmodels``, which
the engine does not install: the same fit is made with numpy.
"""

from __future__ import annotations

import math
from typing import Optional, Sequence

import numpy as np

# Resamples of the bootstrap of a mean, as RocketPy's default.
RESAMPLES = 1000


def finite(values: Sequence) -> np.ndarray:
    """The numbers of ``values`` that are finite, as floats."""
    kept = []
    for value in values:
        if isinstance(value, bool) or value is None:
            continue
        try:
            number = float(value)
        except (TypeError, ValueError):
            continue
        if math.isfinite(number):
            kept.append(number)
    return np.asarray(kept, dtype=float)


def _float(value) -> Optional[float]:
    number = float(value)
    return number if math.isfinite(number) else None


def mean_interval(
    values: np.ndarray, confidence: float, seed: Optional[int]
) -> tuple[Optional[float], Optional[float]]:
    """The confidence interval of the mean of ``values``, as RocketPy's
    ``estimate_confidence_interval``: a percentile bootstrap. None for fewer
    than two values; the one value for values all the same."""
    if values.size < 2:
        return None, None
    if np.all(values == values[0]):
        return float(values[0]), float(values[0])
    from scipy.stats import bootstrap

    interval = bootstrap(
        (values,),
        np.mean,
        confidence_level=confidence,
        n_resamples=RESAMPLES,
        random_state=seed,
        method="percentile",
    ).confidence_interval
    return _float(interval.low), _float(interval.high)


def describe(
    values: Sequence, *, confidence: float = 0.95, seed: Optional[int] = None
) -> dict:
    """The statistics of a result over its flights. Mean, median, standard
    deviation (of the flights: ``np.std``) and the 2.5th and 97.5th
    percentiles as RocketPy's ``processed_results``; quartiles, lowest and
    highest; the confidence interval of the mean."""
    numbers = finite(values)
    described = {
        "flights": int(numbers.size),
        "mean": None,
        "median": None,
        "std": None,
        "low_95": None,
        "high_95": None,
        "q1": None,
        "q3": None,
        "lowest": None,
        "highest": None,
        "mean_low": None,
        "mean_high": None,
    }
    if numbers.size == 0:
        return described
    low_95, q1, q3, high_95 = np.quantile(numbers, [0.025, 0.25, 0.75, 0.975])
    mean_low, mean_high = mean_interval(numbers, confidence, seed)
    described.update(
        mean=_float(np.mean(numbers)),
        median=_float(np.median(numbers)),
        std=_float(np.std(numbers)),
        low_95=_float(low_95),
        high_95=_float(high_95),
        q1=_float(q1),
        q3=_float(q3),
        lowest=_float(np.min(numbers)),
        highest=_float(np.max(numbers)),
        mean_low=mean_low,
        mean_high=mean_high,
    )
    return described


def ellipses(east: Sequence[float], north: Sequence[float]) -> list[dict]:
    """The 1, 2 and 3 sigma ellipses of points, as RocketPy draws them:
    centered on the mean, with semi-axes of ``sigma`` times the square root
    of each eigenvalue of the points' covariance, and the angle of the
    semi-major axis in degrees counterclockwise from east. None for fewer
    than three points."""
    from rocketpy.tools import calculate_confidence_ellipse

    x, y = np.asarray(east, dtype=float), np.asarray(north, dtype=float)
    if x.size < 3:
        return []
    covariance = np.cov(x, y)
    if not np.all(np.isfinite(covariance)):
        return []
    drawn = []
    for sigma in (1, 2, 3):
        theta, width, height = calculate_confidence_ellipse(x, y, n_std=sigma)
        # RocketPy's width lies along the first eigenvector, at ``theta``;
        # the semi-major axis is the longer of the two.
        semi_width, semi_height = float(width) / 2, float(height) / 2
        angle = float(theta)
        if semi_height > semi_width:
            semi_width, semi_height = semi_height, semi_width
            angle += 90.0
        angle = (angle + 90.0) % 180.0 - 90.0
        drawn.append(
            {
                "sigma": sigma,
                "center_east": float(np.mean(x)),
                "center_north": float(np.mean(y)),
                "semi_major": semi_width,
                "semi_minor": semi_height,
                "angle": angle,
            }
        )
    return drawn


def sensitivity(
    parameters: dict[str, Sequence[float]], target: Sequence[float]
) -> dict:
    """RocketPy's ``SensitivityModel`` of ``target`` on ``parameters``.

    An ordinary least squares line with a constant, on the parameters taken
    from their mean, as RocketPy fits it; each parameter's share of the
    variance is ``(beta * sd) ** 2 / var``, where ``var`` is the model's
    variance of the target: the residual variance of the fit plus every
    parameter's ``(beta * sd) ** 2``. The share left, ``residual / var``, is
    RocketPy's linear approximation error. ``effect`` is ``beta * sd``: how
    far one standard deviation of the parameter moves the target.

    Returns ``{"parameters": [{varied, share, effect}], "unexplained",
    "mean", "std", "note"}``; a note and no parameters when there are too
    few flights to fit the line.
    """
    names = list(parameters)
    y = np.asarray(target, dtype=float)
    x = np.column_stack(
        [np.asarray(parameters[name], dtype=float) for name in names]
    )
    flights, count = x.shape
    empty = {
        "parameters": [],
        "unexplained": None,
        "mean": None,
        "std": None,
        "note": None,
    }
    if flights <= count + 1:
        return {
            **empty,
            "note": (
                f"{flights} flights cannot fit a line on {count} parameters: "
                f"it needs at least {count + 2}."
            ),
        }
    # As SensitivityModel: the nominal value of each parameter is its mean,
    # and its standard deviation is that of the flights.
    # The target too is taken from its mean.
    sd = np.std(x, axis=0)
    centered = x - np.mean(x, axis=0)
    design = np.column_stack([np.ones(flights), centered])
    mean = float(np.mean(y))
    beta, *_ = np.linalg.lstsq(design, y - mean, rcond=None)
    residuals = y - mean - design @ beta
    # statsmodels' ``scale``: the residual variance over the degrees of
    # freedom left.
    scale = float(residuals @ residuals) / (flights - count - 1)
    effects = beta[1:] * sd
    variance = scale + float(np.sum(effects**2))
    if variance <= 0:
        return {
            **empty,
            "mean": mean,
            "std": 0.0,
            "note": "The result did not vary.",
        }
    return {
        "parameters": [
            {
                "varied": name,
                "share": float(effect**2 / variance),
                "effect": float(effect),
            }
            for name, effect in zip(names, effects)
        ],
        "unexplained": float(scale / variance),
        "mean": mean,
        "std": float(math.sqrt(variance)),
        "note": None,
    }
