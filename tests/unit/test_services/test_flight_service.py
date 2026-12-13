"""End-to-end service tests against the real rocketpy 1.14.x package."""

from pathlib import Path
import warnings

import rocketpy

from src.models.environment import EnvironmentModel
from src.models.flight import FlightModel
from src.models.motor import MotorKinds, MotorModel
from src.models.rocket import RocketModel
from src.models.sub.aerosurfaces import (
    Fins,
    NoseCone,
    Parachute,
    RailButtons,
    Tail,
)
from src.services.flight import FlightService
from src.services.rocket import RocketService


def _sample_flight_model() -> FlightModel:
    env = EnvironmentModel(
        latitude=39.3897,
        longitude=-8.28896,
        elevation=100.0,
    )
    motor = MotorModel(
        thrust_source=[
            [0.0, 0.0],
            [0.2, 1800.0],
            [2.0, 1500.0],
            [3.5, 0.0],
        ],
        burn_time=3.5,
        nozzle_radius=0.033,
        dry_mass=1.815,
        dry_inertia=(0.125, 0.125, 0.002),
        center_of_dry_mass_position=0.317,
        motor_kind=MotorKinds.SOLID,
        grain_number=5,
        grain_density=1815.0,
        grain_outer_radius=0.033,
        grain_initial_inner_radius=0.015,
        grain_initial_height=0.12,
        grain_separation=0.005,
        grains_center_of_mass_position=0.397,
        throat_radius=0.011,
        nozzle_position=0.0,
    )
    rocket = RocketModel(
        motor=motor,
        radius=0.0635,
        mass=14.426,
        motor_position=-1.255,
        center_of_mass_without_motor=0.0,
        inertia=(6.321, 6.321, 0.034),
        power_off_drag=[[0.0, 0.5], [1.0, 0.5], [2.0, 0.6]],
        power_on_drag=[[0.0, 0.5], [1.0, 0.5], [2.0, 0.6]],
        nose=NoseCone(
            name='Nose',
            length=0.558,
            kind='vonKarman',
            position=1.278,
            base_radius=0.0635,
            rocket_radius=0.0635,
        ),
        fins=[
            Fins(
                fins_kind='trapezoidal',
                name='Fins',
                n=4,
                root_chord=0.12,
                tip_chord=0.06,
                span=0.11,
                position=-1.049,
                rocket_radius=0.0635,
            )
        ],
        tail=Tail(
            name='Tail',
            top_radius=0.0635,
            bottom_radius=0.0435,
            length=0.06,
            position=-1.195,
            radius=0.0635,
        ),
        rail_buttons=RailButtons(
            upper_button_position=0.082,
            lower_button_position=-0.618,
            angular_position=45.0,
        ),
        parachutes=[
            Parachute(
                name='Drogue',
                cd_s=1.0,
                trigger='apogee',
                sampling_rate=105.0,
                lag=1.5,
                noise=(0.0, 8.3, 0.5),
            ),
            Parachute(
                name='Main',
                cd_s=10.0,
                trigger=800.0,
                sampling_rate=105.0,
                lag=1.5,
                noise=(0.0, 8.3, 0.5),
            ),
        ],
    )
    return FlightModel(
        environment=env,
        rocket=rocket,
        rail_length=5.2,
        inclination=85.0,
        heading=0.0,
    )


def test_flight_simulation_and_exports_with_rocketpy():
    flight_model = _sample_flight_model()
    flight_service = FlightService.from_flight_model(flight_model)

    sim = flight_service.get_flight_simulation()
    assert sim.apogee > flight_model.environment.elevation
    assert sim.max_speed > 0
    assert sim.out_of_rail_velocity > 0
    assert isinstance(sim.parachute_events, list)
    assert len(sim.parachute_events) >= 1

    kml_bytes = flight_service.get_flight_kml()
    assert b'<kml' in kml_bytes
    assert b'<Placemark' in kml_bytes

    notebook = FlightService.generate_notebook('flight-123')
    assert notebook['nbformat'] == 4
    assert len(notebook['cells']) == 3


def test_flight_rpy_roundtrip_extract_models():
    flight_model = _sample_flight_model()
    flight_service = FlightService.from_flight_model(flight_model)

    rpy_bytes = flight_service.get_flight_rpy()
    restored = FlightService.from_rpy(rpy_bytes)
    env_out, motor_out, rocket_out, flight_out = restored.extract_models()

    assert env_out.latitude == flight_model.environment.latitude
    assert env_out.date is not None
    assert motor_out.motor_kind == MotorKinds.SOLID
    assert rocket_out.nose.position == flight_model.rocket.nose.position
    assert len(rocket_out.fins) == 1
    assert flight_out.rail_length == flight_model.rail_length


def test_rocket_drawing_geometry_without_warnings():
    flight_model = _sample_flight_model()
    rocketpy_dir = str(Path(rocketpy.__file__).resolve().parent)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter('always')
        rocket_service = RocketService.from_rocket_model(flight_model.rocket)
        geom = rocket_service.get_drawing_geometry()

    assert geom.bounds.x_max > geom.bounds.x_min
    assert geom.bounds.y_max > 0
    assert geom.nose_cones
    assert geom.fins
    rocketpy_deprecations = [
        w
        for w in caught
        if issubclass(w.category, DeprecationWarning)
        and rocketpy_dir in str(Path(w.filename).resolve())
    ]
    assert not rocketpy_deprecations
