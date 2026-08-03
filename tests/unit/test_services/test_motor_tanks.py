"""Positive-path tank builds: every TankKind constructs a live RocketPy tank.

The route tests only ever exercised tank specs at the pydantic layer; the
pydantic->RocketPy seam (Fluid conversion, kind dispatch) had no coverage —
which hid a crash on the very first real build.
"""

import pytest

from engine.models.motor import MotorModel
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
