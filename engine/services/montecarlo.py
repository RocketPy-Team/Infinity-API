"""Monte Carlo dispersion math — pure, RocketPy-free, unit-testable.

Splitting the statistics/ellipse/sensitivity out of the (heavy, stochastic)
simulation loop lets us test the numerics deterministically with synthetic
samples, and keeps the job runner thin. The runner draws perturbations, runs
the flights, and hands the collected input/output sample dicts here.
"""

from __future__ import annotations

import copy
from typing import Optional

import numpy as np

from engine.views.montecarlo import (
    EllipseRing,
    LandingEllipse,
    Sensitivity,
    Stat,
)

# Sampled inputs recorded per iteration (ordered): name -> (label, unit).
INPUT_META: list[tuple[str, str, Optional[str]]] = [
    ("inclination", "Inclination", "deg"),
    ("heading", "Heading", "deg"),
    ("mass", "Dry mass", "kg"),
    ("drag_mult", "Drag factor", None),
]
# Collected outputs per iteration (ordered): name -> (label, unit).
OUTPUT_META: list[tuple[str, str, Optional[str]]] = [
    ("apogee", "Apogee", "m"),
    ("x_impact", "Impact X", "m"),
    ("y_impact", "Impact Y", "m"),
    ("landing_distance", "Landing distance", "m"),
    ("max_speed", "Max speed", "m/s"),
    ("flight_time", "Flight time", "s"),
]

INPUT_KEYS = [k for k, _, _ in INPUT_META]
OUTPUT_KEYS = [k for k, _, _ in OUTPUT_META]
META = {k: (label, unit) for k, label, unit in INPUT_META + OUTPUT_META}

# Which outputs the sensitivity analysis correlates each input against.
SENSITIVITY_TARGETS = ("apogee", "landing_distance")


def perturb(spec: dict, config: dict, rng) -> tuple[dict, dict]:
    """Return ``(perturbed_spec, recorded_inputs)`` for one iteration.

    Draws Gaussian deviations for a curated set of flight parameters and
    applies them to a deep copy of the nominal spec, leaving the original
    untouched. ``recorded_inputs`` are the realized values (used for the
    scatter plots and sensitivity correlation).
    """
    s = copy.deepcopy(spec)

    d_incl = float(rng.normal(0.0, config.get("sigma_inclination", 0.0)))
    d_head = float(rng.normal(0.0, config.get("sigma_heading", 0.0)))
    mass_mult = max(
        0.1, 1.0 + float(rng.normal(0.0, config.get("sigma_mass_rel", 0.0)))
    )
    drag_mult = max(
        0.1, 1.0 + float(rng.normal(0.0, config.get("sigma_drag_rel", 0.0)))
    )

    s["inclination"] = float(s.get("inclination", 90.0)) + d_incl
    s["heading"] = float(s.get("heading", 0.0)) + d_head
    rocket = s["rocket"]
    rocket["mass"] = float(rocket["mass"]) * mass_mult
    for key in ("power_off_drag", "power_on_drag"):
        curve = rocket.get(key)
        if (
            isinstance(curve, list)
            and curve
            and isinstance(curve[0], (list, tuple))
        ):
            rocket[key] = [
                [float(p[0]), float(p[1]) * drag_mult] for p in curve
            ]

    recorded = {
        "inclination": s["inclination"],
        "heading": s["heading"],
        "mass": rocket["mass"],
        "drag_mult": drag_mult,
    }
    return s, recorded


def iteration_record(
    index: int,
    recorded: dict,
    hero: Optional[dict] = None,
    error: Optional[str] = None,
) -> dict:
    """Row-shaped record of one dispersion iteration (JSON-safe dict).

    Pass the complete hero-output dict for a success (``landing_distance`` is
    derived here, the single place that formula lives), or ``error`` for a
    failed draw. Inputs are always recorded — perturbation precedes the
    simulation, so they exist even when the flight blew up.
    """
    rec = {
        "index": index,
        "status": "ok" if error is None else "failed",
        "inputs": {k: float(recorded[k]) for k in INPUT_KEYS if k in recorded},
        "outputs": {},
        "error": error,
    }
    if error is None and hero is not None:
        out = {k: float(v) for k, v in hero.items()}
        out["landing_distance"] = float(
            np.hypot(out["x_impact"], out["y_impact"])
        )
        rec["outputs"] = out
    return rec


def _stat(name: str, values: list[float]) -> Stat:
    a = np.asarray(values, dtype=float)
    label, unit = META.get(name, (name, None))
    return Stat(
        name=name,
        label=label,
        unit=unit,
        mean=float(a.mean()),
        std=float(a.std(ddof=1)) if a.size > 1 else 0.0,
        min=float(a.min()),
        max=float(a.max()),
        p05=float(np.percentile(a, 5)),
        p50=float(np.percentile(a, 50)),
        p95=float(np.percentile(a, 95)),
    )


def landing_ellipse(
    x: list[float], y: list[float]
) -> Optional[LandingEllipse]:
    """PCA of the impact cloud → center, orientation, and 1/2/3-σ rings.

    Returns None for a degenerate cloud (fewer than 3 points or a
    non-finite/collapsed covariance) rather than emitting NaNs.
    """
    xa = np.asarray(x, dtype=float)
    ya = np.asarray(y, dtype=float)
    if xa.size < 3 or ya.size < 3:
        return None
    pts = np.column_stack([xa, ya])
    center = pts.mean(axis=0)
    cov = np.cov(pts.T)
    if not np.all(np.isfinite(cov)):
        return None
    vals, vecs = np.linalg.eigh(cov)  # ascending eigenvalues
    vals = np.clip(vals, 0.0, None)
    order = np.argsort(vals)[::-1]
    vals = vals[order]
    vecs = vecs[:, order]
    if vals[0] <= 0.0:
        return None
    major = vecs[:, 0]
    angle = float(np.degrees(np.arctan2(major[1], major[0])))
    rings = [
        EllipseRing(
            sigma=k,
            semi_major=float(k * np.sqrt(vals[0])),
            semi_minor=float(k * np.sqrt(vals[1])),
        )
        for k in (1, 2, 3)
    ]
    return LandingEllipse(
        center_x=float(center[0]),
        center_y=float(center[1]),
        angle_deg=angle,
        rings=rings,
    )


def _corr(a: list[float], b: list[float]) -> float:
    aa = np.asarray(a, dtype=float)
    bb = np.asarray(b, dtype=float)
    if aa.size < 2 or aa.std() == 0.0 or bb.std() == 0.0:
        return 0.0
    c = np.corrcoef(aa, bb)[0, 1]
    return float(c) if np.isfinite(c) else 0.0


def sensitivity(
    inputs: dict[str, list[float]],
    outputs: dict[str, list[float]],
) -> list[Sensitivity]:
    """Pearson correlation of each sampled input against each target output."""
    out: list[Sensitivity] = []
    for pname in INPUT_KEYS:
        pvals = inputs.get(pname)
        if not pvals:
            continue
        for target in SENSITIVITY_TARGETS:
            tvals = outputs.get(target)
            if not tvals:
                continue
            out.append(
                Sensitivity(
                    parameter=pname,
                    target=target,
                    correlation=_corr(pvals, tvals),
                )
            )
    return out


def summarize(
    inputs: dict[str, list[float]],
    outputs: dict[str, list[float]],
) -> tuple[list[Stat], Optional[LandingEllipse], list[Sensitivity]]:
    """Compute stats (per output), the landing ellipse, and sensitivities."""
    stats = [
        _stat(name, outputs[name]) for name in OUTPUT_KEYS if outputs.get(name)
    ]
    ellipse = landing_ellipse(
        outputs.get("x_impact", []), outputs.get("y_impact", [])
    )
    sens = sensitivity(inputs, outputs)
    return stats, ellipse, sens
