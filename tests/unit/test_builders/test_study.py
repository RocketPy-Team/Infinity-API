"""Monte Carlo studies of a flight case: what a case lets a study vary,
RocketPy's stochastic objects made from it, and studies flown."""

import copy
import threading

import pytest

from engine.builders import flight as flight_builder
from engine.builders.case import build_case
from engine.builders.stochastic import build_stochastic, varied_problems
from engine.builders.study import (
    read_study,
    run_study,
    study_parameters,
    study_problems,
)
from engine.specs.case import FlightCase
from engine.specs.study import KeptFiles, Study, StudyRequest
from tests.unit.test_builders.test_motor import GENERIC, HYBRID
from tests.unit.test_specs.calisto import CALISTO_CASE

# Varied in the studies below: one parameter of each kind of object.
VARIED = [
    {
        "id": "mass",
        "of": {"stage": "rocket", "argument": "mass"},
        "draw": {"kind": "normal", "b": 0.5},
    },
    {
        "id": "impulse",
        "of": {"stage": "motor", "argument": "total_impulse"},
        "draw": {"kind": "normal", "b": 80},
    },
    {
        "id": "inclination",
        "of": {"stage": "flight", "argument": "inclination"},
        "draw": {"kind": "uniform", "a": 83, "b": 87},
    },
    {
        "id": "nose",
        "of": {"stage": "rocket", "part": "nose", "argument": "length"},
        "draw": {"kind": "normal", "b": 0.001},
    },
    {
        "id": "trigger",
        "of": {"stage": "rocket", "part": "main", "argument": "trigger"},
        "draw": {"kind": "list", "values": [800, 500]},
    },
]


def _case(**flight):
    """The Calisto, flown to its apogee only, to keep the studies short."""
    case = copy.deepcopy(CALISTO_CASE)
    case["flight"].update({"terminate_on_apogee": True, **flight})
    return case


def _request(flights=3, varied=None, case=None, kept=None, **run):
    return StudyRequest.model_validate(
        {
            "case": case or _case(),
            "study": {
                "varied": VARIED if varied is None else varied,
                "recorded": ["apogee", "apogee_time", "max_mach_number"],
                "run": {
                    "stop": {"kind": "count", "flights": flights},
                    "seed": 42,
                    **run,
                },
            },
            "kept": kept,
        }
    )


def _quiet(*_, **__):
    return None


@pytest.fixture(scope="module")
def flown():
    return run_study(_request(), report=_quiet)


# ---- what a case lets a study vary ----


def test_the_objects_of_a_solid_motor_case_in_order():
    found = study_parameters(FlightCase.model_validate(CALISTO_CASE))
    assert found.problems == []
    assert [(o.stage, o.part, o.name) for o in found.objects] == [
        ("environment", None, "Environment"),
        ("motor", None, "Motor"),
        ("rocket", None, "Calisto"),
        ("rocket", "nose", "Nose cone"),
        ("rocket", "fins", "Fins"),
        ("rocket", "tail", "Tail"),
        ("rocket", "rail-buttons", "Rail buttons"),
        ("rocket", "drogue", "Drogue"),
        ("rocket", "main", "Main"),
        ("flight", None, "Flight configuration"),
    ]
    objects = {(o.stage, o.part): o for o in found.objects}
    motor = objects[("motor", None)]
    assert motor.rocketpy == "StochasticSolidMotor"
    values = {p.argument: p.value for p in motor.parameters}
    assert values["grain_density"] == 1815
    assert values["position"] == -1.255
    nose = {p.argument: p for p in objects[("rocket", "nose")].parameters}
    assert nose["position"].value == 1.278
    assert (nose["length"].unit, nose["length"].draws) == ("m", "number")
    drogue = {p.argument: p for p in objects[("rocket", "drogue")].parameters}
    assert (drogue["trigger"].value, drogue["trigger"].draws) == (
        "apogee",
        "list",
    )
    main = {p.argument: p for p in objects[("rocket", "main")].parameters}
    assert main["trigger"].value == 800
    environment = {
        p.argument: p for p in objects[("environment", None)].parameters
    }
    assert environment["gravity"].value == pytest.approx(9.7913, abs=1e-3)
    assert environment["wind_velocity_x_factor"].factor
    assert environment["wind_velocity_x_factor"].value == 1
    flight = {
        p.argument: p.value for p in objects[("flight", None)].parameters
    }
    assert flight == {"rail_length": 5.2, "inclination": 85, "heading": 0}
    cannot = {(c.stage, c.argument) for c in found.cannot}
    assert ("motor", "thrust_source") in cannot
    assert ("rocket", "power_off_drag") in cannot
    assert len([r for r in found.recordable if r.default]) == 15


def test_a_generic_motor_has_its_own_arguments():
    case = copy.deepcopy(CALISTO_CASE)
    case["motor"] = GENERIC
    found = study_parameters(FlightCase.model_validate(case))
    motor = next(o for o in found.objects if o.stage == "motor")
    assert motor.rocketpy == "StochasticGenericMotor"
    values = {p.argument: p.value for p in motor.parameters}
    assert values["chamber_radius"] == 0.05
    assert values["propellant_initial_mass"] == 2.5
    assert "grain_density" not in values


def test_a_hybrid_motor_is_flown_as_designed():
    case = copy.deepcopy(CALISTO_CASE)
    case["motor"] = HYBRID
    found = study_parameters(FlightCase.model_validate(case))
    motor = next(o for o in found.objects if o.stage == "motor")
    assert [p.argument for p in motor.parameters] == ["position"]
    (why,) = [c for c in found.cannot if c.stage == "motor"]
    assert why.argument is None
    assert "hybrid motor" in why.reason


def test_a_case_that_cannot_be_built_lists_its_objects_without_values():
    case = copy.deepcopy(CALISTO_CASE)
    case["motor"]["thrust_source"] = []
    case["motor"]["thrust_from"] = {"kind": "expression", "text": "1 / t"}
    found = study_parameters(FlightCase.model_validate(case))
    assert found.problems
    assert len(found.objects) == 10
    assert all(
        p.value is None
        for o in found.objects
        for p in o.parameters
        if not p.factor
    )


def test_what_a_study_cannot_vary_is_a_problem_on_its_parameter():
    case = FlightCase.model_validate(CALISTO_CASE)
    study = Study.model_validate(
        {
            "varied": [
                {
                    "id": "a",
                    "of": {
                        "stage": "rocket",
                        "part": "x",
                        "argument": "length",
                    },
                    "draw": {"kind": "normal", "b": 1},
                },
                {
                    "id": "b",
                    "of": {"stage": "rocket", "argument": "wings"},
                    "draw": {"kind": "normal", "b": 1},
                },
                {
                    "id": "c",
                    "of": {
                        "stage": "rocket",
                        "part": "main",
                        "argument": "trigger",
                    },
                    "draw": {"kind": "normal", "b": 1},
                },
                {
                    "id": "d",
                    "of": {"stage": "rocket", "argument": "mass"},
                    "draw": {"kind": "list", "values": ["heavy"]},
                },
                {
                    "id": "d",
                    "of": {"stage": "rocket", "argument": "radius"},
                    "draw": {"kind": "normal", "b": 1},
                },
            ]
        }
    )
    found = {(p.varied, p.field) for p in varied_problems(case, study)}
    assert found == {
        ("a", "of.part"),
        ("b", "of.argument"),
        ("c", "draw.kind"),
        ("d", "draw.values"),
        ("d", "id"),
    }


def test_a_study_must_record_what_it_stops_on():
    study = Study.model_validate(
        {
            "recorded": ["apogee", "speed"],
            "run": {
                "stop": {
                    "kind": "settled",
                    "result": "t_final",
                    "tolerance": 1,
                }
            },
        }
    )
    found = {
        p.field
        for p in study_problems(FlightCase.model_validate(CALISTO_CASE), study)
    }
    assert found == {"recorded", "run.stop.result"}


# ---- RocketPy's stochastic objects ----


def _stochastic(request):
    built = build_case(request.case, solve=False)
    return build_stochastic(request.case, request.study, built)


def test_the_same_seed_and_index_draw_the_same_values():
    stochastic = _stochastic(_request())

    def draw(index):
        stochastic.reseed(42, index)
        stochastic.environment.create_object()
        stochastic.rocket.create_object()
        stochastic.flight.create_object()
        return stochastic.inputs()

    first, other, again = draw(0), draw(1), draw(0)
    assert first["mass"] == again["mass"] != other["mass"]
    assert first["inclination"] == again["inclination"]
    assert first["motors"][0]["total_impulse"] == (
        again["motors"][0]["total_impulse"]
    )


def test_a_rocket_made_with_nothing_varied_is_the_cases():
    request = _request(varied=[])
    built = build_case(request.case, solve=False)
    stochastic = _stochastic(request)
    stochastic.reseed(1, 0)
    made = stochastic.rocket.create_object()
    assert made.mass == built.rocket.mass
    assert made.static_margin(0) == pytest.approx(
        built.rocket.static_margin(0)
    )
    assert [p.name for p in made.parachutes] == ["Drogue", "Main"]
    assert made.parachutes[1].radius == built.rocket.parachutes[1].radius
    assert [b.position.z for b in made.rail_buttons] == [
        b.position.z for b in built.rocket.rail_buttons
    ]


def test_rail_buttons_of_a_rocket_measured_from_its_nose():
    """RocketPy puts the upper button at the lower one plus their distance:
    below it, in a rocket whose positions grow towards the tail."""
    case = copy.deepcopy(CALISTO_CASE)
    rocket = case["rocket"]
    rocket["coordinate_system_orientation"] = "nose_to_tail"
    rocket["motor_position"] = -rocket["motor_position"]
    for part in rocket["parts"]:
        for key in (
            "position",
            "upper_button_position",
            "lower_button_position",
        ):
            if key in part:
                part[key] = -part[key]
    request = _request(case=case, varied=[])
    built = build_case(request.case, solve=False)
    stochastic = _stochastic(request)
    stochastic.reseed(1, 0)
    made = stochastic.rocket.create_object()
    original = built.rocket.rail_buttons[0]
    copied = made.rail_buttons[0]
    assert copied.position.z == pytest.approx(original.position.z)
    assert copied.component.buttons_distance == pytest.approx(
        original.component.buttons_distance
    )
    drawn = stochastic.rocket.last_rnd_dict["rail_buttons"][0]
    assert drawn["upper_button_position"] == pytest.approx(-0.0818)


# ---- studies flown ----


def test_a_study_flies_its_flights(flown):
    assert (flown.status, flown.flights, flown.ok, flown.failed) == (
        "done",
        3,
        3,
        0,
    )
    assert flown.seed == 42
    assert [it.index for it in flown.iterations] == [0, 1, 2]
    first = flown.iterations[0]
    assert set(first.drawn) == {v["id"] for v in VARIED}
    assert first.drawn["trigger"] in (800, 500)
    assert 83 <= first.drawn["inclination"] <= 87
    assert set(first.results) == {"apogee", "apogee_time", "max_mach_number"}
    apogee = next(s for s in flown.statistics if s.name == "apogee")
    assert apogee.flights == 3 and apogee.unit == "m"
    assert apogee.lowest <= apogee.mean <= apogee.highest
    assert flown.nothing_varied.status == "ok"
    assert apogee.nothing_varied == flown.nothing_varied.results["apogee"]
    assert flown.nothing_varied.track
    assert len(flown.apogee.east) == 3
    assert [e.sigma for e in flown.apogee.ellipses] == [1, 2, 3]
    assert flown.files.name == "monte_carlo"
    assert len(flown.files.inputs.splitlines()) == 3
    assert len(flown.files.outputs.splitlines()) == 3
    assert flown.files.errors == ""


def test_the_same_seed_flies_the_same_study(flown):
    again = run_study(_request(), report=_quiet)
    assert again.iterations == flown.iterations
    assert again.files == flown.files
    assert again.statistics == flown.statistics


def test_a_seed_left_out_is_chosen_and_draws_the_same_again():
    """The seed the engine chooses is one a browser holds exactly, so the
    interface can give it back and have the same flights."""
    first = run_study(_request(flights=2, seed=None), report=_quiet)
    assert 0 <= first.seed < 2**32
    again = run_study(_request(flights=2, seed=first.seed), report=_quiet)
    assert again.iterations == first.iterations


def test_the_flight_with_nothing_varied_is_the_cases(flown):
    built = build_case(FlightCase.model_validate(_case()))
    assert flown.nothing_varied.results["apogee"] == pytest.approx(
        built.flight.apogee
    )


def test_list_drawn_parameters_are_left_out_of_the_sensitivity(flown):
    assert [o.varied for o in flown.sensitivity.left_out] == ["trigger"]
    (apogee, *_) = flown.sensitivity.results
    # Three flights cannot fit a line on four parameters.
    assert apogee.parameters == [] and "at least 6" in apogee.note


def test_a_failed_flight_is_recorded_and_the_study_goes_on(monkeypatch):
    solve = flight_builder.solve_flight
    calls = []

    def failing_second(spec, rocket, environment, events):
        calls.append(spec)
        if len(calls) == 3:  # the flight with nothing varied is the first
            raise RuntimeError("the rocket broke")
        return solve(spec, rocket, environment, events)

    monkeypatch.setattr(flight_builder, "solve_flight", failing_second)
    result = run_study(_request(), report=_quiet)
    assert (result.flights, result.ok, result.failed) == (3, 2, 1)
    broken = result.iterations[1]
    assert broken.status == "failed"
    assert broken.error == "RuntimeError: the rocket broke"
    assert broken.drawn["mass"] is not None and broken.results == {}
    assert len(result.files.errors.splitlines()) == 1
    assert '"error": "RuntimeError: the rocket broke"' in result.files.errors
    apogee = next(s for s in result.statistics if s.name == "apogee")
    assert apogee.flights == 2


def test_progress_counts_the_flights():
    heard = []

    def report(fraction, stage="", message=None, **counts):
        heard.append((fraction, counts))

    run_study(_request(flights=2, varied=VARIED[:1]), report=report)
    counted = [counts for _, counts in heard if counts]
    assert counted == [
        {"done": 1, "total": 2, "failed": 0},
        {"done": 2, "total": 2, "failed": 0},
    ]
    fractions = [fraction for fraction, _ in heard]
    assert fractions == sorted(fractions)


def test_a_study_asked_to_stop_keeps_what_it_flew():
    stop = threading.Event()
    stop.set()
    result = run_study(_request(flights=5), report=_quiet, stop=stop)
    assert result.status == "stopped"
    assert result.flights == 1


def test_a_study_stops_when_its_result_has_settled():
    request = _request(
        varied=VARIED[:1],
        stop={
            "kind": "settled",
            "result": "apogee",
            "tolerance": 1e6,
            "batch": 2,
            "at_most": 6,
        },
    )
    result = run_study(request, report=_quiet)
    assert result.flights == 2
    assert result.settled.settled
    assert [w.flights for w in result.settled.widths] == [2]


def test_a_study_that_never_settles_stops_at_its_most():
    request = _request(
        varied=VARIED[:1],
        stop={
            "kind": "settled",
            "result": "apogee",
            "tolerance": 1e-9,
            "batch": 2,
            "at_most": 4,
        },
    )
    result = run_study(request, report=_quiet)
    assert result.flights == 4
    assert not result.settled.settled
    assert [w.flights for w in result.settled.widths] == [2, 4]


def test_flights_added_to_kept_ones_draw_as_in_one_run(flown):
    first = run_study(_request(flights=2), report=_quiet)
    kept = KeptFiles(
        inputs=first.files.inputs,
        outputs=first.files.outputs,
        errors=first.files.errors,
    )
    added = run_study(
        _request(flights=1, keep="add", kept=kept.model_dump()),
        report=_quiet,
    )
    assert (added.flights, added.kept) == (3, 2)
    assert added.iterations == flown.iterations
    assert added.files == flown.files


def test_a_study_read_from_its_files_is_the_study(flown):
    kept = flown.files.model_dump(exclude={"name"})
    read = read_study(_request(kept=kept))
    assert read.iterations == flown.iterations
    assert read.statistics == flown.statistics
    assert read.landing == flown.landing
    assert read.kept == 3


def test_rocketpy_reads_the_files(flown, tmp_path):
    """RocketPy's MonteCarlo loads the three files as its own, with the same
    statistics."""
    from rocketpy import MonteCarlo

    for which in ("inputs", "outputs", "errors"):
        (tmp_path / f"study.{which}.txt").write_text(
            getattr(flown.files, which), encoding="utf-8"
        )
    stochastic = _stochastic(_request())
    monte_carlo = MonteCarlo(
        str(tmp_path / "study"),
        stochastic.environment,
        stochastic.rocket,
        stochastic.flight,
        export_list=["apogee", "apogee_time", "max_mach_number"],
    )
    assert monte_carlo.num_of_loaded_sims == 3
    mean, median, std, low, high = monte_carlo.processed_results["apogee"]
    apogee = next(s for s in flown.statistics if s.name == "apogee")
    assert (apogee.mean, apogee.median, apogee.std) == pytest.approx(
        (mean, median, std)
    )
    assert (apogee.low_95, apogee.high_95) == pytest.approx((low, high))
    assert [row["index"] for row in monte_carlo.inputs_log] == [0, 1, 2]


def test_a_study_of_a_case_that_cannot_be_built_fails_with_its_problems():
    case = _case()
    case["motor"]["thrust_source"] = []
    case["motor"]["thrust_from"] = {"kind": "expression", "text": "1 / t"}
    result = run_study(_request(case=case), report=_quiet)
    assert result.status == "failed"
    assert result.problems and result.problems[0].stage == "motor"


@pytest.fixture
def sidecar(monkeypatch):
    monkeypatch.setenv("SIDECAR_MODE", "1")


SAMPLER = """
import numpy as np

generator = np.random.default_rng(0)


def reset_seed(seed=None):
    global generator
    generator = np.random.default_rng(seed)


def sample(n_samples=1):
    return list(generator.uniform(14, 15, n_samples))
"""


def test_custom_samplers_and_computed_results_in_the_sidecar(sidecar):
    varied = [
        {
            "id": "mass",
            "of": {"stage": "rocket", "argument": "mass"},
            "draw": {"kind": "custom", "code": SAMPLER},
        }
    ]
    data = _request(flights=2, varied=varied).model_dump()
    data["study"]["computed"] = [
        {
            "name": "above_6000",
            "code": "def value(flight):\n    return flight.apogee - 6000\n",
        }
    ]
    request = StudyRequest.model_validate(data)
    result = run_study(request, report=_quiet)
    again = run_study(request, report=_quiet)
    assert result.ok == 2
    masses = [it.drawn["mass"] for it in result.iterations]
    assert all(14 <= mass <= 15 for mass in masses)
    assert masses[0] != masses[1]
    assert masses == [it.drawn["mass"] for it in again.iterations]
    for it in result.iterations:
        assert it.results["above_6000"] == pytest.approx(
            it.results["apogee"] - 6000
        )
    assert result.recorded[-1].name == "above_6000"


def test_a_study_flown_in_parallel_is_the_same_as_in_serial(flown):
    parallel = run_study(
        _request(parallel=True, workers=2), report=_quiet
    )
    assert parallel.workers == 2
    assert parallel.iterations == flown.iterations
    assert parallel.files == flown.files
