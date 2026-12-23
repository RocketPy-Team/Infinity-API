from unittest.mock import patch, AsyncMock
import json
import pytest
from fastapi.testclient import TestClient
from fastapi import HTTPException
from src.models.motor import MotorModel
from src.views.motor import (
    MotorCreated,
    MotorRetrieved,
    MotorSimulation,
    MotorView,
)

from src.dependencies import get_motor_controller

from src import app

client = TestClient(app)


@pytest.fixture
def stub_motor_dump_simulation():
    motor_simulation = MotorSimulation()
    motor_simulation_json = motor_simulation.model_dump_json()
    return json.loads(motor_simulation_json)


@pytest.fixture(autouse=True)
def mock_controller_instance():
    with patch("src.dependencies.MotorController") as mock_class:
        mock_controller = AsyncMock()
        mock_controller.post_motor = AsyncMock()
        mock_controller.get_motor_by_id = AsyncMock()
        mock_controller.put_motor_by_id = AsyncMock()
        mock_controller.delete_motor_by_id = AsyncMock()
        mock_controller.get_motor_simulation = AsyncMock()
        mock_controller.get_rocketpy_motor_binary = AsyncMock()

        mock_class.return_value = mock_controller

        get_motor_controller.cache_clear()

        yield mock_controller

        get_motor_controller.cache_clear()


def test_create_motor(stub_motor_dump, mock_controller_instance):
    mock_response = AsyncMock(return_value=MotorCreated(motor_id='123'))
    mock_controller_instance.post_motor = mock_response
    response = client.post('/motors/', json=stub_motor_dump)
    assert response.status_code == 201
    assert response.json() == {
        'motor_id': '123',
        'message': 'Motor successfully created',
    }
    mock_controller_instance.post_motor.assert_called_once_with(
        MotorModel(**stub_motor_dump)
    )


def test_create_motor_optional_params(
    stub_motor_dump, mock_controller_instance
):
    stub_motor_dump.update(
        {
            'interpolation_method': 'linear',
            'coordinate_system_orientation': 'nozzle_to_combustion_chamber',
            'reshape_thrust_curve': False,
        }
    )
    mock_response = AsyncMock(return_value=MotorCreated(motor_id='123'))
    mock_controller_instance.post_motor = mock_response
    response = client.post('/motors/', json=stub_motor_dump)
    assert response.status_code == 201
    assert response.json() == {
        'motor_id': '123',
        'message': 'Motor successfully created',
    }
    mock_controller_instance.post_motor.assert_called_once_with(
        MotorModel(**stub_motor_dump)
    )


def test_create_generic_motor(stub_motor_dump, mock_controller_instance):
    stub_motor_dump.update(
        {
            'chamber_radius': 0,
            'chamber_height': 0,
            'chamber_position': 0,
            'propellant_initial_mass': 0,
            'nozzle_position': 0,
            'motor_kind': 'GENERIC',
        }
    )
    mock_response = AsyncMock(return_value=MotorCreated(motor_id='123'))
    mock_controller_instance.post_motor = mock_response
    response = client.post('/motors/', json=stub_motor_dump)
    assert response.status_code == 201
    assert response.json() == {
        'motor_id': '123',
        'message': 'Motor successfully created',
    }
    mock_controller_instance.post_motor.assert_called_once_with(
        MotorModel(**stub_motor_dump)
    )


def test_create_liquid_motor_level_tank(
    stub_motor_dump, stub_level_tank_dump, mock_controller_instance
):
    stub_motor_dump.update(
        {'tanks': [stub_level_tank_dump], 'motor_kind': 'LIQUID'}
    )
    mock_response = AsyncMock(return_value=MotorCreated(motor_id='123'))
    mock_controller_instance.post_motor = mock_response
    response = client.post('/motors/', json=stub_motor_dump)
    assert response.status_code == 201
    assert response.json() == {
        'motor_id': '123',
        'message': 'Motor successfully created',
    }
    mock_controller_instance.post_motor.assert_called_once_with(
        MotorModel(**stub_motor_dump)
    )


def test_create_liquid_motor_mass_flow_tank(
    stub_motor_dump, stub_mass_flow_tank_dump, mock_controller_instance
):
    stub_motor_dump.update(
        {'tanks': [stub_mass_flow_tank_dump], 'motor_kind': 'LIQUID'}
    )
    mock_response = AsyncMock(return_value=MotorCreated(motor_id='123'))
    mock_controller_instance.post_motor = mock_response
    response = client.post('/motors/', json=stub_motor_dump)
    assert response.status_code == 201
    assert response.json() == {
        'motor_id': '123',
        'message': 'Motor successfully created',
    }
    mock_controller_instance.post_motor.assert_called_once_with(
        MotorModel(**stub_motor_dump)
    )


def test_create_liquid_motor_ullage_tank(
    stub_motor_dump, stub_ullage_tank_dump, mock_controller_instance
):
    stub_motor_dump.update(
        {'tanks': [stub_ullage_tank_dump], 'motor_kind': 'LIQUID'}
    )
    mock_response = AsyncMock(return_value=MotorCreated(motor_id='123'))
    mock_controller_instance.post_motor = mock_response
    response = client.post('/motors/', json=stub_motor_dump)
    assert response.status_code == 201
    assert response.json() == {
        'motor_id': '123',
        'message': 'Motor successfully created',
    }
    mock_controller_instance.post_motor.assert_called_once_with(
        MotorModel(**stub_motor_dump)
    )


def test_create_liquid_motor_mass_tank(
    stub_motor_dump, stub_mass_tank_dump, mock_controller_instance
):
    stub_motor_dump.update(
        {'tanks': [stub_mass_tank_dump], 'motor_kind': 'LIQUID'}
    )
    mock_response = AsyncMock(return_value=MotorCreated(motor_id='123'))
    mock_controller_instance.post_motor = mock_response
    response = client.post('/motors/', json=stub_motor_dump)
    assert response.status_code == 201
    assert response.json() == {
        'motor_id': '123',
        'message': 'Motor successfully created',
    }
    mock_controller_instance.post_motor.assert_called_once_with(
        MotorModel(**stub_motor_dump)
    )


def test_create_liquid_motor_cylindrical_geometry(
    stub_motor_dump, stub_cylindrical_tank_dump, mock_controller_instance
):
    stub_cylindrical_tank_dump.update(
        {'tank_kind': 'LEVEL', 'liquid_height': 0.2}
    )
    stub_cylindrical_tank_dump.update(
        {
            'gas_mass_flow_rate_in': None,
            'gas_mass_flow_rate_out': None,
            'liquid_mass_flow_rate_in': None,
            'liquid_mass_flow_rate_out': None,
            'initial_liquid_mass': None,
            'initial_gas_mass': None,
        }
    )
    stub_motor_dump.update(
        {'tanks': [stub_cylindrical_tank_dump], 'motor_kind': 'LIQUID'}
    )
    mock_response = AsyncMock(return_value=MotorCreated(motor_id='123'))
    mock_controller_instance.post_motor = mock_response
    response = client.post('/motors/', json=stub_motor_dump)
    assert response.status_code == 201


def test_create_liquid_motor_spherical_geometry(
    stub_motor_dump, stub_spherical_tank_dump, mock_controller_instance
):
    stub_spherical_tank_dump.update(
        {
            'tank_kind': 'LEVEL',
            'liquid_height': 0.1,
            'gas_mass_flow_rate_in': None,
            'gas_mass_flow_rate_out': None,
            'liquid_mass_flow_rate_in': None,
            'liquid_mass_flow_rate_out': None,
            'initial_liquid_mass': None,
            'initial_gas_mass': None,
        }
    )
    stub_motor_dump.update(
        {'tanks': [stub_spherical_tank_dump], 'motor_kind': 'LIQUID'}
    )
    mock_response = AsyncMock(return_value=MotorCreated(motor_id='123'))
    mock_controller_instance.post_motor = mock_response
    response = client.post('/motors/', json=stub_motor_dump)
    assert response.status_code == 201


def test_create_liquid_motor_sampled_density(
    stub_motor_dump,
    stub_tank_with_sampled_density_dump,
    mock_controller_instance,
):
    stub_motor_dump.update(
        {
            'tanks': [stub_tank_with_sampled_density_dump],
            'motor_kind': 'LIQUID',
        }
    )
    mock_response = AsyncMock(return_value=MotorCreated(motor_id='123'))
    mock_controller_instance.post_motor = mock_response
    response = client.post('/motors/', json=stub_motor_dump)
    assert response.status_code == 201


def test_create_motor_invalid_geometry_kind(stub_motor_dump, stub_tank_dump):
    stub_tank_dump['geometry'] = {
        'geometry_kind': 'pyramid',
        'radius': 0.1,
    }
    stub_motor_dump.update({'tanks': [stub_tank_dump], 'motor_kind': 'LIQUID'})
    response = client.post('/motors/', json=stub_motor_dump)
    assert response.status_code == 422


def test_create_motor_mass_kind_missing_fields(
    stub_motor_dump, stub_tank_dump
):
    # stub_tank_dump defaults to MASS_FLOW with all required fields
    # populated; switching to MASS without adding liquid_mass/gas_mass
    # must trigger the tank_kind guard at schema validation.
    stub_tank_dump['tank_kind'] = 'MASS'
    stub_motor_dump.update({'tanks': [stub_tank_dump], 'motor_kind': 'LIQUID'})
    response = client.post('/motors/', json=stub_motor_dump)
    assert response.status_code == 422
    body = response.json()
    assert 'liquid_mass' in json.dumps(body)
    assert 'gas_mass' in json.dumps(body)


def test_create_motor_level_kind_missing_liquid_height(
    stub_motor_dump, stub_tank_dump
):
    stub_tank_dump['tank_kind'] = 'LEVEL'
    stub_motor_dump.update({'tanks': [stub_tank_dump], 'motor_kind': 'LIQUID'})
    response = client.post('/motors/', json=stub_motor_dump)
    assert response.status_code == 422
    assert 'liquid_height' in json.dumps(response.json())


def test_create_motor_ullage_kind_missing_ullage(
    stub_motor_dump, stub_tank_dump
):
    stub_tank_dump['tank_kind'] = 'ULLAGE'
    stub_motor_dump.update({'tanks': [stub_tank_dump], 'motor_kind': 'LIQUID'})
    response = client.post('/motors/', json=stub_motor_dump)
    assert response.status_code == 422
    assert 'ullage' in json.dumps(response.json())


def test_create_motor_mass_flow_kind_missing_flow_rates(stub_motor_dump):
    # Build a tank payload with MASS_FLOW kind but no flow-rate fields
    # so the guard rejects it.
    tank_payload = {
        'geometry': {
            'geometry_kind': 'custom',
            'geometry': [[[0, 0], 0]],
        },
        'gas': {'name': 'gas', 'density': 0},
        'liquid': {'name': 'liquid', 'density': 0},
        'flux_time': [0, 0],
        'position': 0,
        'discretize': 0,
        'tank_kind': 'MASS_FLOW',
    }
    stub_motor_dump.update({'tanks': [tank_payload], 'motor_kind': 'LIQUID'})
    response = client.post('/motors/', json=stub_motor_dump)
    assert response.status_code == 422
    assert 'initial_liquid_mass' in json.dumps(response.json())


def test_create_hybrid_motor(
    stub_motor_dump, stub_level_tank_dump, mock_controller_instance
):
    stub_motor_dump.update(
        {
            'grain_number': 0,
            'grain_density': 0,
            'grain_outer_radius': 0,
            'grain_initial_inner_radius': 0,
            'grain_initial_height': 0,
            'grains_center_of_mass_position': 0,
            'grain_separation': 0,
            'throat_radius': 0,
            'motor_kind': 'HYBRID',
            'tanks': [stub_level_tank_dump],
        }
    )
    mock_response = AsyncMock(return_value=MotorCreated(motor_id='123'))
    mock_controller_instance.post_motor = mock_response
    response = client.post('/motors/', json=stub_motor_dump)
    assert response.status_code == 201
    assert response.json() == {
        'motor_id': '123',
        'message': 'Motor successfully created',
    }
    mock_controller_instance.post_motor.assert_called_once_with(
        MotorModel(**stub_motor_dump)
    )


def test_create_solid_motor(stub_motor_dump, mock_controller_instance):
    stub_motor_dump.update(
        {
            'grain_number': 0,
            'grain_density': 0,
            'grain_outer_radius': 0,
            'grain_initial_inner_radius': 0,
            'grain_initial_height': 0,
            'grains_center_of_mass_position': 0,
            'grain_separation': 0,
            'motor_kind': 'SOLID',
        }
    )
    mock_response = AsyncMock(return_value=MotorCreated(motor_id='123'))
    mock_controller_instance.post_motor = mock_response
    response = client.post('/motors/', json=stub_motor_dump)
    assert response.status_code == 201
    assert response.json() == {
        'motor_id': '123',
        'message': 'Motor successfully created',
    }
    mock_controller_instance.post_motor.assert_called_once_with(
        MotorModel(**stub_motor_dump)
    )


def test_create_motor_invalid_input():
    response = client.post(
        '/motors/', json={'burn_time': 'foo', 'nozzle_radius': 'bar'}
    )
    assert response.status_code == 422


def test_create_motor_invalid_input_post_instantiation(stub_motor_dump):
    stub_motor_dump.update(
        {
            'motor_kind': 'HYBRID',
        }
    )
    response = client.post('/motors/', json=stub_motor_dump)
    assert response.status_code == 422


@pytest.mark.parametrize('motor_kind', ['LIQUID', 'HYBRID'])
def test_create_motor_empty_tanks_rejected(stub_motor_dump, motor_kind):
    stub_motor_dump.update({'motor_kind': motor_kind, 'tanks': []})
    response = client.post('/motors/', json=stub_motor_dump)
    assert response.status_code == 422
    assert 'Tanks must be provided' in json.dumps(response.json())


def test_create_motor_server_error(stub_motor_dump, mock_controller_instance):
    mock_response = AsyncMock(side_effect=HTTPException(status_code=500))
    mock_controller_instance.post_motor = mock_response
    response = client.post('/motors/', json=stub_motor_dump)
    assert response.status_code == 500
    assert response.json() == {'detail': 'Internal Server Error'}
    mock_controller_instance.post_motor.assert_called_once_with(
        MotorModel(**stub_motor_dump)
    )


def test_read_motor(stub_motor_dump, mock_controller_instance):
    motor_view = MotorView(motor_id='123', **stub_motor_dump)
    mock_response = AsyncMock(return_value=MotorRetrieved(motor=motor_view))
    mock_controller_instance.get_motor_by_id = mock_response
    response = client.get('/motors/123')
    assert response.status_code == 200
    assert response.json() == {
        'message': 'Motor successfully retrieved',
        'motor': json.loads(motor_view.model_dump_json()),
    }
    mock_controller_instance.get_motor_by_id.assert_called_once_with('123')


def test_read_motor_not_found(mock_controller_instance):
    mock_response = AsyncMock(side_effect=HTTPException(status_code=404))
    mock_controller_instance.get_motor_by_id = mock_response
    response = client.get('/motors/123')
    assert response.status_code == 404
    assert response.json() == {'detail': 'Not Found'}
    mock_controller_instance.get_motor_by_id.assert_called_once_with('123')


def test_read_motor_server_error(mock_controller_instance):
    mock_response = AsyncMock(side_effect=HTTPException(status_code=500))
    mock_controller_instance.get_motor_by_id = mock_response
    response = client.get('/motors/123')
    assert response.status_code == 500
    assert response.json() == {'detail': 'Internal Server Error'}


def test_update_motor(stub_motor_dump, mock_controller_instance):
    mock_response = AsyncMock(return_value=None)
    mock_controller_instance.put_motor_by_id = mock_response
    response = client.put('/motors/123', json=stub_motor_dump)
    assert response.status_code == 204
    mock_controller_instance.put_motor_by_id.assert_called_once_with(
        '123', MotorModel(**stub_motor_dump)
    )


def test_update_motor_invalid_input():
    response = client.put(
        '/motors/123', json={'burn_time': 'foo', 'nozzle_radius': 'bar'}
    )
    assert response.status_code == 422


def test_update_motor_not_found(stub_motor_dump, mock_controller_instance):
    mock_response = AsyncMock(side_effect=HTTPException(status_code=404))
    mock_controller_instance.put_motor_by_id = mock_response
    response = client.put('/motors/123', json=stub_motor_dump)
    assert response.status_code == 404
    assert response.json() == {'detail': 'Not Found'}
    mock_controller_instance.put_motor_by_id.assert_called_once_with(
        '123', MotorModel(**stub_motor_dump)
    )


def test_update_motor_server_error(stub_motor_dump, mock_controller_instance):
    mock_response = AsyncMock(side_effect=HTTPException(status_code=500))
    mock_controller_instance.put_motor_by_id = mock_response
    response = client.put('/motors/123', json=stub_motor_dump)
    assert response.status_code == 500
    assert response.json() == {'detail': 'Internal Server Error'}
    mock_controller_instance.put_motor_by_id.assert_called_once_with(
        '123', MotorModel(**stub_motor_dump)
    )


def test_delete_motor(mock_controller_instance):
    mock_response = AsyncMock(return_value=None)
    mock_controller_instance.delete_motor_by_id = mock_response
    response = client.delete('/motors/123')
    assert response.status_code == 204
    mock_controller_instance.delete_motor_by_id.assert_called_once_with('123')


def test_delete_motor_server_error(mock_controller_instance):
    mock_response = AsyncMock(side_effect=HTTPException(status_code=500))
    mock_controller_instance.delete_motor_by_id = mock_response
    response = client.delete('/motors/123')
    assert response.status_code == 500
    assert response.json() == {'detail': 'Internal Server Error'}
    mock_controller_instance.delete_motor_by_id.assert_called_once_with('123')


def test_get_motor_simulation(
    mock_controller_instance, stub_motor_dump_simulation
):
    mock_response = AsyncMock(
        return_value=MotorSimulation(**stub_motor_dump_simulation)
    )
    mock_controller_instance.get_motor_simulation = mock_response
    response = client.get('/motors/123/simulate')
    assert response.status_code == 200
    assert response.json() == stub_motor_dump_simulation
    mock_controller_instance.get_motor_simulation.assert_called_once_with(
        '123'
    )


def test_get_motor_simulation_not_found(mock_controller_instance):
    mock_response = AsyncMock(side_effect=HTTPException(status_code=404))
    mock_controller_instance.get_motor_simulation = mock_response
    response = client.get('/motors/123/simulate')
    assert response.status_code == 404
    assert response.json() == {'detail': 'Not Found'}
    mock_controller_instance.get_motor_simulation.assert_called_once_with(
        '123'
    )


def test_get_motor_simulation_server_error(mock_controller_instance):
    mock_response = AsyncMock(side_effect=HTTPException(status_code=500))
    mock_controller_instance.get_motor_simulation = mock_response
    response = client.get('/motors/123/simulate')
    assert response.status_code == 500
    assert response.json() == {'detail': 'Internal Server Error'}
    mock_controller_instance.get_motor_simulation.assert_called_once_with(
        '123'
    )


def test_read_rocketpy_motor_binary(mock_controller_instance):
    mock_response = AsyncMock(return_value=b'rocketpy')
    mock_controller_instance.get_rocketpy_motor_binary = mock_response
    response = client.get('/motors/123/rocketpy')
    assert response.status_code == 200
    assert response.content == b'rocketpy'
    assert response.headers['content-type'] == 'application/octet-stream'
    mock_controller_instance.get_rocketpy_motor_binary.assert_called_once_with(
        '123'
    )


def test_read_rocketpy_motor_binary_not_found(mock_controller_instance):
    mock_response = AsyncMock(side_effect=HTTPException(status_code=404))
    mock_controller_instance.get_rocketpy_motor_binary = mock_response
    response = client.get('/motors/123/rocketpy')
    assert response.status_code == 404
    assert response.json() == {'detail': 'Not Found'}
    mock_controller_instance.get_rocketpy_motor_binary.assert_called_once_with(
        '123'
    )


def test_read_rocketpy_motor_binary_server_error(mock_controller_instance):
    mock_response = AsyncMock(side_effect=HTTPException(status_code=500))
    mock_controller_instance.get_rocketpy_motor_binary = mock_response
    response = client.get('/motors/123/rocketpy')
    assert response.status_code == 500
    assert response.json() == {'detail': 'Internal Server Error'}
    mock_controller_instance.get_rocketpy_motor_binary.assert_called_once_with(
        '123'
    )
