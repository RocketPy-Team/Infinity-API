import copy

import pytest
from pydantic import ValidationError

from engine.models.sub.tanks import MotorTank
from engine.specs.motor import REQUIRED_BY_KIND, MotorSpec
from tests.unit.test_specs.calisto import CALISTO_CASE

SOLID = CALISTO_CASE["motor"]

TANK = {
    "name": "Oxidizer tank",
    "geometry": [[[0.0, 0.3], 0.05]],
    "flux_time": [0.0, 3.9],
    "position": 1.0,
    "gas": {"name": "gas", "density": 1.2},
    "liquid": {"name": "liquid", "density": 1000.0},
    "tank_kind": "MASS",
    "liquid_mass": 1.5,
    "gas_mass": 0.001,
}

_DRY = {
    "dry_mass": 1.0,
    "dry_inertia": [0.1, 0.1, 0.01],
    "center_of_dry_mass_position": 0.5,
}
_GRAINS = {
    key: SOLID[key]
    for key in SOLID
    if key.startswith("grain") or key == "grains_center_of_mass_position"
}
_THRUST = {"thrust_source": [[0.0, 1000.0], [3.0, 1000.0]]}

EXAMPLES = {
    "SOLID": SOLID,
    "HYBRID": {
        "motor_kind": "HYBRID",
        "nozzle_radius": 0.03,
        "throat_radius": 0.012,
        "tanks": [TANK],
        **_THRUST,
        **_DRY,
        **_GRAINS,
    },
    "LIQUID": {
        "motor_kind": "LIQUID",
        "nozzle_radius": 0.03,
        "tanks": [TANK],
        **_THRUST,
        **_DRY,
    },
    "GENERIC": {
        "motor_kind": "GENERIC",
        "nozzle_radius": 0.03,
        "burn_time": 3.0,
        "chamber_radius": 0.05,
        "chamber_height": 0.5,
        "chamber_position": 0.3,
        "propellant_initial_mass": 2.5,
        **_THRUST,
    },
}


def _round_trips(spec: MotorSpec) -> None:
    dumped = spec.model_dump(mode="json")
    again = MotorSpec.model_validate(dumped)
    assert again == spec
    assert again.model_dump(mode="json") == dumped


@pytest.mark.parametrize("kind", EXAMPLES)
def test_a_motor_of_every_kind_parses_and_round_trips(kind):
    spec = MotorSpec.model_validate(EXAMPLES[kind])
    assert spec.motor_kind == kind
    _round_trips(spec)


def test_the_tanks_are_the_engines_motor_tanks():
    spec = MotorSpec.model_validate(EXAMPLES["LIQUID"])
    assert isinstance(spec.tanks[0], MotorTank)
    assert spec.tanks[0].position == 1.0


@pytest.mark.parametrize(
    "kind, field",
    [
        (kind, field)
        for kind, fields in REQUIRED_BY_KIND.items()
        for field in fields
    ],
)
def test_each_kind_needs_its_required_fields(kind, field):
    data = {k: v for k, v in EXAMPLES[kind].items() if k != field}
    with pytest.raises(ValidationError, match=f"{kind} motor needs.*{field}"):
        MotorSpec.model_validate(data)


@pytest.mark.parametrize("kind", ["HYBRID", "LIQUID"])
def test_empty_tanks_count_as_none(kind):
    data = {**EXAMPLES[kind], "tanks": []}
    with pytest.raises(ValidationError, match="needs tanks"):
        MotorSpec.model_validate(data)


@pytest.mark.parametrize("field", ["thrust_source", "nozzle_radius"])
def test_every_kind_needs_a_thrust_curve_and_a_nozzle(field):
    data = {k: v for k, v in EXAMPLES["GENERIC"].items() if k != field}
    with pytest.raises(ValidationError, match=field):
        MotorSpec.model_validate(data)


def test_the_generic_motor_has_rocketpys_dry_defaults():
    spec = MotorSpec.model_validate(EXAMPLES["GENERIC"])
    assert spec.dry_mass is None
    assert spec.dry_inertia is None
    assert spec.center_of_dry_mass_position is None


def test_rocketpys_defaults():
    spec = MotorSpec.model_validate(SOLID)
    assert spec.thrust_from.kind == "typed"
    assert spec.nozzle_position == 0
    assert spec.throat_radius == 0.01
    assert spec.reshape_thrust_curve is False
    assert spec.interpolation_method == "linear"
    assert spec.coordinate_system_orientation == (
        "nozzle_to_combustion_chamber"
    )
    assert spec.reference_pressure is None
    assert spec.only_radial_burn is None


@pytest.mark.parametrize("burn_time", [3.9, [0.5, 3.9]])
def test_the_burn_time_is_a_number_or_a_start_and_out_pair(burn_time):
    spec = MotorSpec.model_validate({**SOLID, "burn_time": burn_time})
    _round_trips(spec)


@pytest.mark.parametrize("burn_time", [[3.9, 0.5], [-1.0, 3.9], 0, [1, 2, 3]])
def test_a_burn_time_that_cannot_be_is_rejected(burn_time):
    with pytest.raises(ValidationError):
        MotorSpec.model_validate({**SOLID, "burn_time": burn_time})


@pytest.mark.parametrize(
    "dry_inertia", [[0.1, 0.1, 0.01], [0.1, 0.1, 0.01, 0.001, 0.0, 0.0]]
)
def test_the_dry_inertia_has_three_or_six_values(dry_inertia):
    spec = MotorSpec.model_validate({**SOLID, "dry_inertia": dry_inertia})
    assert len(spec.dry_inertia) == len(dry_inertia)
    _round_trips(spec)


@pytest.mark.parametrize("dry_inertia", [[0.1, 0.1], [0.1, 0.1, 0.01, 0.0]])
def test_a_dry_inertia_of_another_length_is_rejected(dry_inertia):
    with pytest.raises(ValidationError):
        MotorSpec.model_validate({**SOLID, "dry_inertia": dry_inertia})


@pytest.mark.parametrize(
    "thrust_from",
    [
        {"kind": "file", "name": "Cesaroni_M1670.eng"},
        {
            "kind": "thrustcurve",
            "id": "5f4294d20002e900000006b1",
            "designation": "M1670",
        },
        {"kind": "constant", "thrust": 2200.0},
        {"kind": "typed"},
    ],
    ids=lambda thrust_from: thrust_from["kind"],
)
def test_where_the_thrust_came_from(thrust_from):
    spec = MotorSpec.model_validate({**SOLID, "thrust_from": thrust_from})
    assert spec.thrust_from.kind == thrust_from["kind"]
    _round_trips(spec)


def test_an_unknown_thrust_source_kind_is_rejected():
    with pytest.raises(ValidationError):
        MotorSpec.model_validate(
            {**SOLID, "thrust_from": {"kind": "url", "name": "x"}}
        )


def test_reshape_is_false_or_a_burn_time_and_impulse_pair():
    spec = MotorSpec.model_validate(
        {**SOLID, "reshape_thrust_curve": [3.5, 9000.0]}
    )
    assert spec.reshape_thrust_curve == (3.5, 9000.0)


@pytest.mark.parametrize("reshape", [True, [1.0]])
def test_another_reshape_is_rejected(reshape):
    with pytest.raises(ValidationError):
        MotorSpec.model_validate({**SOLID, "reshape_thrust_curve": reshape})


def test_an_unknown_motor_kind_is_rejected():
    with pytest.raises(ValidationError):
        MotorSpec.model_validate({**SOLID, "motor_kind": "HYBRID_SOLID"})


@pytest.mark.parametrize(
    "data",
    [
        {**SOLID, "name": "Pro75M1670"},
        {**SOLID, "thrust_from": {"kind": "typed", "by": "me"}},
    ],
    ids=["motor", "thrust_from"],
)
def test_an_unknown_field_is_rejected(data):
    with pytest.raises(ValidationError, match="Extra inputs"):
        MotorSpec.model_validate(copy.deepcopy(data))


# ---- tanks ----

_SHAPELESS_TANK = {
    key: value for key, value in TANK.items() if key != "geometry"
}


@pytest.mark.parametrize(
    "changes",
    [
        {"tank_shape": "CYLINDER", "radius": 0.05, "height": 0.6},
        {
            "tank_shape": "CYLINDER",
            "radius": 0.05,
            "height": 0.6,
            "spherical_caps": True,
        },
        {"tank_shape": "SPHERE", "radius": 0.1},
        {"tank_shape": "PROFILE", "profile": [[0.2, 0.02], [0.3, 0.05]]},
        {"geometry": [[[0.0, 0.3], 0.05]]},
        {
            "tank_shape": "SPHERE",
            "radius": 0.1,
            "liquid_mass": [[0.0, 1.5], [3.0, 0.5]],
            "gas_mass": [[0.0, 0.001], [3.0, 0.002]],
            "temperature": [[0.0, 280.0], [3.0, 300.0]],
            "pressure": 5e6,
            "liquid": {
                "name": "n2o",
                "density": [
                    [250, 1e5, 1100],
                    [330, 1e5, 860],
                    [290, 6e6, 990],
                ],
            },
            "tables_from": {
                "liquid_mass": "mass.csv",
                "liquid.density": "n2o.csv",
            },
        },
    ],
    ids=["cylinder", "caps", "sphere", "profile", "geometry", "tables"],
)
def test_a_tank_of_every_shape_and_table_round_trips(changes):
    data = {**EXAMPLES["LIQUID"], "tanks": [{**_SHAPELESS_TANK, **changes}]}
    spec = MotorSpec.model_validate(data)
    _round_trips(spec)
    tank = spec.tanks[0]
    for name, value in changes.items():
        dumped = spec.model_dump(mode="json")["tanks"][0][name]
        assert (
            dumped
            == MotorSpec.model_validate(
                {
                    **data,
                    "tanks": [
                        {
                            **_SHAPELESS_TANK,
                            name: dumped,
                            **{k: v for k, v in changes.items() if k != name},
                        }
                    ],
                }
            ).model_dump(mode="json")["tanks"][0][name]
        )
    assert tank.geometry == (
        [((0.0, 0.3), 0.05)] if "geometry" in changes else None
    )


def test_a_tank_without_a_shape_parses_and_the_builder_refuses_it():
    spec = MotorSpec.model_validate(
        {**EXAMPLES["LIQUID"], "tanks": [_SHAPELESS_TANK]}
    )
    tank = spec.tanks[0]
    assert tank.geometry is None and tank.tank_shape is None
    assert tank.spherical_caps is False
    assert tank.tables_from == {}


@pytest.mark.parametrize(
    "changes",
    [
        {"tank_shape": "CUBE"},
        {"radius": 0},
        {"height": -1},
        {"liquid_mass": [[0.0, 1.0, 2.0]]},
        {"liquid": {"name": "n2o", "density": [[250, 1e5]]}},
        {"profile": [[0.0]]},
    ],
)
def test_a_tank_value_that_cannot_be_is_rejected(changes):
    with pytest.raises(ValidationError):
        MotorSpec.model_validate(
            {
                **EXAMPLES["LIQUID"],
                "tanks": [{**_SHAPELESS_TANK, **changes}],
            }
        )


# ---- a thrust given as an expression ----

EXPRESSION = {"kind": "expression", "text": "2000 * exp(-t / 3)"}


def _errors(data: dict) -> list[dict]:
    with pytest.raises(ValidationError) as caught:
        MotorSpec.model_validate(data)
    return caught.value.errors()


@pytest.mark.parametrize("kind", EXAMPLES)
def test_a_thrust_expression_needs_no_points(kind):
    spec = MotorSpec.model_validate(
        {
            **EXAMPLES[kind],
            "thrust_source": [],
            "thrust_from": EXPRESSION,
            "burn_time": 3.0,
        }
    )
    assert spec.thrust_from.kind == "expression"
    assert spec.thrust_from.text == EXPRESSION["text"]
    assert spec.thrust_source == []
    _round_trips(spec)


def test_points_beside_a_thrust_expression_are_kept_but_not_needed():
    spec = MotorSpec.model_validate(
        {**SOLID, "thrust_from": EXPRESSION, "burn_time": 3.0}
    )
    assert spec.thrust_source == [tuple(row) for row in SOLID["thrust_source"]]


@pytest.mark.parametrize(
    "thrust_from",
    [
        None,
        {"kind": "typed"},
        {"kind": "file", "name": "M1670.eng"},
        {"kind": "constant", "thrust": 1000.0},
        {"kind": "thrustcurve", "id": "x", "designation": "M1670"},
    ],
    ids=lambda thrust_from: (thrust_from or {"kind": "left out"})["kind"],
)
def test_every_other_source_needs_points(thrust_from):
    data = {**SOLID, "thrust_source": []}
    if thrust_from is not None:
        data["thrust_from"] = thrust_from
    (error,) = _errors(data)
    # As ``Field(min_length=1)`` said it before.
    assert error["loc"] == ("thrust_source",)
    assert error["type"] == "too_short"


def test_a_thrust_expression_needs_a_burn_time():
    data = {k: v for k, v in SOLID.items() if k != "burn_time"}
    (error,) = _errors({**data, "thrust_from": EXPRESSION})
    assert error["loc"] == ("burn_time",)
    assert error["type"] == "missing"
    assert error["msg"] == (
        "A thrust given as an expression needs a burn time: RocketPy reads "
        "the expression over the burn, from its start to its end. Give the "
        "burn time."
    )


def test_a_thrust_expression_with_neither_points_nor_burn_time():
    data = {k: v for k, v in SOLID.items() if k != "burn_time"}
    errors = _errors({**data, "thrust_source": [], "thrust_from": EXPRESSION})
    assert [error["loc"] for error in errors] == [("burn_time",)]


@pytest.mark.parametrize(
    "text, said",
    [
        ("x * 2", "uses 'x', which is not known"),
        ("2 t", "cannot be read at character 3"),
        ("", "Write the thrust as an expression of t"),
        ("t" * 501, "501 characters long"),
        ("__import__('os').system('ls')", "an attribute"),
    ],
)
def test_a_thrust_expression_that_cannot_be_read_is_rejected(text, said):
    (error,) = _errors(
        {
            **SOLID,
            "thrust_from": {"kind": "expression", "text": text},
            "burn_time": 3.0,
        }
    )
    assert error["loc"] == ("thrust_from", "expression", "text")
    assert error["type"] == "value_error"
    assert said in str(error["ctx"]["error"])


def test_a_thrust_expression_keeps_its_text_as_written():
    spec = MotorSpec.model_validate(
        {
            **SOLID,
            "thrust_from": {"kind": "expression", "text": " 2 * t "},
        }
    )
    assert spec.thrust_from.text == " 2 * t "


# ---- tanks: a number, a table or a formula ----

from engine.models.sub.tanks import Formula  # noqa: E402
from engine.specs.case import (  # noqa: E402
    FlightCase,
    problems_from_validation,
)

_TIMED = {
    "number": 1.5,
    "table": [[0.0, 1.5], [3.0, 0.5]],
    "formula": {"expression": " 1.5 - t / 3 "},
}
_DENSITIES = {
    "number": 1000.0,
    "table": [[250, 1e5, 1100], [330, 1e5, 860], [290, 6e6, 990]],
    "formula": {"expression": "1000 - 0.5 * (T - 273.15) + p / 1e6"},
}
_KINDS = {"number": float, "table": list, "formula": Formula}


def _liquid(**changes) -> dict:
    return {
        **copy.deepcopy(EXAMPLES["LIQUID"]),
        "tanks": [{**copy.deepcopy(TANK), **changes}],
    }


@pytest.mark.parametrize("form", _TIMED)
@pytest.mark.parametrize(
    "field",
    ["liquid_mass", "temperature", "pressure", "liquid_mass_flow_rate_out"],
)
def test_a_timed_field_is_a_number_a_table_or_a_formula(field, form):
    spec = MotorSpec.model_validate(_liquid(**{field: _TIMED[form]}))
    value = getattr(spec.tanks[0], field)
    assert isinstance(value, _KINDS[form])
    _round_trips(spec)
    dumped = spec.model_dump(mode="json")["tanks"][0][field]
    if form == "formula":
        # Kept as written, the spaces around it too.
        assert value.expression == " 1.5 - t / 3 "
        assert dumped == {"expression": " 1.5 - t / 3 "}


@pytest.mark.parametrize("form", _DENSITIES)
@pytest.mark.parametrize("fluid", ["liquid", "gas"])
def test_a_density_is_a_number_a_table_or_a_formula(fluid, form):
    data = _liquid(**{fluid: {"name": fluid, "density": _DENSITIES[form]}})
    spec = MotorSpec.model_validate(data)
    density = getattr(spec.tanks[0], fluid).density
    assert isinstance(density, _KINDS[form])
    _round_trips(spec)
    if form == "formula":
        dumped = spec.model_dump(mode="json")["tanks"][0][fluid]["density"]
        assert dumped == _DENSITIES["formula"]


def _case_problems(motor: dict):
    data = {**copy.deepcopy(CALISTO_CASE), "motor": motor}
    with pytest.raises(ValidationError) as caught:
        FlightCase.model_validate(data)
    return caught.value, problems_from_validation(caught.value, data)


@pytest.mark.parametrize(
    "changes, loc, field, words",
    [
        (
            {"liquid_mass_flow_rate_out": {"expression": "0.4 * (t"}},
            ("motor", "tanks", 0, "liquid_mass_flow_rate_out"),
            "tanks.0.liquid_mass_flow_rate_out",
            "Tank 1: the expression of the liquid mass flow rate out cannot "
            "be read at character 7 ('('): '(' was never closed.",
        ),
        (
            {"temperature": {"expression": ""}},
            ("motor", "tanks", 0, "temperature"),
            "tanks.0.temperature",
            "Tank 1: the expression of the temperature is empty: write it "
            "with t (the time in s), such as 0.5 * exp(-t / 2).",
        ),
        (
            {"liquid": {"name": "n2o", "density": {"expression": "1000 - t"}}},
            ("motor", "tanks", 0, "liquid", "density"),
            "tanks.0.liquid.density",
            "Tank 1: the expression of the liquid's density uses 't' (the "
            "time in s), which it cannot depend on. It can use T (the "
            "temperature in K) and p (the pressure in Pa), numbers,",
        ),
        (
            {"gas": {"name": "n2", "density": {"expression": "os.system"}}},
            ("motor", "tanks", 0, "gas", "density"),
            "tanks.0.gas.density",
            "Tank 1: the expression of the gas's density uses 'os.system': "
            "an attribute (a name after a dot) is not allowed.",
        ),
        (
            {"liquid_mass": {"expression": "1.5 - T"}},
            ("motor", "tanks", 0, "liquid_mass"),
            "tanks.0.liquid_mass",
            "Tank 1: the expression of the liquid mass uses 'T' (the "
            "temperature in K), which it cannot depend on. It can use t (the "
            "time in s), numbers,",
        ),
    ],
)
def test_a_formula_that_cannot_be_read_is_placed_on_its_field(
    changes, loc, field, words
):
    error, problems = _case_problems(_liquid(**changes))
    assert [e["loc"] for e in error.errors()] == [loc]
    (found,) = problems
    assert (found.stage, found.field) == ("motor", field)
    assert found.message.startswith(words)


@pytest.mark.parametrize(
    "value",
    [
        {"expression": 5},
        {"text": "1.5 - t"},
        {"expression": "1.5 - t", "unit": "kg"},
        "1.5 - t",
    ],
    ids=["not text", "misnamed", "extra field", "bare text"],
)
def test_a_formula_given_wrong_is_placed_on_its_field(value):
    _, problems = _case_problems(_liquid(liquid_mass=value))
    assert [found.field for found in problems] == ["tanks.0.liquid_mass"]
    assert problems[0].message == (
        "Tank 1: the liquid mass must be a number, a table of (time in s, "
        "value) rows, or an expression of t (the time in s)."
    )


def test_a_density_given_wrong_is_placed_on_its_field():
    _, problems = _case_problems(
        _liquid(liquid={"name": "n2o", "density": {"expression": None}})
    )
    assert [found.field for found in problems] == ["tanks.0.liquid.density"]
    assert problems[0].message.startswith(
        "Tank 1: the liquid's density must be a number in kg/m^3, a table"
    )
    assert problems[0].message.endswith(
        "or an expression of T (the temperature in K) and p (the pressure in "
        "Pa)."
    )
