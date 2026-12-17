"""Verified baseline RocketPy flight presets for stateless MCP workflows."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from src.models.flight import FlightModel

_PRESET_SPECS: dict[str, dict[str, Any]] = {
    "calisto_solid": {
        "description": (
            "L2 high-power solid rocket baseline (Calisto-inspired): 127 mm "
            "airframe, 5-grain solid motor, von Karman nose cone, 4 "
            "trapezoidal fins, tail cone, rail buttons, drogue + main chutes."
        ),
        "target_use_case": (
            "Mid-to-high-power validation, staging/recovery checks, and "
            "parametric apogee or stability sweeps (~1.9 km ASL)."
        ),
        "flight": {
            "name": "Calisto Baseline",
            "rail_length": 5.2,
            "inclination": 85.0,
            "heading": 0.0,
            "time_overshoot": True,
            "terminate_on_apogee": False,
            "equations_of_motion": "standard",
            "environment": {
                "latitude": 39.3897,
                "longitude": -8.28896,
                "elevation": 100.0,
                "atmospheric_model_type": "standard_atmosphere",
            },
            "rocket": {
                "radius": 0.0635,
                "mass": 14.426,
                "motor_position": -1.255,
                "center_of_mass_without_motor": 0.0,
                "inertia": [6.321, 6.321, 0.034],
                "power_off_drag": [[0.0, 0.5], [1.0, 0.5], [2.0, 0.6]],
                "power_on_drag": [[0.0, 0.5], [1.0, 0.5], [2.0, 0.6]],
                "coordinate_system_orientation": "tail_to_nose",
                "motor": {
                    "motor_kind": "SOLID",
                    "thrust_source": [
                        [0.0, 0.0],
                        [0.2, 1800.0],
                        [2.0, 1500.0],
                        [3.5, 0.0],
                    ],
                    "burn_time": 3.5,
                    "nozzle_radius": 0.033,
                    "dry_mass": 1.815,
                    "dry_inertia": [0.125, 0.125, 0.002],
                    "center_of_dry_mass_position": 0.317,
                    "grain_number": 5,
                    "grain_density": 1815.0,
                    "grain_outer_radius": 0.033,
                    "grain_initial_inner_radius": 0.015,
                    "grain_initial_height": 0.12,
                    "grain_separation": 0.005,
                    "grains_center_of_mass_position": 0.397,
                    "throat_radius": 0.011,
                    "nozzle_position": 0.0,
                    "interpolation_method": "linear",
                    "coordinate_system_orientation": (
                        "nozzle_to_combustion_chamber"
                    ),
                },
                "nose": {
                    "name": "Nose Cone",
                    "length": 0.558,
                    "kind": "vonKarman",
                    "position": 1.278,
                    "base_radius": 0.0635,
                    "rocket_radius": 0.0635,
                },
                "fins": [
                    {
                        "fins_kind": "trapezoidal",
                        "name": "Fin Set",
                        "n": 4,
                        "root_chord": 0.12,
                        "tip_chord": 0.06,
                        "span": 0.11,
                        "position": -1.049,
                        "rocket_radius": 0.0635,
                    }
                ],
                "tail": {
                    "name": "Tail",
                    "top_radius": 0.0635,
                    "bottom_radius": 0.0435,
                    "length": 0.06,
                    "position": -1.195,
                    "radius": 0.0635,
                },
                "rail_buttons": {
                    "name": "RailButtons",
                    "upper_button_position": 0.082,
                    "lower_button_position": -0.618,
                    "angular_position": 45.0,
                },
                "parachutes": [
                    {
                        "name": "Drogue",
                        "cd_s": 1.0,
                        "trigger": "apogee",
                        "sampling_rate": 105.0,
                        "lag": 1.5,
                        "noise": [0.0, 8.3, 0.5],
                    },
                    {
                        "name": "Main",
                        "cd_s": 10.0,
                        "trigger": 800.0,
                        "sampling_rate": 105.0,
                        "lag": 1.5,
                        "noise": [0.0, 8.3, 0.5],
                    },
                ],
            },
        },
    },
    "hobby_solid": {
        "description": (
            "Compact L1/sport rocket baseline using a GENERIC motor model: "
            "76 mm airframe, ogive nose cone, 3 trapezoidal fins, apogee chute."
        ),
        "target_use_case": (
            "Fast sanity checks, COTS/GENERIC motor workflows, and beginner "
            "flight design templates (~450 m AGL)."
        ),
        "flight": {
            "name": "Hobby Sport Baseline",
            "rail_length": 2.0,
            "inclination": 88.0,
            "heading": 90.0,
            "time_overshoot": True,
            "terminate_on_apogee": False,
            "equations_of_motion": "standard",
            "environment": {
                "latitude": 32.990254,
                "longitude": -106.974998,
                "elevation": 1400.0,
                "atmospheric_model_type": "standard_atmosphere",
            },
            "rocket": {
                "radius": 0.038,
                "mass": 2.4,
                "motor_position": -0.55,
                "center_of_mass_without_motor": 0.05,
                "inertia": [0.45, 0.45, 0.004],
                "power_off_drag": [[0.0, 0.48], [1.0, 0.48], [2.0, 0.55]],
                "power_on_drag": [[0.0, 0.45], [1.0, 0.45], [2.0, 0.52]],
                "coordinate_system_orientation": "tail_to_nose",
                "motor": {
                    "motor_kind": "GENERIC",
                    "thrust_source": [
                        [0.0, 0.0],
                        [0.1, 320.0],
                        [1.2, 260.0],
                        [1.8, 0.0],
                    ],
                    "burn_time": 1.8,
                    "nozzle_radius": 0.015,
                    "dry_mass": 0.35,
                    "dry_inertia": [0.005, 0.005, 0.0005],
                    "center_of_dry_mass_position": 0.12,
                    "chamber_radius": 0.025,
                    "chamber_height": 0.24,
                    "chamber_position": 0.14,
                    "propellant_initial_mass": 0.28,
                    "nozzle_position": 0.0,
                    "interpolation_method": "linear",
                    "coordinate_system_orientation": (
                        "nozzle_to_combustion_chamber"
                    ),
                },
                "nose": {
                    "name": "Ogive Nose",
                    "length": 0.28,
                    "kind": "ogive",
                    "position": 0.72,
                    "base_radius": 0.038,
                    "rocket_radius": 0.038,
                },
                "fins": [
                    {
                        "fins_kind": "trapezoidal",
                        "name": "Sport Fins",
                        "n": 3,
                        "root_chord": 0.10,
                        "tip_chord": 0.04,
                        "span": 0.065,
                        "position": -0.45,
                        "rocket_radius": 0.038,
                    }
                ],
                "rail_buttons": {
                    "name": "RailButtons",
                    "upper_button_position": 0.15,
                    "lower_button_position": -0.35,
                    "angular_position": 0.0,
                },
                "parachutes": [
                    {
                        "name": "Main",
                        "cd_s": 0.85,
                        "trigger": "apogee",
                        "sampling_rate": 105.0,
                        "lag": 1.0,
                        "noise": [0.0, 5.0, 0.3],
                    }
                ],
            },
        },
    },
}


def list_presets_metadata() -> list[dict[str, Any]]:
    """Return lightweight metadata for all built-in flight presets."""
    items: list[dict[str, Any]] = []
    for name, spec in _PRESET_SPECS.items():
        flight = spec["flight"]
        items.append(
            {
                "name": name,
                "description": spec["description"],
                "target_use_case": spec["target_use_case"],
                "motor_kind": flight["rocket"]["motor"]["motor_kind"],
                "environment": {
                    "latitude": flight["environment"]["latitude"],
                    "longitude": flight["environment"]["longitude"],
                    "elevation_m": flight["environment"]["elevation"],
                },
            }
        )
    return items


def get_preset_payload(name: str) -> dict[str, Any]:
    """Return a deep-copied FlightModel payload dict for a named preset."""
    if name not in _PRESET_SPECS:
        available = ", ".join(sorted(_PRESET_SPECS))
        raise KeyError(
            f"Unknown preset '{name}'. Available presets: {available}"
        )
    return deepcopy(_PRESET_SPECS[name]["flight"])


def get_preset_flight(name: str) -> FlightModel:
    """Return a validated FlightModel instance for a named preset."""
    return FlightModel.model_validate(get_preset_payload(name))
