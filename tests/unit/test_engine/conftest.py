"""Shared fixtures for engine tests: a known-good minimal flight spec."""

import pytest

from tests.unit.flight_spec import MINIMAL_FLIGHT_SPEC


@pytest.fixture(scope="module")
def flight_spec():
    return dict(MINIMAL_FLIGHT_SPEC)


@pytest.fixture(scope="module")
def simulated_flight_service(flight_spec):
    """Build + simulate the flight once per module (the solve is not cheap)."""
    from engine.models.flight import FlightModel
    from engine.services.flight import FlightService

    return FlightService.from_flight_model(FlightModel(**flight_spec))
