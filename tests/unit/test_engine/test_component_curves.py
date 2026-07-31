"""Curve extraction for motor / rocket / environment (no flight solve needed)."""

from engine.models.environment import EnvironmentModel
from engine.models.motor import MotorModel
from engine.models.rocket import RocketModel
from engine.services.environment import EnvironmentService
from engine.services.motor import MotorService
from engine.services.rocket import RocketService


def test_motor_curves(flight_spec):
    service = MotorService.from_motor_model(
        MotorModel(**flight_spec["rocket"]["motor"])
    )
    names = {c.name for c in service.list_curves().curves}
    assert "thrust" in names
    curve = service.get_curve("thrust", max_points=50)
    assert curve.name == "thrust"
    assert 0 < curve.n_points <= 50
    assert len(curve.x) == len(curve.y) == curve.n_points


def test_rocket_curves(flight_spec):
    service = RocketService.from_rocket_model(
        RocketModel(**flight_spec["rocket"])
    )
    names = {c.name for c in service.list_curves().curves}
    # power_off_drag is a Mach-domain curve on the rocket
    assert "power_off_drag" in names
    curve = service.get_curve("power_off_drag", max_points=100)
    assert curve.x_label == "Mach"
    assert curve.n_points > 0


def test_environment_curves(flight_spec):
    service = EnvironmentService.from_env_model(
        EnvironmentModel(**flight_spec["environment"])
    )
    names = {c.name for c in service.list_curves().curves}
    assert "pressure" in names
    curve = service.get_curve("pressure", max_points=40)
    assert curve.x_label == "Altitude (m)"
    assert 0 < curve.n_points <= 40
