"""RocketPy's Calisto, written as a flight case.

The site, the rocket, the nose cone, the fins and the solid motor (with the
same thrust points) are those of ``tests/unit/flight_spec.py``; the tail, the
rail buttons and the two parachutes are those of RocketPy's getting-started
example (without the parachutes' noise, which RocketPy deprecates).
"""

CALISTO_CASE = {
    "environment": {
        "latitude": 32.99,
        "longitude": -106.97,
        "elevation": 1400,
        "atmosphere": {"kind": "standard"},
    },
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
    "rocket": {
        "name": "Calisto",
        "radius": 0.0635,
        "mass": 14.426,
        "center_of_mass_without_motor": 0,
        "inertia": [6.321, 6.321, 0.034],
        "coordinate_system_orientation": "tail_to_nose",
        "motor_position": -1.255,
        "power_off_drag": {"points": [[0.0, 0.5], [1.0, 0.5], [2.0, 0.5]]},
        "power_on_drag": {"points": [[0.0, 0.5], [1.0, 0.5], [2.0, 0.5]]},
        "parts": [
            {
                "id": "nose",
                "name": "Nose cone",
                "kind": "nose",
                "shape": "vonkarman",
                "length": 0.55829,
                "position": 1.278,
                "base_radius": 0.0635,
            },
            {
                "id": "fins",
                "name": "Fins",
                "kind": "fins",
                "fins_kind": "trapezoidal",
                "n": 4,
                "root_chord": 0.12,
                "tip_chord": 0.06,
                "span": 0.11,
                "position": -1.04,
            },
            {
                "id": "tail",
                "name": "Tail",
                "kind": "tail",
                "top_radius": 0.0635,
                "bottom_radius": 0.0435,
                "length": 0.06,
                "position": -1.194656,
            },
            {
                "id": "rail-buttons",
                "name": "Rail buttons",
                "kind": "rail_buttons",
                "upper_button_position": 0.0818,
                "lower_button_position": -0.618,
                "angular_position": 45,
            },
            {
                "id": "drogue",
                "name": "Drogue",
                "kind": "parachute",
                "cd_s": 1.0,
                "trigger": {"kind": "apogee"},
                "sampling_rate": 105,
                "lag": 1.5,
            },
            {
                "id": "main",
                "name": "Main",
                "kind": "parachute",
                "cd_s": 10.0,
                "trigger": {"kind": "height", "height": 800},
                "sampling_rate": 105,
                "lag": 1.5,
            },
        ],
    },
    "flight": {
        "name": "Calisto",
        "rail_length": 5.2,
        "inclination": 85,
        "heading": 0,
    },
}
