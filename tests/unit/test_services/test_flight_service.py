"""End-to-end service tests against the real rocketpy 1.14.x package."""

from datetime import datetime, timezone
import json
import math
from pathlib import Path
import warnings

from fastapi import HTTPException
import pytest
import rocketpy
from rocketpy import (
    CylindricalTank,
    Fluid,
    LevelBasedTank,
    LiquidMotor,
    SphericalTank,
    TankGeometry,
)

from src.controllers.flight import FlightController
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
from src.services.environment import EnvironmentService
from src.services.flight import FlightService
from src.services.motor import MotorService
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


def test_flight_rpy_roundtrip_preserves_custom_atmosphere_profiles():
    launch_date = datetime(2026, 10, 18, 12, 0, tzinfo=timezone.utc)

    # Case 1: dated custom_atmosphere with scalar wind and ISA p/T defaults
    scalar_model = _sample_flight_model()
    scalar_model.environment = EnvironmentModel(
        latitude=39.3897,
        longitude=-8.28896,
        elevation=100.0,
        atmospheric_model_type='custom_atmosphere',
        date=launch_date,
        wind_u=10.0,
        wind_v=-5.0,
    )
    rpy_scalar = FlightService.from_flight_model(scalar_model).get_flight_rpy()
    env_scalar, _, _, _ = FlightService.from_rpy(rpy_scalar).extract_models()
    assert env_scalar.atmospheric_model_type == 'custom_atmosphere'
    assert env_scalar.wind_u == pytest.approx(10.0)
    assert env_scalar.wind_v == pytest.approx(-5.0)
    assert env_scalar.pressure is None
    assert env_scalar.temperature is None
    rebuilt_scalar = EnvironmentService.from_env_model(env_scalar).environment
    assert float(rebuilt_scalar.wind_velocity_x(0)) == pytest.approx(10.0)
    assert float(rebuilt_scalar.wind_velocity_y(0)) == pytest.approx(-5.0)

    # Case 2: tabular wind & temperature + custom scalar pressure
    tabular_model = _sample_flight_model()
    tabular_model.environment = EnvironmentModel(
        latitude=39.3897,
        longitude=-8.28896,
        elevation=100.0,
        atmospheric_model_type='custom_atmosphere',
        date=launch_date,
        wind_u=[(0.0, 2.0), (1000.0, 12.0)],
        wind_v=[(0.0, -1.0), (1000.0, -3.0)],
        pressure=100000.0,
        temperature=[(0.0, 300.0), (1000.0, 290.0)],
    )
    rpy_tab = FlightService.from_flight_model(tabular_model).get_flight_rpy()
    env_tab, _, _, _ = FlightService.from_rpy(rpy_tab).extract_models()
    assert env_tab.pressure == pytest.approx(100000.0)
    assert env_tab.wind_u == [(0.0, 2.0), (1000.0, 12.0)]
    assert env_tab.wind_v == [(0.0, -1.0), (1000.0, -3.0)]
    assert env_tab.temperature == [(0.0, 300.0), (1000.0, 290.0)]
    rebuilt_tab = EnvironmentService.from_env_model(env_tab).environment
    assert float(rebuilt_tab.wind_velocity_x(500.0)) == pytest.approx(7.0)
    assert float(rebuilt_tab.pressure(500.0)) == pytest.approx(100000.0)
    assert float(rebuilt_tab.temperature(500.0)) == pytest.approx(295.0)

    # Standard atmosphere keeps custom profile fields unset
    std_model = _sample_flight_model()
    std_rpy = FlightService.from_flight_model(std_model).get_flight_rpy()
    env_std, _, _, _ = FlightService.from_rpy(std_rpy).extract_models()
    assert env_std.atmospheric_model_type == 'standard_atmosphere'
    assert env_std.pressure is None
    assert env_std.temperature is None
    assert env_std.wind_u is None
    assert env_std.wind_v is None


def test_extract_tanks_preserves_spherical_cylindrical_and_varying_geometry():
    gas = Fluid(name='N2', density=1.2)
    liq = Fluid(name='LOX', density=1141.0)
    sph_geom = SphericalTank(radius_function=0.2)
    cyl_flat_geom = CylindricalTank(
        radius_function=0.1, height=0.5, spherical_caps=False
    )
    cyl_caps_geom = CylindricalTank(
        radius_function=0.1, height=0.5, spherical_caps=True
    )
    custom_const_geom = TankGeometry(geometry_dict={(0.0, 0.5): 0.08})
    custom_var_geom = TankGeometry(
        geometry_dict={(0.0, 0.4): lambda z: 0.1 + 0.05 * z}
    )

    motor = LiquidMotor(
        thrust_source=[[0.0, 0.0], [0.2, 2000.0], [3.0, 0.0]],
        dry_mass=5.0,
        dry_inertia=(0.5, 0.5, 0.05),
        nozzle_radius=0.05,
        center_of_dry_mass_position=0.0,
        burn_time=3.0,
    )
    tanks = [
        LevelBasedTank(
            name='sph',
            geometry=sph_geom,
            flux_time=(0.0, 3.0),
            liquid=liq,
            gas=gas,
            liquid_height=0.05,
        ),
        LevelBasedTank(
            name='cyl_flat',
            geometry=cyl_flat_geom,
            flux_time=(0.0, 3.0),
            liquid=liq,
            gas=gas,
            liquid_height=0.05,
        ),
        LevelBasedTank(
            name='cyl_caps',
            geometry=cyl_caps_geom,
            flux_time=(0.0, 3.0),
            liquid=liq,
            gas=gas,
            liquid_height=0.05,
        ),
        LevelBasedTank(
            name='custom_const',
            geometry=custom_const_geom,
            flux_time=(0.0, 3.0),
            liquid=liq,
            gas=gas,
            liquid_height=0.05,
        ),
        LevelBasedTank(
            name='custom_var',
            geometry=custom_var_geom,
            flux_time=(0.0, 3.0),
            liquid=liq,
            gas=gas,
            liquid_height=0.05,
        ),
    ]
    for idx, tank in enumerate(tanks):
        motor.add_tank(tank, position=0.1 * idx)

    extracted_motor = FlightService._extract_motor(motor)
    assert extracted_motor.tanks is not None
    by_name = {t.name: t for t in extracted_motor.tanks or []}

    assert by_name['sph'].geometry.geometry_kind == 'spherical'
    assert by_name['sph'].geometry.radius == pytest.approx(0.2)

    assert by_name['cyl_flat'].geometry.geometry_kind == 'cylindrical'
    assert by_name['cyl_flat'].geometry.spherical_caps is False
    assert by_name['cyl_flat'].geometry.height == pytest.approx(0.5)

    assert by_name['cyl_caps'].geometry.geometry_kind == 'cylindrical'
    assert by_name['cyl_caps'].geometry.spherical_caps is True
    assert by_name['cyl_caps'].geometry.height == pytest.approx(0.5)

    assert by_name['custom_const'].geometry.geometry_kind == 'custom'
    assert len(by_name['custom_const'].geometry.geometry) == 1
    assert by_name['custom_const'].geometry.geometry[0][1] == pytest.approx(
        0.08
    )

    assert by_name['custom_var'].geometry.geometry_kind == 'custom'
    assert len(by_name['custom_var'].geometry.geometry) == 20

    rebuilt_motor = MotorService.from_motor_model(extracted_motor).motor
    rebuilt_by_name = {
        entry['tank'].name: entry['tank']
        for entry in rebuilt_motor.positioned_tanks
    }
    expected_volumes = {
        'sph': 4.0 / 3.0 * math.pi * (0.2**3),
        'cyl_flat': float(cyl_flat_geom.total_volume),
        'cyl_caps': float(cyl_caps_geom.total_volume),
        'custom_const': float(custom_const_geom.total_volume),
        'custom_var': float(custom_var_geom.total_volume),
    }
    for name, expected_vol in expected_volumes.items():
        actual_vol = float(rebuilt_by_name[name].geometry.total_volume)
        assert actual_vol == pytest.approx(expected_vol, rel=1e-2)


def test_flight_simulation_with_initial_solution():
    init_sol = [
        0.0,
        0.0,
        0.0,
        500.0,
        0.0,
        0.0,
        100.0,
        1.0,
        0.0,
        0.0,
        0.0,
        0.0,
        0.0,
        0.0,
    ]
    base_model = _sample_flight_model()
    payload = base_model.model_dump()
    payload["terminate_on_apogee"] = True
    payload["initial_solution"] = init_sol
    model = FlightModel(**payload)

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        service = FlightService.from_flight_model(model)

    assert service.flight._initial_solution_given is True
    assert service.flight.apogee > 500.0
    assert service.get_flight_simulation().initial_solution == init_sol
    extracted = FlightService._extract_flight(
        service.flight, model.environment, model.rocket
    )
    assert extracted.initial_solution == init_sol

    rail_payload = base_model.model_dump()
    rail_payload["terminate_on_apogee"] = True
    rail_model = FlightModel(**rail_payload)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        rail_service = FlightService.from_flight_model(rail_model)
    rail_extracted = FlightService._extract_flight(
        rail_service.flight, rail_model.environment, rail_model.rocket
    )
    assert rail_extracted.initial_solution is None


@pytest.mark.parametrize(
    "bad_init",
    [
        [0.0] * 13,
        [0.0] * 15,
        [
            0.0,
            0.0,
            0.0,
            500.0,
            0.0,
            0.0,
            float("nan"),
            1.0,
            0.0,
            0.0,
            0.0,
            0.0,
            0.0,
            0.0,
        ],
        [
            0.0,
            0.0,
            0.0,
            500.0,
            0.0,
            0.0,
            float("inf"),
            1.0,
            0.0,
            0.0,
            0.0,
            0.0,
            0.0,
            0.0,
        ],
        [
            0.0,
            0.0,
            0.0,
            500.0,
            0.0,
            0.0,
            100.0,
            0.0,
            0.0,
            0.0,
            0.0,
            0.0,
            0.0,
            0.0,
        ],
        [
            0.0,
            0.0,
            0.0,
            500.0,
            0.0,
            0.0,
            100.0,
            2.0,
            0.0,
            0.0,
            0.0,
            0.0,
            0.0,
            0.0,
        ],
    ],
)
def test_initial_solution_validation_rejects_non_finite_and_bad_quaternion(
    bad_init,
):
    payload = _sample_flight_model().model_dump()
    payload["initial_solution"] = bad_init
    with pytest.raises(ValueError):
        FlightModel(**payload)


def test_initial_solution_accepts_rounded_unit_quaternion():
    payload = _sample_flight_model().model_dump()
    payload["initial_solution"] = [
        0.0,
        0.0,
        0.0,
        500.0,
        0.0,
        0.0,
        100.0,
        0.7071,
        0.7071,
        0.0,
        0.0,
        0.0,
        0.0,
        0.0,
    ]
    model = FlightModel(**payload)
    assert model.initial_solution is not None
    assert len(model.initial_solution) == 14


def test_flight_rpy_roundtrip_preserves_initial_solution():
    init_sol = [
        5.0,
        0.0,
        0.0,
        500.0,
        0.0,
        0.0,
        100.0,
        1.0,
        0.0,
        0.0,
        0.0,
        0.0,
        0.0,
        0.0,
    ]
    base_model = _sample_flight_model()
    air_payload = base_model.model_dump()
    air_payload["terminate_on_apogee"] = True
    air_payload["initial_solution"] = init_sol
    air_model = FlightModel(**air_payload)

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        air_service = FlightService.from_flight_model(air_model)

    air_rpy = air_service.get_flight_rpy()
    restored_air = FlightService.from_rpy(air_rpy)
    _, _, _, air_out = restored_air.extract_models()
    assert restored_air.flight._initial_solution_given is True
    assert air_out.initial_solution == pytest.approx(init_sol)

    # Simulate a native RocketPy .rpy without top-level provenance flag.
    native_air = json.loads(air_rpy)
    native_air.pop("initial_solution_given", None)
    restored_native_air = FlightService.from_rpy(
        json.dumps(native_air).encode()
    )
    _, _, _, native_air_out = restored_native_air.extract_models()
    assert restored_native_air.flight._initial_solution_given is True
    assert native_air_out.initial_solution == pytest.approx(init_sol)

    # Ordinary rail-launch flight stays initial_solution=None in both modes.
    rail_payload = base_model.model_dump()
    rail_payload["terminate_on_apogee"] = True
    rail_model = FlightModel(**rail_payload)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        rail_service = FlightService.from_flight_model(rail_model)

    rail_rpy = rail_service.get_flight_rpy()
    restored_rail = FlightService.from_rpy(rail_rpy)
    _, _, _, rail_out = restored_rail.extract_models()
    assert restored_rail.flight._initial_solution_given is False
    assert rail_out.initial_solution is None

    native_rail = json.loads(rail_rpy)
    native_rail.pop("initial_solution_given", None)
    restored_native_rail = FlightService.from_rpy(
        json.dumps(native_rail).encode()
    )
    _, _, _, native_rail_out = restored_native_rail.extract_models()
    assert restored_native_rail.flight._initial_solution_given is False
    assert native_rail_out.initial_solution is None


@pytest.mark.asyncio
async def test_import_flight_from_rpy_invalid_initial_solution_returns_422():
    init_sol = [
        5.0,
        0.0,
        0.0,
        500.0,
        0.0,
        0.0,
        100.0,
        1.0,
        0.0,
        0.0,
        0.0,
        0.0,
        0.0,
        0.0,
    ]
    payload = _sample_flight_model().model_dump()
    payload["terminate_on_apogee"] = True
    payload["initial_solution"] = init_sol
    model = FlightModel(**payload)

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        service = FlightService.from_flight_model(model)

    rpy_data = json.loads(service.get_flight_rpy())
    rpy_data["initial_solution_given"] = True
    rpy_data["simulation"]["initial_solution"][7:11] = [2.0, 0.0, 0.0, 0.0]

    with pytest.raises(HTTPException) as exc_info:
        await FlightController().import_flight_from_rpy(
            json.dumps(rpy_data).encode()
        )
    assert exc_info.value.status_code == 422
    assert "quaternion" in str(exc_info.value.detail).lower()
