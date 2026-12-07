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
    # Bundle EVERY available curve (not just the starters): a completed job's
    # worker process is gone, so the client can't fetch more later — it must
    # get the full catalog up front to power the attribute browser. Each curve
    # is decimated, so the whole set stays small.
    curves = []
    for info in service.list_curves().curves:
        try:
            curves.append(service.get_curve(info.name))
        except Exception:  # noqa: BLE001 - a curve may be N/A for this flight
            continue

    report(0.95, "encoding", "Serializing results")
    result = FlightRunResult(
        summary=summary,
        trajectory=trajectory,
        attitude=attitude,
        curves=curves,
    ).model_dump(mode="json")
    report(1.0, "done", None)
    return result


def run_monte_carlo_dispersion(
    spec: dict, config: dict, *, report: Callable
) -> dict:
    """Run a stochastic dispersion study over ``config['iterations']`` flights.

    A stateless, in-memory alternative to RocketPy's file-backed ``MonteCarlo``
    (which requires ``.inputs/.outputs/.errors.txt`` on disk and a Stochastic*
    object graph): here we perturb a curated set of parameters, run each 6-DOF
    flight, and collect finite, JSON-safe samples so the result streams over the
    normal job/WebSocket machinery. Only fully-successful iterations (all hero
    outputs present) are recorded, keeping every sample array parallel and
    finite; the rest are counted as ``failed``.
    """
    report(0.02, "loading", "Preparing dispersion")
    import numpy as np

    from engine.models.flight import FlightModel
    from engine.services import montecarlo as mc
    from engine.services.flight import FlightService
    from engine.views.montecarlo import (
        IterationRecord,
        MonteCarloResult,
        Series,
    )

    n = int(config.get("iterations", 30))
    seed = config.get("seed")
    if seed is None:
        # Materialize a concrete seed so every run is reproducible: the seed
        # rides back on the result instead of being lost as null.
        seed = int(np.random.SeedSequence().entropy % (2**31))
    rng = np.random.default_rng(seed)

    FlightModel(**spec)  # validate the nominal spec once, fail fast

    inputs: dict[str, list[float]] = {k: [] for k in mc.INPUT_KEYS}
    outputs: dict[str, list[float]] = {k: [] for k in mc.OUTPUT_KEYS}
    records: list[dict] = []
    completed = 0
    failed = 0

    for i in range(n):
        pspec, recorded = mc.perturb(spec, config, rng)
        try:
            model = FlightModel(**pspec)
            summary = FlightService.from_flight_model(
                model
            ).get_flight_summary()
            hero = {
                "apogee": summary.apogee,
                "x_impact": summary.x_impact,
                "y_impact": summary.y_impact,
                "max_speed": summary.max_speed,
                "flight_time": summary.flight_time,
            }
            missing = sorted(k for k, v in hero.items() if v is None)
            if missing:
                records.append(
                    mc.iteration_record(
                        i, recorded, error=f"missing outputs: {missing}"
                    )
                )
                failed += 1
            else:
                rec = mc.iteration_record(i, recorded, hero=hero)
                records.append(rec)
                for k in mc.INPUT_KEYS:
                    inputs[k].append(rec["inputs"][k])
                for k in mc.OUTPUT_KEYS:
                    outputs[k].append(rec["outputs"][k])
                completed += 1
        except (
            Exception
        ) as exc:  # noqa: BLE001 - a bad draw shouldn't kill the study
            records.append(
                mc.iteration_record(
                    i, recorded, error=f"{type(exc).__name__}: {exc}"
                )
            )
            failed += 1
        report(
            0.02 + (i + 1) / n * 0.95,
            "dispersing",
            f"iteration {i + 1}/{n} · {completed} ok, {failed} failed",
        )

    report(0.98, "summarizing", "Computing statistics")
    stats, ellipse, sens = mc.summarize(inputs, outputs)
    result = MonteCarloResult(
        iterations=n,
        completed=completed,
        failed=failed,
        seed=seed,
        inputs=[
            Series(name=k, label=mc.META[k][0], unit=mc.META[k][1], values=v)
            for k, v in inputs.items()
        ],
        outputs=[
            Series(name=k, label=mc.META[k][0], unit=mc.META[k][1], values=v)
            for k, v in outputs.items()
        ],
        stats=stats,
        landing_ellipse=ellipse,
        sensitivity=sens,
        samples=[IterationRecord(**r) for r in records],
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


def run_flight_case(case: dict, *, report: Callable) -> dict:
    """Build a flight case from its dict and solve it in this process.

    The case is the four specs side by side (``engine.specs.case``). Returns a
    ``FlightCaseResult``: the summary, the trajectory and attitude, every
    output as a decimated curve, and which RocketPy solved it. A case that
    cannot be built or solved is not an error of the job: it returns a result
    whose status is "failed", with its problems, so the app can show each one
    where it belongs.
    """
    report(0.05, "loading", "Reading the case")
    from engine.builders.case import build_case
    from engine.builders.flight import solve_flight
    from engine.curves import build_attitude, build_trajectory
    from engine.results.case import FlightCaseResult
    from engine.results.outputs import get_output, list_outputs
    from engine.results.summary import summarize
    from engine.specs.case import FlightCase
    from engine.specs.common import BuildError

    model = FlightCase(**case)
    try:
        report(0.15, "building", "Assembling RocketPy objects")
        built = build_case(model, solve=False)
        report(0.30, "integrating", "Running 6-DOF solve")
        started = time.perf_counter()
        flight = solve_flight(
            model.flight, built.rocket, built.environment, built.events
        )
        solve_time = time.perf_counter() - started
    except BuildError as error:
        report(1.0, "done", None)
        return FlightCaseResult(
            message="The flight case could not be solved",
            status="failed",
            problems=error.problems,
        ).model_dump(mode="json")

    report(0.80, "summary", "Reading the summary")
    summary = summarize(flight)
    report(0.88, "curves", "Decimating curves")
    outputs, curves = [], []
    for info in list_outputs(flight):
        try:
            curve = get_output(flight, info.name)
        except Exception:  # noqa: BLE001 - an output may not apply here
            continue
        outputs.append(info)
        curves.append(curve)
    report(0.96, "encoding", "Serializing results")
    result = FlightCaseResult(
        solve_time=solve_time,
        summary=summary,
        trajectory=build_trajectory(flight),
        attitude=build_attitude(flight),
        outputs=outputs,
        curves=curves,
    ).model_dump(mode="json")
    report(1.0, "done", None)
    return result


def run_atmosphere_fetch(request: dict, *, report: Callable) -> dict:
    """Fetch an environment's atmosphere (a sounding, a forecast, a
    reanalysis or an ensemble) with RocketPy, in this process.

    ``request`` is an ``AtmosphereFetchRequest``: the environment, and the
    path or address of the data file for an atmosphere read from one.
    Returns an ``AtmosphereFetched`` with the profile to keep in the spec.
    An atmosphere that cannot be fetched (no connection, a date or a site
    outside the data, a missing file) is not an error of the job: its result
    has status "failed" and one problem saying what to do.
    """
    report(0.02, "loading", "Reading the environment")
    from engine.builders.atmosphere import fetch_profile
    from engine.results.environment import (
        AtmosphereFetched,
        AtmosphereFetchRequest,
    )
    from engine.specs.common import BuildError

    model = AtmosphereFetchRequest(**request)
    try:
        profile = fetch_profile(model.environment, model.file, report=report)
    except BuildError as error:
        report(1.0, "done", None)
        return AtmosphereFetched(
            message="The atmosphere could not be fetched",
            status="failed",
            problems=error.problems,
        ).model_dump(mode="json")
    report(1.0, "done", None)
    return AtmosphereFetched(profile=profile).model_dump(mode="json")


def run_monte_carlo_study(
    request: dict, *, report: Callable, stop=None
) -> dict:
    """Fly a Monte Carlo study of a flight case (``engine.specs.study``) in
    this process, or in worker processes it starts when the study runs in
    parallel. Returns a ``StudyResult``. A study that cannot start is not
    an error of the job: its result has status "failed" and its problems.
    When ``stop`` is set, the study ends after the flights in progress, and
    the result has status "stopped" and the flights flown.
    """
    report(0.01, "loading", "Reading the study")
    from engine.builders.study import run_study
    from engine.specs.study import StudyRequest

    result = run_study(
        StudyRequest.model_validate(request), report=report, stop=stop
    )
    flown = result.flights - result.kept
    report(
        1.0,
        "done",
        None,
        done=flown,
        total=flown,
        failed=result.failed,
    )
    return result.model_dump(mode="json")
