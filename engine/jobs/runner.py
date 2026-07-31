"""Job functions executed inside worker processes.

Every function here is a top-level callable (so the spawn start-method can
pickle it by reference) and takes a keyword-only ``report`` progress callback.
Their return value must be JSON-serializable — it becomes the cached job result.
"""

from __future__ import annotations

import time
from typing import Callable

# Curves included in the default combined result (the vertical-slice starters).
DEFAULT_RESULT_CURVES = ("altitude", "speed", "mach_number", "acceleration")


def run_flight_simulation(spec: dict, *, report: Callable) -> dict:
    """Build a flight from its spec dict and simulate it in this process.

    Returns a combined ``FlightRunResult`` (summary + decimated trajectory +
    a starter set of decimated curves) so a client can render tiles and a plot
    from one fetch. Progress is stage-based: RocketPy's ODE solve is a single
    blocking call with no fine-grained callback, so we report the coarse phases
    around it. Imports are local so the worker only pays the (heavy) RocketPy
    import cost inside the child process.
    """
    report(0.05, "loading", "Parsing flight spec")
    from engine.models.flight import FlightModel
    from engine.services.flight import FlightService
    from engine.views.summary import FlightRunResult

    model = FlightModel(**spec)
    report(0.15, "building", "Assembling RocketPy objects")
    service = FlightService.from_flight_model(model)

    report(0.30, "integrating", "Running 6-DOF solve")
    summary = service.get_flight_summary()

    report(0.85, "curves", "Decimating curves")
    trajectory = service.get_trajectory()
    attitude = service.get_attitude()
    curves = []
    available = {c.name for c in service.list_curves().curves}
    for name in DEFAULT_RESULT_CURVES:
        if name in available:
            curves.append(service.get_curve(name))

    report(0.95, "encoding", "Serializing results")
    result = FlightRunResult(
        summary=summary,
        trajectory=trajectory,
        attitude=attitude,
        curves=curves,
    ).model_dump(mode="json")
    report(1.0, "done", None)
    return result


def dummy_flight_job(
    steps: int = 5,
    delay: float = 0.02,
    *,
    report: Callable,
    fail: bool = False,
) -> dict:
    """A fast synthetic job for tests and worker pre-warm smoke checks.

    Emits ``steps`` determinate progress events, then returns a small result
    (or raises, when ``fail`` is set, to exercise the failure path).
    """
    for i in range(1, steps + 1):
        time.sleep(delay)
        report(i / steps, "working", f"step {i}/{steps}")
    if fail:
        raise RuntimeError("dummy job asked to fail")
    return {"ok": True, "steps": steps, "apogee": 1234.5}


def _import_rocketpy_only(*, report: Callable) -> dict:
    """Pre-warm job: pay the RocketPy import cost in a throwaway worker."""
    report(0.5, "importing", "Importing RocketPy")
    import rocketpy  # noqa: F401

    report(1.0, "done", None)
    return {"warmed": True}
