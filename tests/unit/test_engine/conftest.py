"""Shared fixtures for engine tests: a known-good minimal flight spec."""

import pytest

MINIMAL_FLIGHT_SPEC = {
    "name": "test-flight",
    "rail_length": 5.2,
    "inclination": 85,
    "heading": 0,
    "environment": {
        "latitude": 32.99,
        "longitude": -106.97,
        "elevation": 1400,
        "atmospheric_model_type": "standard_atmosphere",
    },
    "rocket": {
        "radius": 0.0635,
        "mass": 14.426,
        "motor_position": -1.255,
        "center_of_mass_without_motor": 0,
        "inertia": [6.321, 6.321, 0.034],
        "power_off_drag": [[0.0, 0.5], [1.0, 0.5], [2.0, 0.5]],
        "power_on_drag": [[0.0, 0.5], [1.0, 0.5], [2.0, 0.5]],
        "coordinate_system_orientation": "tail_to_nose",
        "nose": {
            "name": "nose",
            "length": 0.55829,
            "kind": "vonKarman",
            "position": 1.278,
            "base_radius": 0.0635,
            "rocket_radius": 0.0635,
        },
        "fins": [
            {
                "fins_kind": "trapezoidal",
                "name": "fins",
                "n": 4,
                "root_chord": 0.12,
                "tip_chord": 0.06,
                "span": 0.11,
                "position": -1.04,
                "rocket_radius": 0.0635,
            }
        ],
        "motor": {
            "motor_kind": "SOLID",
            "thrust_source": [[0.0, 2200.0], [3.9, 2200.0]],
            "burn_time": 3.9,
            "nozzle_radius": 0.033,
            "dry_mass": 1.815,
            "dry_inertia": [0.125, 0.125, 0.002],
            "center_of_dry_mass_position": 0.317,
            "grain_number": 5,
            "grain_density": 1815,
            "grain_outer_radius": 0.033,
            "grain_initial_inner_radius": 0.015,
            "grain_initial_height": 0.12,
            "grain_separation": 0.005,
            "grains_center_of_mass_position": 0.397,
        },
    },
}


@pytest.fixture(scope="module")
def flight_spec():
    return dict(MINIMAL_FLIGHT_SPEC)


@pytest.fixture(scope="module")
def simulated_flight_service(flight_spec):
    """Build + simulate the flight once per module (the solve is not cheap)."""
    from engine.models.flight import FlightModel
    from engine.services.flight import FlightService

    return FlightService.from_flight_model(FlightModel(**flight_spec))
