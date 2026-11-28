"""A tank's quantities and densities given as formulas: built as RocketPy
builds the same tank given as tables sampled from them, read before the
build, and refused on their field where they have no value."""

import copy

import numpy as np
import pytest

from engine.builders.expressions import OF_STATE, expression_function
from engine.builders.motor import build_motor
from engine.builders.tanks import (
    DEFAULT_PRESSURE,
    DEFAULT_TEMPERATURE,
    FORMULA_CHECKS,
    formula_times,
    rocketpy_tank,
    tank_problems,
    tank_warnings,
)
from engine.models.sub.tanks import MotorTank
from engine.specs.common import BuildError
from engine.specs.motor import MotorSpec
from tests.unit.test_builders.test_motor import LIQUID

_BASE = {
    "name": "Oxidizer tank",
    "geometry": [[[0.0, 0.3], 0.05]],
    "flux_time": [0.0, 3.0],
    "position": 1.0,
    "discretize": 60,
    "gas": {"name": "nitrogen", "density": 1.2},
    "liquid": {"name": "nitrous oxide", "density": 1000.0},
}
_MASS_FLOW = {
    "tank_kind": "MASS_FLOW",
    "initial_liquid_mass": 1.5,
    "initial_gas_mass": 0.001,
    "liquid_mass_flow_rate_in": 0.0,
    "gas_mass_flow_rate_in": 0.0,
    "gas_mass_flow_rate_out": 0.0,
}

# Each kind of tank, and the formulas it is given.
KINDS = {
    "MASS_FLOW": (
        _MASS_FLOW,
        {"liquid_mass_flow_rate_out": "0.6 * exp(-t / 2)"},
    ),
    "MASS": (
        {"tank_kind": "MASS"},
        {"liquid_mass": "1.5 - 0.4 * t", "gas_mass": "0.001 + 0.0002 * t"},
    ),
    "LEVEL": ({"tank_kind": "LEVEL"}, {"liquid_height": "0.25 - 0.06 * t"}),
    "ULLAGE": ({"tank_kind": "ULLAGE"}, {"ullage": "2e-4 + 5e-4 * t"}),
}
# What a tank is compared on, at times inside and outside its flux time.
_CURVES = (
    "liquid_mass",
    "gas_mass",
    "fluid_mass",
    "liquid_height",
    "liquid_volume",
    "gas_volume",
    "net_mass_flow_rate",
    "center_of_mass",
    "inertia",
)
_TIMES = np.linspace(-0.5, 3.5, 81)


def _tank(**changes) -> MotorTank:
    return MotorTank.model_validate({**copy.deepcopy(_BASE), **changes})


def _formulas(formulas: dict) -> dict:
    return {name: {"expression": text} for name, text in formulas.items()}


def _tables(formulas: dict, discretize: int) -> dict:
    """The formulas as tables sampled where RocketPy reads them."""
    times = np.linspace(0.0, 3.0, discretize)
    return {
        name: [[float(t), expression_function(text)(float(t))] for t in times]
        for name, text in formulas.items()
    }


def _same(a, b) -> None:
    for name in _CURVES:
        left = np.asarray(getattr(a, name)(_TIMES), dtype=float)
        right = np.asarray(getattr(b, name)(_TIMES), dtype=float)
        np.testing.assert_allclose(left, right, rtol=1e-12, atol=1e-15)


@pytest.mark.parametrize("kind", KINDS)
def test_each_kind_of_tank_is_built_as_from_tables_sampled_from_it(kind):
    fields, formulas = KINDS[kind]
    formula = _tank(**fields, **_formulas(formulas))
    table = _tank(**fields, **_tables(formulas, _BASE["discretize"]))
    assert tank_problems(formula, 0) == []
    assert tank_warnings(formula, 0) == []
    _same(rocketpy_tank(formula), rocketpy_tank(table))


def test_a_state_and_a_density_of_it_are_built_as_rocketpy_reads_them():
    formulas = {"temperature": "290 - 5 * t", "pressure": "5e6 - 6e5 * t"}
    density = "1200 - 1.5 * (T - 273.15) + p * 1e-6"
    gas = "p / (296.8 * T)"
    tank = _tank(
        **KINDS["MASS"][0],
        **_formulas(KINDS["MASS"][1]),
        **_formulas(formulas),
        liquid={"name": "n2o", "density": {"expression": density}},
        gas={"name": "n2", "density": {"expression": gas}},
    )
    assert tank_problems(tank, 0) == []
    assert tank_warnings(tank, 0) == []
    built = rocketpy_tank(tank)

    times = np.linspace(0.0, 3.0, _BASE["discretize"])
    temperatures = 290 - 5 * times
    pressures = 5e6 - 6e5 * times
    for fluid, text in (("liquid", density), ("gas", gas)):
        over_time = getattr(built, fluid).get_time_variable_density(
            built.temperature, built.pressure
        )
        expected = expression_function(text, OF_STATE)(temperatures, pressures)
        np.testing.assert_allclose(over_time(times), expected, rtol=1e-12)
    # The liquid's volume is its mass over that density.
    np.testing.assert_allclose(
        built.liquid_volume(times),
        built.liquid_mass(times)
        / (1200 - 1.5 * (temperatures - 273.15) + pressures * 1e-6),
        rtol=1e-9,
    )

    # The same tank, its state and density given as tables sampled from
    # the formulas, as far as a table of a density can be: on a grid of
    # every temperature at every pressure, read linearly, it is exact for
    # a density linear in each.
    grid = [
        [T, p, 1200 - 1.5 * (T - 273.15) + p * 1e-6]
        for T in (250.0, 300.0)
        for p in (1e6, 6e6)
    ]
    table = _tank(
        **KINDS["MASS"][0],
        **_formulas(KINDS["MASS"][1]),
        **_tables(formulas, _BASE["discretize"]),
        liquid={"name": "n2o", "density": grid},
    )
    np.testing.assert_allclose(
        built.liquid_volume(_TIMES),
        rocketpy_tank(table).liquid_volume(_TIMES),
        rtol=1e-9,
    )


def test_a_density_formula_without_a_state_is_read_at_rocketpy_defaults():
    tank = _tank(
        **KINDS["MASS"][0],
        **_formulas(KINDS["MASS"][1]),
        liquid={"name": "n2o", "density": {"expression": "4 * T + p / 1e5"}},
    )
    assert tank_problems(tank, 0) == []
    built = rocketpy_tank(tank)
    density = 4 * DEFAULT_TEMPERATURE + DEFAULT_PRESSURE / 1e5
    np.testing.assert_allclose(
        built.liquid_volume(_TIMES), built.liquid_mass(_TIMES) / density
    )
    warnings = {found.field: found.message for found in tank_warnings(tank, 0)}
    assert warnings == {
        "tanks.0.temperature": (
            "Tank 1: the density of the liquid is an expression of the "
            "temperature (T), but the tank gives no temperature: RocketPy "
            "reads it at 273.15 K."
        ),
        "tanks.0.pressure": (
            "Tank 1: the density of the liquid is an expression of the "
            "pressure (p), but the tank gives no pressure: RocketPy reads it "
            "at 101325 Pa."
        ),
    }


def test_a_density_formula_of_no_state_needs_none():
    tank = _tank(
        **KINDS["MASS"][0],
        liquid_mass=1.5,
        gas_mass=0.001,
        liquid={"name": "n2o", "density": {"expression": "1000 + 0 * pi"}},
        gas={"name": "n2", "density": {"expression": "1.2 + T / 1e6"}},
    )
    fields = [found.field for found in tank_warnings(tank, 0)]
    assert fields == ["tanks.0.temperature"]


def test_a_formula_has_no_table_to_cover_the_flux_time():
    """A table that ends inside the flux time is warned of; a formula,
    which has a value over all of it, is not."""
    fields, formulas = KINDS["MASS_FLOW"]
    short = {"liquid_mass_flow_rate_out": [[0.0, 0.4], [2.0, 0.4]]}
    assert [f.field for f in tank_warnings(_tank(**fields, **short), 0)] == [
        "tanks.0.liquid_mass_flow_rate_out"
    ]
    assert tank_warnings(_tank(**fields, **_formulas(formulas)), 0) == []


def test_a_formula_is_read_where_rocketpy_reads_it_and_between():
    tank = _tank(**KINDS["LEVEL"][0], **_formulas(KINDS["LEVEL"][1]))
    times = formula_times(tank)
    assert times[0] == 0.0 and times[-1] == 3.0
    assert np.all(np.diff(times) > 0)
    for t in np.linspace(0.0, 3.0, _BASE["discretize"]):
        assert np.isclose(times, t).any()
    assert len(times) >= FORMULA_CHECKS


# ---- what is refused ----


def _problems(**changes):
    return [
        (found.field, found.message)
        for found in tank_problems(_tank(**changes), 0)
    ]


@pytest.mark.parametrize(
    "changes, field, message",
    [
        (
            {**_MASS_FLOW, "liquid_mass_flow_rate_out": "0.4 / (t - 3)"},
            "liquid_mass_flow_rate_out",
            "Tank 1: the expression of the liquid mass flow rate out has no "
            "value at t = 3 s: division by zero. Change it so that it has "
            "a value over the tank's flux time, from 0 s to 3 s.",
        ),
        (
            {"tank_kind": "MASS", "gas_mass": 0.001, "liquid_mass": "log(t)"},
            "liquid_mass",
            "Tank 1: the expression of the liquid mass has no value at t = 0 "
            "s: log(0) is not defined. Change it so that it has a value over "
            "the tank's flux time, from 0 s to 3 s.",
        ),
        (
            {"tank_kind": "LEVEL", "liquid_height": "sqrt(2 - t)"},
            "liquid_height",
            "Tank 1: the expression of the liquid height has no value at t = "
            "2.00503 s: sqrt(-0.00502513) is not defined. Change it so that "
            "it has a value over the tank's flux time, from 0 s to 3 s.",
        ),
        (
            {"tank_kind": "ULLAGE", "ullage": "exp(800 - t)"},
            "ullage",
            "Tank 1: the expression of the ullage has no value at t = "
            "0 s: exp(800) is too large. Change it so that it has "
            "a value over the tank's flux time, from 0 s to 3 s.",
        ),
        (
            {
                "tank_kind": "LEVEL",
                "liquid_height": 0.2,
                "temperature": "290 + 1e308 * 10",
            },
            "temperature",
            "Tank 1: the expression of the temperature has no value at t = "
            "0 s: it is infinite. Change it so that it has a value "
            "over the tank's flux time, from 0 s to 3 s.",
        ),
    ],
)
def test_a_quantity_with_no_value_over_the_flux_time_is_refused(
    changes, field, message
):
    changes = {
        name: (
            {"expression": value}
            if isinstance(value, str) and name != "tank_kind"
            else value
        )
        for name, value in changes.items()
    }
    assert _problems(**changes) == [(f"tanks.0.{field}", message)]


def _density(fluid: str, text: str, **state) -> dict:
    return {
        "tank_kind": "MASS",
        "liquid_mass": 1.5,
        "gas_mass": 0.001,
        fluid: {"name": fluid, "density": {"expression": text}},
        **{name: {"expression": value} for name, value in state.items()},
    }


@pytest.mark.parametrize(
    "changes, field, message",
    [
        (
            _density("liquid", "sqrt(T - 285)", temperature="280 + 10 * t"),
            "liquid.density",
            "Tank 1: the expression of the liquid's density has no value at "
            "280 K and 101325 Pa, the tank's temperature and pressure at 0 "
            "s: sqrt(-5) is not defined. Change it so that it has a value at "
            "the tank's temperature and pressure over the tank's flux time, "
            "from 0 s to 3 s. The tank gives no pressure, so RocketPy takes "
            "101325 Pa.",
        ),
        (
            _density(
                "gas",
                "p / (296.8 * T) - 100",
                temperature="290",
                pressure="5e6 + 1e6 * t",
            ),
            "gas.density",
            "Tank 1: the expression of the gas's density gives "
            f"{5e6 / (296.8 * 290) - 100:g} kg/m^3 at 290 K and 5e+06 Pa, "
            "the tank's temperature and pressure at 0 s: a density must be "
            "greater than zero. Change it so that it is above zero at the "
            "tank's temperature and pressure over the tank's flux time, from "
            "0 s to 3 s.",
        ),
        (
            _density("liquid", "1 / (T - 273.15)"),
            "liquid.density",
            "Tank 1: the expression of the liquid's density has no value at "
            "273.15 K and 101325 Pa, the tank's temperature and pressure at "
            "0 s: division by zero. Change it so that it has a value at the "
            "tank's temperature and pressure over the tank's flux time, from "
            "0 s to 3 s. The tank gives no temperature, so RocketPy takes "
            "273.15 K and no pressure, so RocketPy takes 101325 Pa.",
        ),
        (
            _density("liquid", "0 * T"),
            "liquid.density",
            "Tank 1: the expression of the liquid's density gives 0 kg/m^3 "
            "at 273.15 K and 101325 Pa, the tank's temperature and pressure "
            "at 0 s: a density must be greater than zero.",
        ),
    ],
)
def test_a_density_with_no_value_at_the_tanks_state_is_refused(
    changes, field, message
):
    ((found_field, found_message),) = _problems(**changes)
    assert found_field == f"tanks.0.{field}"
    assert found_message.startswith(message)


def test_a_density_is_read_once_the_state_has_a_value():
    """A temperature with no value is said on the temperature, not again
    on the density read at it."""
    changes = _density("liquid", "1000 + T", temperature="log(t)")
    assert [field for field, _ in _problems(**changes)] == [
        "tanks.0.temperature"
    ]


def test_a_formula_is_not_read_over_a_flux_time_that_is_refused():
    changes = {"tank_kind": "LEVEL", "liquid_height": {"expression": "1 / t"}}
    assert [
        field for field, _ in _problems(**changes, flux_time=[2.0, 1.0])
    ] == ["tanks.0.flux_time"]
    assert [field for field, _ in _problems(**changes, discretize=1)] == [
        "tanks.0.discretize"
    ]


def test_the_motor_builder_refuses_a_formula_on_its_field():
    motor = copy.deepcopy(LIQUID)
    motor["tanks"][0]["liquid_mass_flow_rate_out"] = {"expression": "1 / t"}
    with pytest.raises(BuildError) as error:
        build_motor(MotorSpec.model_validate(motor))
    (found,) = error.value.problems
    assert found.field == "tanks.0.liquid_mass_flow_rate_out"
    assert found.message.startswith(
        "Tank 1: the expression of the liquid mass flow rate out has no "
        "value at t = 0 s: division by zero."
    )


def test_rocketpys_own_refusals_stand_for_a_formula():
    """A formula that drains the tank below empty, or fills it over its
    top, is refused by RocketPy as the same table would be."""
    drained = copy.deepcopy(LIQUID)
    drained["tanks"][0]["liquid_mass_flow_rate_out"] = {"expression": "2 + t"}
    overfilled = copy.deepcopy(LIQUID)
    overfilled["tanks"][0] = {
        **_BASE,
        "tank_kind": "LEVEL",
        "liquid_height": {"expression": "0.25 + 0.1 * t"},
    }
    for motor in (drained, overfilled):
        with pytest.raises(BuildError) as error:
            build_motor(MotorSpec.model_validate(motor))
        (found,) = error.value.problems
        assert found.field == "tanks"
        assert found.message.startswith("Tank 1: ")
