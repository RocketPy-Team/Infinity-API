"""Positive-path tank builds: every TankKind constructs a live RocketPy tank.

The route tests only ever exercised tank specs at the pydantic layer; the
pydantic->RocketPy seam (Fluid conversion, kind dispatch) had no coverage —
which hid a crash on the very first real build.
"""

import pytest

from engine.exceptions import EngineValidationError
from engine.models.motor import MotorModel
from engine.services.flight import FlightService
from engine.services.motor import MotorService

# Mirrors the frontend TankEditor defaults: self-consistent so it must build
# (2.36 L cylinder, 1.5 L liquid + ~0.83 L gas, zero net flows).
BASE_TANK = {
    "name": "Tank 1",
    "geometry": [[[0.0, 0.3], 0.05]],
    "flux_time": [0.0, 3.9],
    "position": 0.0,
    "discretize": 100,
    "gas": {"name": "gas", "density": 1.2},
    "liquid": {"name": "liquid", "density": 1000.0},
}

KIND_FIELDS = {
    "MASS_FLOW": {
        "gas_mass_flow_rate_in": 0.0,
        "gas_mass_flow_rate_out": 0.0,
        "liquid_mass_flow_rate_in": 0.0,
        "liquid_mass_flow_rate_out": 0.0,
        "initial_liquid_mass": 1.5,
        "initial_gas_mass": 0.001,
    },
    "LEVEL": {"liquid_height": 0.15},
    "MASS": {"liquid_mass": 1.5, "gas_mass": 0.001},
    "ULLAGE": {"ullage": 0.001},
}


def _liquid_motor_with(tank: dict) -> MotorModel:
    return MotorModel(
        thrust_source=[[0.0, 0.0], [1.0, 100.0]],
        burn_time=1.0,
        nozzle_radius=0.01,
        dry_mass=1.0,
        dry_inertia=[0.1, 0.1, 0.1],
        center_of_dry_mass_position=0.0,
        motor_kind="LIQUID",
        tanks=[tank],
    )


@pytest.mark.parametrize("kind", sorted(KIND_FIELDS))
def test_every_tank_kind_builds_a_live_rocketpy_tank(kind):
    tank = {**BASE_TANK, "tank_kind": kind, **KIND_FIELDS[kind]}
    service = MotorService.from_motor_model(_liquid_motor_with(tank))
    built = service.motor.positioned_tanks
    assert len(built) == 1
    assert built[0]["tank"].name == "Tank 1"


# ---- shapes and tables, through the same helpers as the builder ----

SHAPES = {
    "CYLINDER": {"tank_shape": "CYLINDER", "radius": 0.05, "height": 0.6},
    "CAPS": {
        "tank_shape": "CYLINDER",
        "radius": 0.05,
        "height": 0.6,
        "spherical_caps": True,
    },
    "SPHERE": {"tank_shape": "SPHERE", "radius": 0.1},
    "PROFILE": {
        "tank_shape": "PROFILE",
        "profile": [[0.0, 0.03], [0.1, 0.05], [0.5, 0.05], [0.6, 0.03]],
    },
}
_NO_GEOMETRY = {k: v for k, v in BASE_TANK.items() if k != "geometry"}


@pytest.mark.parametrize("shape", sorted(SHAPES))
def test_every_shape_builds_in_the_older_service(shape):
    tank = {
        **_NO_GEOMETRY,
        **SHAPES[shape],
        **KIND_FIELDS["MASS"],
        "tank_kind": "MASS",
    }
    built = MotorService.from_motor_model(_liquid_motor_with(tank))
    (positioned,) = built.motor.positioned_tanks
    assert positioned["tank"].liquid_mass(0) == pytest.approx(1.5)


def test_tables_build_in_the_older_service():
    tank = {
        **_NO_GEOMETRY,
        **SHAPES["CYLINDER"],
        "tank_kind": "MASS",
        "liquid_mass": [[0.0, 1.5], [3.9, 0.5]],
        "gas_mass": 0.001,
        "temperature": [[0.0, 280.0], [3.9, 300.0]],
        "pressure": 5e6,
        "liquid": {
            "name": "n2o",
            "density": [
                [250.0, 1e5, 1100.0],
                [250.0, 6e6, 1106.0],
                [330.0, 1e5, 860.0],
                [330.0, 6e6, 866.0],
            ],
        },
    }
    built = MotorService.from_motor_model(_liquid_motor_with(tank))
    rocketpy_tank = built.motor.positioned_tanks[0]["tank"]
    assert rocketpy_tank.liquid_mass(3.9) == pytest.approx(0.5)
    assert rocketpy_tank.temperature(3.9) == pytest.approx(300.0)


@pytest.mark.parametrize(
    "changes, words",
    [
        ({"geometry": None}, "Tank 1: give it a shape"),
        (
            {"geometry": [[[0.0, 0.3], 0.05], [[0.0, 0.3], 0.04]]},
            "duplicate geometry",
        ),
        (
            {"geometry": [[[0.0, 0.3], 0.05], [[0.5, 0.8], 0.05]]},
            "Tank 1: its geometry has a gap",
        ),
        ({"tank_shape": "SPHERE"}, "Tank 1: a sphere needs its radius."),
        (
            {"tank_kind": "MASS", "liquid_mass": [[0.0, 1.5]]},
            "Tank 1: the table of its liquid mass needs at least two rows",
        ),
    ],
)
def test_what_the_tank_checks_refuse_is_an_engine_validation_error(
    changes, words
):
    tank = {**BASE_TANK, **KIND_FIELDS["MASS"], "tank_kind": "MASS"}
    tank.update(changes)
    with pytest.raises(EngineValidationError, match=words):
        MotorService.from_motor_model(_liquid_motor_with(tank))


def test_what_rocketpy_refuses_is_raised_as_before():
    tank = {
        **BASE_TANK,
        "tank_kind": "MASS",
        "liquid_mass": 50.0,
        "gas_mass": 0.001,
    }
    with pytest.raises(ValueError, match="overfilled"):
        MotorService.from_motor_model(_liquid_motor_with(tank))


@pytest.mark.parametrize("shape", sorted(SHAPES))
def test_a_tank_read_back_from_rocketpy_builds_the_same_tank(shape):
    """``FlightService._extract_tanks``, as an imported flight is read."""
    tank = {
        **_NO_GEOMETRY,
        **SHAPES[shape],
        "tank_kind": "MASS",
        "liquid_mass": [[0.0, 1.5], [3.9, 0.5]],
        "gas_mass": 0.001,
    }
    motor = MotorService.from_motor_model(_liquid_motor_with(tank)).motor
    (read,) = FlightService._extract_tanks(motor)
    if shape == "PROFILE":
        # Read back as its one stretch, with the radius at its middle.
        assert read.tank_shape is None and len(read.geometry) == 1
    else:
        assert read.tank_shape == tank["tank_shape"]
        assert read.radius == tank["radius"]
        assert read.spherical_caps == tank.get("spherical_caps", False)
        again = MotorService.from_motor_model(
            _liquid_motor_with(read.model_dump(mode="json"))
        ).motor.positioned_tanks[0]["tank"]
        original = motor.positioned_tanks[0]["tank"]
        assert again.geometry.total_volume == pytest.approx(
            original.geometry.total_volume
        )
        for time in (0.0, 1.0, 3.9):
            assert again.liquid_mass(time) == pytest.approx(
                original.liquid_mass(time)
            )
    assert read.liquid_mass[0] == (0.0, 1.5)
    assert read.gas_mass == 0.001
    assert read.temperature == 273.15 and read.pressure == 101325.0


def test_a_density_table_is_read_back_as_its_rows():
    rows = [
        (250.0, 1e5, 1100.0),
        (250.0, 6e6, 1106.0),
        (330.0, 1e5, 860.0),
        (330.0, 6e6, 866.0),
    ]
    tank = {
        **BASE_TANK,
        "tank_kind": "MASS",
        "liquid_mass": 1.2,
        "gas_mass": 0.001,
        "liquid": {"name": "n2o", "density": rows},
        "temperature": 290.0,
        "pressure": 3e6,
    }
    motor = MotorService.from_motor_model(_liquid_motor_with(tank)).motor
    (read,) = FlightService._extract_tanks(motor)
    assert sorted(read.liquid.density) == sorted(rows)
    assert read.gas.density == 1.2
