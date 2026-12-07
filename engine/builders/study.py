"""Run a Monte Carlo study of a flight case, and read one from its files
(``design/DECISIONS.md`` 7.9, 7.10 and 13.8).

The flights are drawn by RocketPy's stochastic classes
(:mod:`engine.builders.stochastic`) and written in RocketPy's own three
files, as ``MonteCarlo`` writes them, so that ``MonteCarlo`` reads them back:
one JSON object a line, the inputs and the outputs of each flight that
finished, and the inputs of each that failed with its error. The loop that
flies them is the engine's, not ``MonteCarlo.simulate``'s, so that:

- each flight is flown as the case's flight is, with its events, its
  integration settings and its end (``simulate`` keeps only the rail, the
  inclination, the heading and the end at apogee);
- a flight that fails is written to the errors file and the study goes on
  (``simulate`` stops at the first);
- what a flight draws depends only on the study's seed and the flight's
  index: a study flown in parallel draws the same flights as in serial, and
  flights added to kept ones draw as they would have in one run;
- progress is reported, and a study asked to stop keeps what it has flown.
"""

from __future__ import annotations

import json
import math
import multiprocessing
import os
import threading
import time
from dataclasses import dataclass, field
from typing import Callable, Optional

import numpy as np

from engine.builders.stochastic import (
    StochasticCase,
    StudyError,
    build_stochastic,
    catalogue,
    drawn_value,
    varied_problems,
)
from engine.results.statistics import (
    describe,
    ellipses,
    finite,
    mean_interval,
    sensitivity,
)
from engine.results.study import (
    LeftOut,
    NothingVaried,
    RecordableResult,
    ResultSensitivity,
    ResultStatistics,
    SettledWidth,
    StudyFiles,
    StudyIteration,
    StudyParameters,
    StudyPoints,
    StudyProblem,
    StudyResult,
    StudySensitivity,
    StudySettled,
)
from engine.specs.case import FlightCase
from engine.specs.common import BuildError
from engine.specs.study import (
    ROCKETPY_DEFAULT_RECORDED,
    CustomDraw,
    ListDraw,
    StopWhenSettled,
    Study,
    StudyRequest,
)

# The results of a flight a study can record: RocketPy's names (a Flight's
# attributes, as ``MonteCarlo``'s ``export_list`` takes them), labels and
# units. These are the numbers of RocketPy's list of what can be exported
# that every flight has.
RECORDABLE: tuple[tuple[str, str, Optional[str]], ...] = (
    ("apogee", "Apogee, above sea level", "m"),
    ("apogee_time", "Time to apogee", "s"),
    ("apogee_x", "Apogee, east of the pad", "m"),
    ("apogee_y", "Apogee, north of the pad", "m"),
    ("apogee_freestream_speed", "Freestream speed at apogee", "m/s"),
    ("t_final", "Flight time", "s"),
    ("x_impact", "Landing, east of the pad", "m"),
    ("y_impact", "Landing, north of the pad", "m"),
    ("z_impact", "Landing, above sea level", "m"),
    ("impact_velocity", "Vertical velocity at landing", "m/s"),
    ("initial_stability_margin", "Stability margin at liftoff", "cal"),
    ("initial_stability_margin_yaw", "Yaw stability margin at liftoff", "cal"),
    (
        "out_of_rail_stability_margin",
        "Stability margin off the rail",
        "cal",
    ),
    (
        "out_of_rail_stability_margin_yaw",
        "Yaw stability margin off the rail",
        "cal",
    ),
    ("max_stability_margin", "Highest stability margin", "cal"),
    ("max_stability_margin_yaw", "Highest yaw stability margin", "cal"),
    ("min_stability_margin", "Lowest stability margin", "cal"),
    ("min_stability_margin_yaw", "Lowest yaw stability margin", "cal"),
    ("out_of_rail_time", "Time off the rail", "s"),
    ("out_of_rail_velocity", "Velocity off the rail", "m/s"),
    (
        "max_rail_button1_normal_force",
        "Highest normal force, upper rail button",
        "N",
    ),
    (
        "max_rail_button1_shear_force",
        "Highest shear force, upper rail button",
        "N",
    ),
    (
        "max_rail_button2_normal_force",
        "Highest normal force, lower rail button",
        "N",
    ),
    (
        "max_rail_button2_shear_force",
        "Highest shear force, lower rail button",
        "N",
    ),
    ("max_speed", "Highest speed", "m/s"),
    ("max_speed_time", "Time of the highest speed", "s"),
    ("max_mach_number", "Highest Mach number", None),
    ("max_mach_number_time", "Time of the highest Mach number", "s"),
    ("max_acceleration", "Highest acceleration", "m/s²"),
    ("max_acceleration_time", "Time of the highest acceleration", "s"),
    ("max_dynamic_pressure", "Highest dynamic pressure", "Pa"),
    ("max_dynamic_pressure_time", "Time of the highest dynamic pressure", "s"),
    ("max_total_pressure", "Highest total pressure", "Pa"),
    ("max_total_pressure_time", "Time of the highest total pressure", "s"),
    ("max_reynolds_number", "Highest Reynolds number", None),
    ("max_reynolds_number_time", "Time of the highest Reynolds number", "s"),
    ("frontal_surface_wind", "Frontal wind at the surface", "m/s"),
    ("lateral_surface_wind", "Lateral wind at the surface", "m/s"),
    ("inclination", "Rail inclination", "°"),
    ("heading", "Rail heading", "°"),
)
_RECORDABLE = {name: (label, unit) for name, label, unit in RECORDABLE}

# Recorded for every flight, whether or not a study asks for them: where it
# landed and where its apogee was, for the page's map.
POINTS = ("x_impact", "y_impact", "apogee_x", "apogee_y")

# Points of the ground track of the flight with nothing varied.
TRACK_POINTS = 400


def recordable_results() -> list[RecordableResult]:
    return [
        RecordableResult(
            name=name,
            label=label,
            unit=unit,
            default=name in ROCKETPY_DEFAULT_RECORDED,
        )
        for name, label, unit in RECORDABLE
    ]


def study_parameters(case: FlightCase) -> StudyParameters:
    """What a study of ``case`` can vary, with the case's values when it can
    be built."""
    from engine.builders.case import build_case

    built, problems = None, []
    try:
        built = build_case(case, solve=False)
    except BuildError as error:
        problems = error.problems
    objects, cannot = catalogue(case, built)
    return StudyParameters(
        objects=objects,
        cannot=cannot,
        problems=problems,
        recordable=recordable_results(),
    )


def study_problems(case: FlightCase, study: Study) -> list[StudyProblem]:
    """What is wrong with ``study``, read against ``case``: nothing is
    built."""
    problems = varied_problems(case, study)
    seen: set[str] = set()
    for name in study.recorded:
        if name not in _RECORDABLE:
            problems.append(
                StudyProblem(
                    field="recorded",
                    message=f"RocketPy cannot record '{name}'.",
                )
            )
        elif name in seen:
            problems.append(
                StudyProblem(
                    field="recorded", message=f"'{name}' is recorded twice."
                )
            )
        seen.add(name)
    for k, computed in enumerate(study.computed):
        if computed.name in seen or computed.name in _RECORDABLE:
            problems.append(
                StudyProblem(
                    field=f"computed.{k}.name",
                    message=(
                        f"'{computed.name}' already names a result: give the "
                        "computed one a name of its own."
                    ),
                )
            )
        seen.add(computed.name)
    stop = study.run.stop
    if isinstance(stop, StopWhenSettled) and stop.result not in seen:
        problems.append(
            StudyProblem(
                field="run.stop.result",
                message=(
                    f"The study stops when '{stop.result}' has settled, but "
                    "does not record it."
                ),
            )
        )
    return problems


def _number(value) -> Optional[float]:
    if isinstance(value, bool):
        return float(value)
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _encode(record: dict) -> str:
    """A line of RocketPy's files, as ``MonteCarlo`` writes it."""
    from rocketpy._encoders import RocketPyEncoder

    return json.dumps(record, cls=RocketPyEncoder, include_function_data=False)


def _without_identity(value):
    """``value`` without the ``hash`` RocketPy's encoder stamps on an
    object's signature: the object's identity in the process that flew it,
    which would make the same flight's line differ from one run to
    another. RocketPy's decoder does without it."""
    if isinstance(value, dict):
        return {
            key: (
                {k: v for k, v in item.items() if k != "hash"}
                if key == "signature" and isinstance(item, dict)
                else _without_identity(item)
            )
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_without_identity(item) for item in value]
    return value


def _inputs(stochastic: StochasticCase, index: int) -> dict:
    """A flight's line of the inputs file, as a plain dict."""
    return _without_identity(
        json.loads(_encode({**stochastic.inputs(), "index": index}))
    )


def _names(study: Study) -> list[str]:
    """The results recorded for each flight, computed ones last."""
    return [*study.recorded, *(c.name for c in study.computed)]


def _ground(flight) -> dict:
    """The track of a flight on the ground, decimated, and its landing and
    apogee points."""
    from engine.decimation import lttb_indices

    t = np.asarray(flight.x.x_array, dtype=float)
    x = np.asarray(flight.x.y_array, dtype=float)
    y = np.asarray(flight.y.y_array, dtype=float)
    z = np.asarray(flight.z.y_array, dtype=float)
    keep = lttb_indices(t, z, TRACK_POINTS)
    landing = (_number(flight.x_impact), _number(flight.y_impact))
    apogee = (_number(flight.apogee_x), _number(flight.apogee_y))
    return {
        "track": [(float(x[i]), float(y[i])) for i in keep],
        "landing": landing if None not in landing else None,
        "apogee": apogee if None not in apogee else None,
    }


# A flight


@dataclass
class Flown:
    """A flight of a study: its index, the line of the inputs file (what it
    drew), and either its outputs or its error."""

    index: int
    inputs: dict
    outputs: Optional[dict] = None
    error: Optional[str] = None

    @property
    def ok(self) -> bool:
        return self.error is None


class Flyer:
    """What flies the flights of a study in one process: the case's objects,
    RocketPy's stochastic objects made from them, and the computed results.
    """

    def __init__(self, request: StudyRequest, seed: int):
        from engine.builders.case import build_case

        self.case, self.study, self.seed = request.case, request.study, seed
        # Built once more for the stochastic objects, which change the
        # environment they vary in place: this one is never flown as is.
        self.built = build_case(self.case, solve=False)
        self.stochastic: StochasticCase = build_stochastic(
            self.case, self.study, self.built
        )
        self.computed = computed_functions(self.study, self.built.scope)
        self.export = list(
            dict.fromkeys([*self.study.recorded, *POINTS])
        )

    def outputs(self, flight) -> dict:
        """A flight's line of the outputs file: each recorded result, where
        it landed and its apogee, and each computed result."""
        outputs = {}
        for name in self.export:
            try:
                outputs[name] = _number(getattr(flight, name))
            except Exception:  # noqa: BLE001 - a result it does not have
                outputs[name] = None
        for name, value in self.computed.items():
            try:
                outputs[name] = _number(value(flight))
            except Exception as error:  # noqa: BLE001 - the user's code
                raise _ComputedFailed(
                    f"The computed result '{name}' failed: "
                    f"{type(error).__name__}: {error}"
                ) from error
        return outputs

    def fly(self, index: int) -> Flown:
        """Draw and fly the flight ``index`` of the study."""
        from engine.builders.flight import build_events, solve_flight

        stochastic = self.stochastic
        stochastic.reseed(self.seed, index)
        try:
            environment = stochastic.environment.create_object()
            rocket = stochastic.rocket.create_object()
            drawn = stochastic.flight.create_object()
        except Exception as error:  # noqa: BLE001 - a draw RocketPy refused
            return Flown(
                index,
                _inputs(stochastic, index),
                error=(
                    "RocketPy could not make the objects of this flight: "
                    f"{type(error).__name__}: {error}"
                ),
            )
        inputs = _inputs(stochastic, index)
        spec = self.case.flight.model_copy(
            update={
                "rail_length": drawn["rail_length"],
                "inclination": drawn["inclination"],
                "heading": drawn["heading"],
            }
        )
        try:
            events = build_events(spec, self.built.scope)
            flight = solve_flight(spec, rocket, environment, events)
            outputs = self.outputs(flight)
        except BuildError as error:
            return Flown(
                index,
                inputs,
                error="; ".join(p.message for p in error.problems),
            )
        except Exception as error:  # noqa: BLE001 - any failure of a flight
            return Flown(
                index, inputs, error=f"{type(error).__name__}: {error}"
            )
        return Flown(index, inputs, outputs={**outputs, "index": index})


class _ComputedFailed(Exception):
    pass


def computed_functions(study: Study, scope) -> dict[str, Callable]:
    """The ``value(flight)`` of each computed result, by its name. Raises
    :class:`StudyError` for code that does not load."""
    functions, problems = {}, []
    for k, computed in enumerate(study.computed):
        try:
            loaded = scope.functions(
                computed.code,
                {"value": True},
                stage="flight",
                part=None,
                label=f"The computed result '{computed.name}'",
            )
        except BuildError as error:
            problems.extend(
                StudyProblem(field=f"computed.{k}.code", message=p.message)
                for p in error.problems
            )
            continue
        functions[computed.name] = loaded["value"]
    if problems:
        raise StudyError(problems)
    return functions


# Flights in other processes


_FLYER: Optional[Flyer] = None


def _start_worker(request: dict, seed: int) -> None:
    """Make the worker's flyer, and end the worker when the process that
    started it ends (a job that was cancelled is terminated, which would
    leave its workers flying)."""
    global _FLYER  # pylint: disable=global-statement
    parent = multiprocessing.parent_process()

    def watch():
        if parent is not None:
            parent.join()
            os._exit(0)  # pylint: disable=protected-access

    threading.Thread(target=watch, daemon=True).start()
    _FLYER = Flyer(StudyRequest.model_validate(request), seed)


def _fly_in_worker(index: int) -> Flown:
    return _FLYER.fly(index)


class _Pool:
    """Worker processes, each with its own flyer, flying flights by index.
    A job runs in a daemon process, which may not start others: it is made
    a plain one while its workers run."""

    def __init__(self, request: StudyRequest, seed: int, workers: int):
        self._process = multiprocessing.current_process()
        self._was_daemon = self._process.daemon
        if self._was_daemon:
            self._process.daemon = False
        context = multiprocessing.get_context("spawn")
        self._pool = context.Pool(
            workers,
            initializer=_start_worker,
            initargs=(request.model_dump(mode="json"), seed),
        )

    def fly(self, indices: list[int]):
        return self._pool.imap(_fly_in_worker, indices, chunksize=1)

    def close(self, *, now: bool = False) -> None:
        if now:
            self._pool.terminate()
        else:
            self._pool.close()
        self._pool.join()
        if self._was_daemon:
            self._process.daemon = True


# Files


@dataclass
class Records:
    """The flights of a study by index, as RocketPy's three files hold
    them."""

    flights: dict[int, Flown] = field(default_factory=dict)

    def add(self, flown: Flown) -> None:
        self.flights[flown.index] = flown

    @property
    def next_index(self) -> int:
        return max(self.flights, default=-1) + 1

    def ordered(self) -> list[Flown]:
        return [self.flights[i] for i in sorted(self.flights)]

    def files(self, name: str) -> StudyFiles:
        inputs, outputs, errors = [], [], []
        for flown in self.ordered():
            if flown.ok:
                inputs.append(_encode(flown.inputs) + "\n")
                outputs.append(_encode(flown.outputs) + "\n")
            else:
                errors.append(
                    _encode({**flown.inputs, "error": flown.error}) + "\n"
                )
        return StudyFiles(
            name=name,
            inputs="".join(inputs),
            outputs="".join(outputs),
            errors="".join(errors),
        )


def _lines(text: str, which: str, problems: list[StudyProblem]) -> list:
    rows = []
    for number, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as error:
            problems.append(
                StudyProblem(
                    field=f"kept.{which}",
                    message=f"Line {number} is not JSON: {error.msg}.",
                )
            )
            continue
        if not isinstance(row, dict):
            problems.append(
                StudyProblem(
                    field=f"kept.{which}",
                    message=f"Line {number} is not a JSON object.",
                )
            )
            continue
        rows.append(row)
    return rows


def read_kept(kept) -> Records:
    """The flights of RocketPy's three files. A line of the inputs file and
    one of the outputs file are the same flight when they have the same
    index, or, without indices, the same place in their files. Raises
    :class:`StudyError` for files that cannot be read."""
    problems: list[StudyProblem] = []
    inputs = _lines(kept.inputs, "inputs", problems)
    outputs = _lines(kept.outputs, "outputs", problems)
    errors = _lines(kept.errors, "errors", problems)
    if problems:
        raise StudyError(problems)
    records = Records()
    by_index = {}
    for place, row in enumerate(inputs):
        by_index[row.get("index", place)] = row
    for place, row in enumerate(outputs):
        index = row.get("index", place)
        if not isinstance(index, int):
            raise StudyError(
                [
                    StudyProblem(
                        field="kept.outputs",
                        message=f"Line {place + 1} has no whole index.",
                    )
                ]
            )
        records.add(
            Flown(index, by_index.get(index, {"index": index}), outputs=row)
        )
    start = records.next_index
    for place, row in enumerate(errors):
        index = row.get("index")
        if not isinstance(index, int) or index in records.flights:
            index = max(start, records.next_index)
        error = row.pop("error", None) or "RocketPy recorded no error."
        records.add(Flown(index, row, error=str(error)))
    return records


# The result


def _width(records: Records, result: str, confidence: float, seed: int):
    values = finite(
        [
            flown.outputs.get(result)
            for flown in records.ordered()
            if flown.ok
        ]
    )
    low, high = mean_interval(values, confidence, seed % 2**32)
    return None if low is None else high - low


def assemble(
    request: StudyRequest,
    records: Records,
    *,
    seed: Optional[int],
    paths: dict,
    nothing_varied: Optional[NothingVaried],
    kept: int,
    workers: int,
    solve_time: Optional[float],
    settled: Optional[StudySettled],
    stopped: bool,
) -> StudyResult:
    """The result of a study from its flights."""
    study = request.study
    names = _names(study)
    flights = records.ordered()
    ok = [flown for flown in flights if flown.ok]
    confidence = (
        study.run.stop.confidence
        if isinstance(study.run.stop, StopWhenSettled)
        else 0.95
    )
    bootstrap_seed = None if seed is None else seed % 2**32

    iterations = [
        StudyIteration(
            index=flown.index,
            status="ok" if flown.ok else "failed",
            error=flown.error,
            drawn={
                varied: drawn_value(flown.inputs, path)
                for varied, path in paths.items()
            },
            results={
                name: _number((flown.outputs or {}).get(name))
                for name in names
            }
            if flown.ok
            else {},
        )
        for flown in flights
    ]

    nominal = nothing_varied.results if nothing_varied else {}
    recorded, statistics = [], []
    for name in names:
        label, unit = _RECORDABLE.get(name, (name, None))
        recorded.append(
            RecordableResult(
                name=name,
                label=label,
                unit=unit,
                default=name in ROCKETPY_DEFAULT_RECORDED,
            )
        )
        values = [flown.outputs.get(name) for flown in ok]
        statistics.append(
            ResultStatistics(
                name=name,
                label=label,
                unit=unit,
                nothing_varied=nominal.get(name),
                **describe(
                    values, confidence=confidence, seed=bootstrap_seed
                ),
            )
        )

    def points(east_name: str, north_name: str, designed) -> StudyPoints:
        index, east, north = [], [], []
        for flown in ok:
            e = _number(flown.outputs.get(east_name))
            n = _number(flown.outputs.get(north_name))
            if e is not None and n is not None:
                index.append(flown.index)
                east.append(e)
                north.append(n)
        return StudyPoints(
            index=index,
            east=east,
            north=north,
            ellipses=ellipses(east, north),
            nothing_varied=designed,
        )

    landing = points(
        "x_impact",
        "y_impact",
        nothing_varied.landing if nothing_varied else None,
    )
    apogee = points(
        "apogee_x",
        "apogee_y",
        nothing_varied.apogee if nothing_varied else None,
    )

    return StudyResult(
        message=(
            "Monte Carlo study stopped"
            if stopped
            else "Monte Carlo study done"
        ),
        status="stopped" if stopped else "done",
        seed=seed,
        flights=len(flights),
        ok=len(ok),
        failed=len(flights) - len(ok),
        kept=kept,
        workers=workers,
        solve_time=solve_time,
        recorded=recorded,
        nothing_varied=nothing_varied,
        iterations=iterations,
        statistics=statistics,
        landing=landing,
        apogee=apogee,
        sensitivity=study_sensitivity(study, iterations, names),
        settled=settled,
        files=records.files(study.run.file_name),
    )


def study_sensitivity(
    study: Study, iterations: list[StudyIteration], names: list[str]
) -> StudySensitivity:
    """RocketPy's sensitivity model of each result on the parameters drawn
    as numbers. One of a list is left out: the model fits a line on
    numbers drawn around a value. So is one that did not vary."""
    ok = [it for it in iterations if it.status == "ok"]
    left_out, used = [], []
    for varied in study.varied:
        if isinstance(varied.draw, ListDraw):
            left_out.append(
                LeftOut(
                    varied=varied.id,
                    reason=(
                        "Drawn from a list: RocketPy's sensitivity model "
                        "fits a line on numbers drawn around a value."
                    ),
                )
            )
            continue
        values = finite([it.drawn.get(varied.id) for it in ok])
        if values.size < 2 or np.ptp(values) == 0:
            left_out.append(
                LeftOut(
                    varied=varied.id,
                    reason="It did not vary in the flights that finished.",
                )
            )
            continue
        used.append(varied.id)

    results = []
    for name in names:
        if not used:
            results.append(
                ResultSensitivity(
                    result=name,
                    note="No parameter drawn as a number varied.",
                )
            )
            continue
        rows = [
            it
            for it in ok
            if _number(it.results.get(name)) is not None
            and all(_number(it.drawn.get(v)) is not None for v in used)
        ]
        model = sensitivity(
            {v: [float(it.drawn[v]) for it in rows] for v in used},
            [float(it.results[name]) for it in rows],
        )
        results.append(
            ResultSensitivity(result=name, flights=len(rows), **model)
        )
    return StudySensitivity(results=results, left_out=left_out)


def _fly_nothing_varied(case: FlightCase, study: Study) -> NothingVaried:
    """The flight of the case as it is, with the study's results."""
    from engine.builders.case import build_case

    names = _names(study)
    try:
        built = build_case(case, solve=True)
        functions = computed_functions(study, built.scope)
        flight = built.flight
        results = {}
        for name in study.recorded:
            try:
                results[name] = _number(getattr(flight, name))
            except Exception:  # noqa: BLE001 - a result it does not have
                results[name] = None
        for name, value in functions.items():
            results[name] = _number(value(flight))
    except BuildError as error:
        return NothingVaried(
            status="failed",
            error="; ".join(p.message for p in error.problems),
            results={name: None for name in names},
        )
    except Exception as error:  # noqa: BLE001 - any failure of the flight
        return NothingVaried(
            status="failed",
            error=f"{type(error).__name__}: {error}",
            results={name: None for name in names},
        )
    return NothingVaried(status="ok", results=results, **_ground(flight))


def _refused(problems=(), study_problems=()) -> StudyResult:
    return StudyResult(
        message="The Monte Carlo study could not start",
        status="failed",
        problems=list(problems),
        study_problems=list(study_problems),
    )


def _start(request: StudyRequest):
    """Check a study and the case it flies: the problems that stop it, or
    nothing."""
    from engine.builders.case import build_case

    problems = study_problems(request.case, request.study)
    if problems:
        return _refused(study_problems=problems)
    try:
        build_case(request.case, solve=False)
    except BuildError as error:
        return _refused(problems=error.problems)
    return None


def read_study(request: StudyRequest) -> StudyResult:
    """A study as its kept files hold it, with nothing flown but the flight
    with nothing varied."""
    refused = _start(request)
    if refused is not None:
        return refused
    try:
        records = read_kept(request.kept)
        flyer_paths = _paths(request)
    except StudyError as error:
        return _refused(study_problems=error.problems)
    return assemble(
        request,
        records,
        seed=request.study.run.seed,
        paths=flyer_paths,
        nothing_varied=_fly_nothing_varied(request.case, request.study),
        kept=len(records.flights),
        workers=1,
        solve_time=None,
        settled=None,
        stopped=False,
    )


def _paths(request: StudyRequest) -> dict:
    """Where each varied parameter's draw is in the inputs file."""
    from engine.builders.case import build_case

    built = build_case(request.case, solve=False)
    if any(isinstance(v.draw, CustomDraw) for v in request.study.varied):
        # A custom sampler is not loaded to read files: its draws are in
        # the files already.
        study = request.study.model_copy(
            update={
                "varied": [
                    v.model_copy(update={"draw": ListDraw(values=[0.0])})
                    if isinstance(v.draw, CustomDraw)
                    else v
                    for v in request.study.varied
                ]
            }
        )
        request = request.model_copy(update={"study": study})
    return build_stochastic(request.case, request.study, built).paths


def run_study(
    request: StudyRequest,
    *,
    report: Callable,
    stop=None,
) -> StudyResult:
    """Fly a study. ``report(fraction, stage, message, done=, total=,
    failed=)`` hears of each flight; ``stop``, an event, ends it early with
    the flights flown."""
    # As the workers get it: through JSON, which writes a whole number given
    # to a decimal field as a decimal, as it then goes in the files.
    request = StudyRequest.model_validate(request.model_dump(mode="json"))
    refused = _start(request)
    if refused is not None:
        return refused
    study, run = request.study, request.study.run
    seed = run.seed
    if seed is None:
        # Chosen below 2**32: a number the interface holds exactly (a
        # browser's numbers are exact only below 2**53), so the seed it
        # shows and gives back draws these flights again.
        seed = int(np.random.SeedSequence().entropy % 2**32)

    records, kept = Records(), 0
    try:
        if run.keep == "add":
            records = read_kept(request.kept)
            kept = len(records.flights)
        report(0.02, "building", "Making RocketPy's stochastic objects")
        flyer = Flyer(request, seed)
    except StudyError as error:
        return _refused(study_problems=error.problems)
    except BuildError as error:
        return _refused(problems=error.problems)

    report(0.04, "nominal", "Flying the case with nothing varied")
    nothing_varied = _fly_nothing_varied(request.case, study)

    stopping = isinstance(run.stop, StopWhenSettled)
    if stopping:
        total = max(run.stop.at_most - kept, 0)
    else:
        total = run.stop.flights
    workers = 1
    if run.parallel:
        workers = max(1, min(run.workers or os.cpu_count() or 1, total))

    started = time.perf_counter()
    done = failed = 0
    stopped = False
    pool = _Pool(request, seed, workers) if workers > 1 else None

    def fly(count: int) -> bool:
        """Fly ``count`` more flights; False when asked to stop."""
        nonlocal done, failed, stopped
        first = records.next_index
        indices = list(range(first, first + count))
        flown_all = (
            pool.fly(indices)
            if pool is not None
            else (flyer.fly(index) for index in indices)
        )
        for flown in flown_all:
            records.add(flown)
            done += 1
            failed += 0 if flown.ok else 1
            report(
                0.05 + 0.93 * done / max(total, 1),
                "flying",
                f"Flight {done} of {total}",
                done=done,
                total=total,
                failed=failed,
            )
            if stop is not None and stop.is_set():
                stopped = True
                return False
        return True

    settled = None
    try:
        if not stopping:
            fly(total)
        else:
            settled = StudySettled(
                result=run.stop.result,
                confidence=run.stop.confidence,
                tolerance=run.stop.tolerance,
                settled=False,
            )
            while done < total:
                if not fly(min(run.stop.batch, total - done)):
                    break
                width = _width(
                    records, run.stop.result, run.stop.confidence, seed
                )
                settled.widths.append(
                    SettledWidth(flights=len(records.flights), width=width)
                )
                if width is not None and width <= run.stop.tolerance:
                    settled.settled = True
                    break
    finally:
        if pool is not None:
            pool.close(now=stopped)
    solve_time = time.perf_counter() - started

    report(0.99, "summary", "Working out the statistics")
    return assemble(
        request,
        records,
        seed=seed,
        paths=flyer.stochastic.paths,
        nothing_varied=nothing_varied,
        kept=kept,
        workers=workers,
        solve_time=solve_time,
        settled=settled,
        stopped=stopped,
    )
