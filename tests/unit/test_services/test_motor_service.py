"""Tests for src.services.motor conversion helpers.

These exercise the translation from API Pydantic models to concrete
rocketpy objects. Unlike the route tests (which mock the controller),
these use the real rocketpy package so any mismatch between our
adapter and the rocketpy API surfaces immediately.
"""

import pytest
from fastapi import HTTPException
from rocketpy import (
    CylindricalTank,
    GenericMotor,
    Fluid,
    Function,
    HybridMotor,
    LevelBasedTank,
    LiquidMotor,
    MassBasedTank,
    MassFlowRateBasedTank,
    SphericalTank,
    TankGeometry,
    UllageBasedTank,
)

from src.models.motor import MotorModel
from src.models.sub.tanks import MotorTank, TankFluids, TankKinds
from src.services.motor import (
    MotorService,
    _build_rocketpy_fluid,
    _build_rocketpy_tank_geometry,
)

_LIQUID_CORE = {
    'thrust_source': [[0, 1000], [1, 500]],
    'burn_time': 1.0,
    'nozzle_radius': 0.05,
    'dry_mass': 5.0,
    'dry_inertia': [0.1, 0.1, 0.01],
    'center_of_dry_mass_position': 0.0,
    'motor_kind': 'LIQUID',
}


def _level_tank(geometry, liquid=None):
    return MotorTank(
        geometry=geometry,
        gas=TankFluids(name='N2', density=1.2),
        liquid=liquid or TankFluids(name='LOX', density=1141.0),
        flux_time=(0, 1.0),
        position=0.5,
        discretize=100,
        tank_kind=TankKinds.LEVEL,
        liquid_height=0.2,
    )


class TestGeometryAdapter:
    def test_custom_geometry_produces_generic_tank_geometry(self):
        tank = _level_tank(
            {
                'geometry_kind': 'custom',
                'geometry': [[(0.0, 1.0), 0.1]],
            }
        )
        built = _build_rocketpy_tank_geometry(tank.geometry)
        assert isinstance(built, TankGeometry)
        assert not isinstance(built, (CylindricalTank, SphericalTank))

    def test_cylindrical_geometry_produces_cylindrical_tank(self):
        tank = _level_tank(
            {
                'geometry_kind': 'cylindrical',
                'radius': 0.1,
                'height': 0.5,
                'spherical_caps': False,
            }
        )
        built = _build_rocketpy_tank_geometry(tank.geometry)
        assert isinstance(built, CylindricalTank)
        # height is the total cylindrical span
        assert built.height == pytest.approx(0.5)

    def test_spherical_geometry_produces_spherical_tank(self):
        tank = _level_tank({'geometry_kind': 'spherical', 'radius': 0.2})
        built = _build_rocketpy_tank_geometry(tank.geometry)
        assert isinstance(built, SphericalTank)


class TestFluidAdapter:
    def test_scalar_density_passes_through(self):
        fluid = _build_rocketpy_fluid(TankFluids(name='water', density=1000.0))
        assert isinstance(fluid, Fluid)
        assert fluid.density == 1000.0

    def test_sampled_density_becomes_callable_function(self):
        fluid = _build_rocketpy_fluid(
            TankFluids(
                name='LOX',
                density=[[90.0, 1141.0], [120.0, 1091.0], [150.0, 1021.0]],
            )
        )
        assert isinstance(fluid, Fluid)
        # The 2-input density function interpolates correctly. Rocketpy
        # wraps our 1D callable so pressure is accepted but ignored.
        assert fluid.density_function.get_value(105.0, 1e5) == pytest.approx(
            1116.0
        )
        assert fluid.density_function.get_value(135.0, 1e5) == pytest.approx(
            1056.0
        )


class TestFromMotorModelLiquid:
    def test_mass_flow_tank_with_custom_geometry(self):
        # Sized so the propellant fits: radius 0.5 m, height 2 m →
        # tank volume ≈ 1.57 m³, which comfortably holds 10 kg of LOX
        # (~0.009 m³) plus 0.01 kg of N2 (~0.008 m³).
        motor_model = MotorModel(
            **_LIQUID_CORE,
            tanks=[
                MotorTank(
                    geometry={
                        'geometry_kind': 'custom',
                        'geometry': [[(-1.0, 1.0), 0.5]],
                    },
                    gas=TankFluids(name='N2', density=1.2),
                    liquid=TankFluids(name='LOX', density=1141.0),
                    flux_time=(0, 1.0),
                    position=0.5,
                    discretize=100,
                    tank_kind=TankKinds.MASS_FLOW,
                    initial_liquid_mass=10.0,
                    initial_gas_mass=0.01,
                    liquid_mass_flow_rate_in=0.0,
                    liquid_mass_flow_rate_out=5.0,
                    gas_mass_flow_rate_in=0.0,
                    gas_mass_flow_rate_out=0.0,
                ),
            ],
        )
        service = MotorService.from_motor_model(motor_model)
        assert isinstance(service.motor, LiquidMotor)
        tank = service.motor.positioned_tanks[0]['tank']
        assert isinstance(tank, MassFlowRateBasedTank)
        assert isinstance(tank.geometry, TankGeometry)

    def test_level_tank_with_cylindrical_geometry(self):
        motor_model = MotorModel(
            **_LIQUID_CORE,
            tanks=[
                _level_tank(
                    {
                        'geometry_kind': 'cylindrical',
                        'radius': 0.1,
                        'height': 0.5,
                    }
                )
            ],
        )
        service = MotorService.from_motor_model(motor_model)
        tank = service.motor.positioned_tanks[0]['tank']
        assert isinstance(tank, LevelBasedTank)
        assert isinstance(tank.geometry, CylindricalTank)

    def test_ullage_tank_with_spherical_geometry(self):
        motor_model = MotorModel(
            **_LIQUID_CORE,
            tanks=[
                MotorTank(
                    geometry={
                        'geometry_kind': 'spherical',
                        'radius': 0.2,
                    },
                    gas=TankFluids(name='N2', density=1.2),
                    liquid=TankFluids(name='LOX', density=1141.0),
                    flux_time=(0, 1.0),
                    position=0.5,
                    discretize=100,
                    tank_kind=TankKinds.ULLAGE,
                    ullage=0.01,
                )
            ],
        )
        service = MotorService.from_motor_model(motor_model)
        tank = service.motor.positioned_tanks[0]['tank']
        assert isinstance(tank, UllageBasedTank)
        assert isinstance(tank.geometry, SphericalTank)

    def test_mass_tank_keeps_sampled_density_as_function(self):
        motor_model = MotorModel(
            **_LIQUID_CORE,
            tanks=[
                MotorTank(
                    geometry={
                        'geometry_kind': 'cylindrical',
                        'radius': 0.1,
                        'height': 0.5,
                    },
                    gas=TankFluids(name='N2', density=1.2),
                    liquid=TankFluids(
                        name='LOX',
                        density=[
                            [90.0, 1141.0],
                            [120.0, 1091.0],
                            [150.0, 1021.0],
                        ],
                    ),
                    flux_time=(0, 1.0),
                    position=0.5,
                    discretize=100,
                    tank_kind=TankKinds.MASS,
                    liquid_mass=10.0,
                    gas_mass=0.001,
                ),
            ],
        )
        service = MotorService.from_motor_model(motor_model)
        tank = service.motor.positioned_tanks[0]['tank']
        assert isinstance(tank, MassBasedTank)
        # Liquid density survived as a Function wrapping our 1D sampler.
        assert isinstance(tank.liquid.density, Function)
        assert tank.liquid.density_function.get_value(
            105.0, 1e5
        ) == pytest.approx(1116.0)
        # Gas density stayed scalar.
        assert tank.gas.density == 1.2


# ---------------------------------------------------------------------------
# GenericMotor guard — RocketPy's GenericMotor has no defaults for
# chamber_radius / chamber_height / chamber_position / propellant_initial_mass.
# Passing None crashes deep inside Function() when the motor is first used
# (drawing geometry, rocket assembly, flight simulation). The service must
# reject the model at the API boundary with a 422 that names the fields.
# ---------------------------------------------------------------------------

_GENERIC_CORE = {
    'thrust_source': [[0, 1000], [1, 500]],
    'burn_time': 1.0,
    'nozzle_radius': 0.05,
    'dry_mass': 5.0,
    'center_of_dry_mass_position': 0.1,
    'motor_kind': 'GENERIC',
    'chamber_radius': 0.049,
    'chamber_height': 0.597,
    'chamber_position': 0.3,
    'propellant_initial_mass': 3.65,
}


class TestGenericMotorGuard:
    def test_complete_generic_motor_builds(self):
        service = MotorService.from_motor_model(MotorModel(**_GENERIC_CORE))
        assert isinstance(service.motor, GenericMotor)
        # The crash path in production: center_of_propellant_mass must be
        # computable once the chamber fields are present.
        assert service.motor.center_of_propellant_mass(0.5) == pytest.approx(
            0.3
        )

    @pytest.mark.parametrize(
        'missing',
        [
            'chamber_position',
            'chamber_radius',
            'chamber_height',
            'propellant_initial_mass',
        ],
    )
    def test_missing_single_generic_field_is_422(self, missing):
        payload = {**_GENERIC_CORE, missing: None}
        with pytest.raises(HTTPException) as exc:
            MotorService.from_motor_model(MotorModel(**payload))
        assert exc.value.status_code == 422
        assert missing in exc.value.detail
        assert 'requires' in exc.value.detail

    def test_missing_burn_time_and_chamber_reported_together(self):
        payload = {
            **_GENERIC_CORE,
            'burn_time': None,
            'chamber_position': None,
        }
        with pytest.raises(HTTPException) as exc:
            MotorService.from_motor_model(MotorModel(**payload))
        assert exc.value.status_code == 422
        assert 'burn_time' in exc.value.detail
        assert 'chamber_position' in exc.value.detail

    def test_generic_guard_does_not_apply_to_liquid(self):
        # LIQUID motors legitimately carry null chamber fields.
        motor_model = MotorModel(
            **_LIQUID_CORE,
            tanks=[
                MotorTank(
                    geometry={
                        'geometry_kind': 'cylindrical',
                        'radius': 0.1,
                        'height': 0.5,
                    },
                    gas=TankFluids(name='N2', density=1.2),
                    liquid=TankFluids(name='LOX', density=1141.0),
                    flux_time=(0, 1.0),
                    position=0.5,
                    discretize=100,
                    tank_kind=TankKinds.LEVEL,
                    liquid_height=0.2,
                )
            ],
        )
        assert MotorService.from_motor_model(motor_model).motor is not None


_HYBRID_CORE = {
    'thrust_source': [[0, 1000], [1, 500]],
    'burn_time': 1.0,
    'nozzle_radius': 0.05,
    'dry_mass': 5.0,
    'dry_inertia': [0.1, 0.1, 0.01],
    'center_of_dry_mass_position': 0.0,
    'motor_kind': 'HYBRID',
    'grain_number': 1,
    'grain_density': 900.0,
    'grain_outer_radius': 0.04,
    'grain_initial_inner_radius': 0.015,
    'grain_initial_height': 0.3,
    'grain_separation': 0.0,
    'grains_center_of_mass_position': 0.2,
}


class TestHybridMotorGuard:
    def test_complete_hybrid_motor_builds_with_default_throat_radius(self):
        tank = _level_tank(
            {
                'geometry_kind': 'cylindrical',
                'radius': 0.1,
                'height': 0.5,
            }
        )
        service = MotorService.from_motor_model(
            MotorModel(**_HYBRID_CORE, tanks=[tank])
        )
        assert isinstance(service.motor, HybridMotor)
        assert service.motor.throat_radius == pytest.approx(0.01)
        assert len(service.motor.positioned_tanks) == 1

    def test_hybrid_motor_custom_throat_radius_forwarded(self):
        tank = _level_tank(
            {
                'geometry_kind': 'cylindrical',
                'radius': 0.1,
                'height': 0.5,
            }
        )
        service = MotorService.from_motor_model(
            MotorModel(**_HYBRID_CORE, throat_radius=0.02, tanks=[tank])
        )
        assert isinstance(service.motor, HybridMotor)
        assert service.motor.throat_radius == pytest.approx(0.02)

    @pytest.mark.parametrize(
        'missing',
        [
            'grain_number',
            'grain_density',
            'grain_outer_radius',
            'grain_initial_inner_radius',
            'grain_initial_height',
            'grain_separation',
            'grains_center_of_mass_position',
        ],
    )
    def test_missing_single_hybrid_grain_field_is_422(self, missing):
        tank = _level_tank(
            {
                'geometry_kind': 'cylindrical',
                'radius': 0.1,
                'height': 0.5,
            }
        )
        payload = {**_HYBRID_CORE, 'tanks': [tank], missing: None}
        with pytest.raises(HTTPException) as exc:
            MotorService.from_motor_model(MotorModel(**payload))
        assert exc.value.status_code == 422
        assert missing in exc.value.detail
        assert 'Hybrid motor requires grain configuration' in exc.value.detail

    def test_missing_multiple_hybrid_grain_fields_reported_together(self):
        tank = _level_tank(
            {
                'geometry_kind': 'cylindrical',
                'radius': 0.1,
                'height': 0.5,
            }
        )
        payload = {
            **_HYBRID_CORE,
            'tanks': [tank],
            'grain_number': None,
            'grain_density': None,
        }
        with pytest.raises(HTTPException) as exc:
            MotorService.from_motor_model(MotorModel(**payload))
        assert exc.value.status_code == 422
        assert 'grain_number' in exc.value.detail
        assert 'grain_density' in exc.value.detail
