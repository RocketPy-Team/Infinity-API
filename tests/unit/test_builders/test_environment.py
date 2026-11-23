"""The environment spec into RocketPy's ``Environment``, offline."""

import copy
import socket
from datetime import datetime, timedelta, timezone

import pytest
import rocketpy
import rocketpy.environment.environment as rocketpy_environment

from engine.builders.environment import build_environment
from engine.specs.common import BuildError
from engine.specs.environment import EnvironmentSpec
from tests.unit.test_specs.calisto import CALISTO_CASE

PROFILE = {
    "fetched_at": "2026-11-23T10:00:00Z",
    "valid_for": {
        "date": "2026-11-24T12:00:00Z",
        "latitude": 32.99,
        "longitude": -106.97,
    },
    "pressure": [[1400.0, 85000.0], [10000.0, 26000.0]],
    "temperature": [[1400.0, 290.0], [10000.0, 223.0]],
    "wind_u": [[1400.0, 2.0], [10000.0, 15.0]],
    "wind_v": [[1400.0, -1.0], [10000.0, 4.0]],
}

# Each atmosphere that needs the network, without its profile.
NETWORK_ATMOSPHERES = {
    "sounding": {
        "kind": "sounding",
        "url": "https://weather.uwyo.edu/cgi-bin/sounding?x",
    },
    "forecast": {"kind": "forecast", "model": "GFS"},
    "forecast file": {"kind": "forecast", "file": {"name": "gfs.nc"}},
    "reanalysis": {
        "kind": "reanalysis",
        "file": {"name": "era5.nc"},
        "dictionary": "ECMWF",
    },
    "ensemble": {"kind": "ensemble", "model": "GEFS", "ensemble_member": 3},
}


@pytest.fixture(autouse=True)
def network_calls(monkeypatch):
    """Every way RocketPy reaches the network fails here, and is recorded."""
    calls = []

    def refuse(name):
        def call(*args, **kwargs):
            calls.append(name)
            raise ConnectionError(f"{name}: no network in these tests")

        return call

    for name in ("socket", "create_connection", "getaddrinfo"):
        monkeypatch.setattr(socket, name, refuse(f"socket.{name}"))
    for name in dir(rocketpy_environment):
        if name.startswith("fetch_"):
            monkeypatch.setattr(rocketpy_environment, name, refuse(name))
    monkeypatch.setattr(
        rocketpy_environment.netCDF4, "Dataset", refuse("netCDF4.Dataset")
    )
    return calls


def _spec(**changes) -> EnvironmentSpec:
    data = copy.deepcopy(CALISTO_CASE["environment"])
    data.update(changes)
    return EnvironmentSpec.model_validate(data)


def _only_problem(spec: EnvironmentSpec):
    with pytest.raises(BuildError) as error:
        build_environment(spec)
    (found,) = error.value.problems
    assert found.stage == "environment"
    assert found.severity == "error"
    return found


def test_the_standard_atmosphere():
    environment = build_environment(_spec())
    assert isinstance(environment, rocketpy.Environment)
    assert environment.atmospheric_model_type == "standard_atmosphere"
    assert environment.pressure(0) == pytest.approx(101325)
    assert environment.temperature(0) == pytest.approx(288.15)
    assert environment.wind_velocity_x(3000) == 0
    assert environment.wind_velocity_y(3000) == 0


def test_a_custom_atmosphere_of_constants():
    environment = build_environment(
        _spec(
            atmosphere={
                "kind": "custom",
                "pressure": 90000,
                "temperature": 280,
                "wind_u": 3,
                "wind_v": -2,
            }
        )
    )
    assert environment.atmospheric_model_type == "custom_atmosphere"
    assert environment.pressure(2000) == pytest.approx(90000)
    assert environment.temperature(2000) == pytest.approx(280)
    assert environment.wind_velocity_x(2000) == pytest.approx(3)
    assert environment.wind_velocity_y(2000) == pytest.approx(-2)


def test_a_custom_atmosphere_of_tables():
    environment = build_environment(
        _spec(
            atmosphere={
                "kind": "custom",
                "pressure": [[0, 101325], [2000, 79000]],
                "temperature": [[0, 288], [2000, 276]],
                "wind_u": [[0, 0], [2000, 10]],
                "wind_v": [[0, 4], [2000, 0]],
            }
        )
    )
    assert environment.pressure(1000) == pytest.approx(90162.5)
    assert environment.temperature(1000) == pytest.approx(282)
    assert environment.wind_velocity_x(1000) == pytest.approx(5)
    assert environment.wind_velocity_y(1000) == pytest.approx(2)


def test_a_custom_atmosphere_without_profiles_is_rocketpys_default():
    environment = build_environment(
        _spec(atmosphere={"kind": "custom", "wind_u": 3})
    )
    standard = rocketpy.Environment()
    assert environment.pressure(2000) == pytest.approx(standard.pressure(2000))
    assert environment.temperature(2000) == pytest.approx(
        standard.temperature(2000)
    )
    assert environment.wind_velocity_y(2000) == 0


@pytest.mark.parametrize(
    "atmosphere",
    NETWORK_ATMOSPHERES.values(),
    ids=NETWORK_ATMOSPHERES.keys(),
)
def test_an_atmosphere_from_the_network_flies_its_profile(
    atmosphere, network_calls
):
    environment = build_environment(
        _spec(
            atmosphere={**atmosphere, "resolved": PROFILE},
            date="2026-11-24T12:00:00Z",
        )
    )
    assert environment.atmospheric_model_type == "custom_atmosphere"
    # Halfway between the profile's two heights.
    assert environment.pressure(5700) == pytest.approx(55500)
    assert environment.temperature(5700) == pytest.approx(256.5)
    assert environment.wind_velocity_x(5700) == pytest.approx(8.5)
    assert environment.wind_velocity_y(5700) == pytest.approx(1.5)
    assert network_calls == []


@pytest.mark.parametrize(
    "atmosphere",
    NETWORK_ATMOSPHERES.values(),
    ids=NETWORK_ATMOSPHERES.keys(),
)
def test_an_atmosphere_not_fetched_yet_is_a_problem(atmosphere, network_calls):
    found = _only_problem(_spec(atmosphere=atmosphere))
    assert found.field == "atmosphere"
    assert found.part is None
    assert "has not been fetched yet" in found.message
    assert "must be fetched before a flight can be solved" in found.message
    assert network_calls == []


def test_the_elevation_given_is_used_whatever_its_source(network_calls):
    environment = build_environment(
        _spec(elevation=1401.5, elevation_source="open_elevation")
    )
    assert environment.elevation == 1401.5
    assert network_calls == []


def test_the_network_guard_catches_a_call():
    """The fixture would notice a build that went to the network."""
    with pytest.raises(ConnectionError):
        rocketpy.Environment(latitude=32.99, longitude=-106.97).set_elevation(
            "Open-Elevation"
        )


def test_the_site_date_and_gravity_reach_rocketpy():
    environment = build_environment(
        _spec(
            latitude=-21.96,
            longitude=-47.33,
            elevation=640,
            date="2026-11-24T12:30:00",
            timezone="America/Sao_Paulo",
            datum="WGS84",
            gravity=9.79,
            max_expected_height=6000,
            wind_gust={"wind_gust_x": 2.5, "wind_gust_y": -1.0},
        )
    )
    assert (environment.latitude, environment.longitude) == (-21.96, -47.33)
    assert environment.elevation == 640
    assert environment.timezone == "America/Sao_Paulo"
    assert environment.local_date.replace(tzinfo=None) == datetime(
        2026, 11, 24, 12, 30
    )
    assert environment.datetime_date == datetime(
        2026, 11, 24, 15, 30, tzinfo=timezone.utc
    )
    assert environment.datum == "WGS84"
    assert environment.gravity(0) == pytest.approx(9.79)
    assert environment.gravity(5000) == pytest.approx(9.79)
    assert environment.max_expected_height == 6000
    # The standard atmosphere has no wind: what blows is the gust.
    assert environment.wind_velocity_x(1000) == pytest.approx(2.5)
    assert environment.wind_velocity_y(1000) == pytest.approx(-1.0)
    assert environment.wind_speed(1000) == pytest.approx(
        (2.5**2 + 1.0**2) ** 0.5
    )


def test_a_date_with_its_offset_does_not_use_the_time_zone():
    environment = build_environment(
        _spec(date="2026-11-24T12:00:00+02:00", timezone="America/Denver")
    )
    assert environment.local_date.utcoffset() == timedelta(hours=2)
    assert environment.datetime_date == datetime(
        2026, 11, 24, 10, tzinfo=timezone.utc
    )


def test_a_gravity_table():
    environment = build_environment(
        _spec(gravity=[[0, 9.81], [10000, 9.78], [20000, 9.75]])
    )
    assert environment.gravity(0) == pytest.approx(9.81)
    assert environment.gravity(10000) == pytest.approx(9.78)


def test_without_gravity_it_is_rocketpys_somigliana():
    environment = build_environment(_spec(latitude=45))
    expected = rocketpy.Environment(latitude=45, elevation=1400)
    assert environment.gravity(3000) == pytest.approx(expected.gravity(3000))


def test_the_highest_altitude_is_kept_over_the_atmospheres():
    """RocketPy's constructor resets it with the standard atmosphere, and a
    custom atmosphere raises it to its tables: the spec's value stands."""
    environment = build_environment(
        _spec(
            atmosphere={"kind": "custom", "pressure": PROFILE["pressure"]},
            max_expected_height=4000,
        )
    )
    assert environment.max_expected_height == 4000


def test_a_wind_gust_is_added_to_the_atmospheres_wind():
    environment = build_environment(
        _spec(
            atmosphere={"kind": "custom", "wind_u": 3, "wind_v": 1},
            wind_gust={"wind_gust_x": 2, "wind_gust_y": -4},
        )
    )
    assert environment.wind_velocity_x(2000) == pytest.approx(5)
    assert environment.wind_velocity_y(2000) == pytest.approx(-3)


def test_an_unknown_time_zone_is_a_problem():
    found = _only_problem(
        _spec(date="2026-11-24T12:00:00", timezone="Mars/Olympus_Mons")
    )
    assert found.field == "timezone"
    assert "'Mars/Olympus_Mons' is not a known time zone" in found.message


@pytest.mark.filterwarnings("ignore::RuntimeWarning")  # RocketPy's numpy
@pytest.mark.parametrize(
    "gravity",
    [[[0, 9.81]], [[0, 9.81], [0, 9.80]]],
    ids=["one row", "one height twice"],
)
def test_a_gravity_table_rocketpy_refuses_is_a_problem(gravity):
    found = _only_problem(_spec(gravity=gravity))
    assert found.field == "gravity"
    assert found.message.startswith(
        "The gravity table needs at least two rows, at different heights"
    )


@pytest.mark.parametrize(
    "table", ["pressure", "temperature", "wind_u", "wind_v"]
)
def test_an_empty_atmosphere_table_is_a_problem(table):
    found = _only_problem(_spec(atmosphere={"kind": "custom", table: []}))
    assert found.field == "atmosphere"
    assert found.message.startswith(
        "Each table of the atmosphere needs at least one row"
    )


def test_a_highest_altitude_below_the_ground_is_a_problem():
    found = _only_problem(_spec(elevation=1400, max_expected_height=1000))
    assert found.field == "max_expected_height"
    assert found.message == (
        "Max expected height cannot be lower than the surface elevation."
    )


def test_an_error_that_is_not_a_refusal_is_left_as_it_is(monkeypatch):
    def broken(self, wind_gust_x, wind_gust_y):
        raise AttributeError("a bug, not a value refused")

    monkeypatch.setattr(rocketpy.Environment, "add_wind_gust", broken)
    with pytest.raises(AttributeError, match="a bug"):
        build_environment(
            _spec(wind_gust={"wind_gust_x": 1, "wind_gust_y": 1})
        )
