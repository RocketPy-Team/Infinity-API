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
