"""The Calisto, built directly with RocketPy, for the results tests.

Its numbers are those of ``tests/unit/flight_spec.py`` (standard atmosphere,
the solid motor with those thrust points, the nose and the fins), read from
that file, plus a tail, rail buttons, a drogue at apogee and a main at 800 m.
"""

import pytest
from rocketpy import Environment, Flight, Rocket, SolidMotor

from tests.unit.flight_spec import MINIMAL_FLIGHT_SPEC


def calisto(button_height=None, rail_buttons=True):
    """A fresh environment and Calisto rocket, not flown yet. With a
    ``button_height`` RocketPy also computes the rail button bending
    moments."""
    spec = MINIMAL_FLIGHT_SPEC
    site = spec["environment"]
    environment = Environment(
        latitude=site["latitude"],
        longitude=site["longitude"],
        elevation=site["elevation"],
    )
    environment.set_atmospheric_model(type=site["atmospheric_model_type"])

    body = spec["rocket"]
    m = body["motor"]
    motor = SolidMotor(
        thrust_source=m["thrust_source"],
        burn_time=m["burn_time"],
        nozzle_radius=m["nozzle_radius"],
        dry_mass=m["dry_mass"],
        dry_inertia=tuple(m["dry_inertia"]),
        center_of_dry_mass_position=m["center_of_dry_mass_position"],
        grain_number=m["grain_number"],
        grain_density=m["grain_density"],
        grain_outer_radius=m["grain_outer_radius"],
        grain_initial_inner_radius=m["grain_initial_inner_radius"],
        grain_initial_height=m["grain_initial_height"],
        grain_separation=m["grain_separation"],
        grains_center_of_mass_position=m["grains_center_of_mass_position"],
    )
    rocket = Rocket(
        radius=body["radius"],
        mass=body["mass"],
        inertia=tuple(body["inertia"]),
        power_off_drag=body["power_off_drag"],
        power_on_drag=body["power_on_drag"],
        center_of_mass_without_motor=body["center_of_mass_without_motor"],
        coordinate_system_orientation=body["coordinate_system_orientation"],
    )
    rocket.add_motor(motor, position=body["motor_position"])
    nose = body["nose"]
    rocket.add_nose(
        length=nose["length"],
        kind=nose["kind"],
        position=nose["position"],
        name=nose["name"],
    )
    fins = body["fins"][0]
    rocket.add_trapezoidal_fins(
        n=fins["n"],
        root_chord=fins["root_chord"],
        tip_chord=fins["tip_chord"],
        span=fins["span"],
        position=fins["position"],
        name=fins["name"],
    )
    rocket.add_tail(
        top_radius=0.0635,
        bottom_radius=0.0435,
        length=0.060,
        position=-1.194656,
    )
    if rail_buttons:
        buttons = rocket.set_rail_buttons(
            upper_button_position=0.0818,
            lower_button_position=-0.618,
            angular_position=45,
        )
        buttons.button_height = button_height
    rocket.add_parachute(
        "Drogue", cd_s=1.0, trigger="apogee", sampling_rate=105, lag=1.5
    )
    rocket.add_parachute(
        "Main", cd_s=10.0, trigger=800, sampling_rate=105, lag=1.5
    )
    return environment, rocket


def fly(environment, rocket, **kwargs):
    """Fly the rocket from the rail of ``tests/unit/flight_spec.py``."""
    spec = MINIMAL_FLIGHT_SPEC
    return Flight(
        rocket=rocket,
        environment=environment,
        rail_length=spec["rail_length"],
        inclination=spec["inclination"],
        heading=spec["heading"],
        **kwargs,
    )


@pytest.fixture(scope="session")
def build_calisto():
    """The builder, for a module that adds to the rocket before flying."""
    return calisto


@pytest.fixture(scope="session")
def fly_calisto():
    return fly


@pytest.fixture(scope="module")
def flight():
    """The Calisto flown once per module, its rail buttons with a height."""
    return fly(*calisto(button_height=0.015))
