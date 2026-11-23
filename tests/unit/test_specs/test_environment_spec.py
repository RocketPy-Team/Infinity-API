import copy

import pytest
from pydantic import ValidationError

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


def _environment(**changes) -> dict:
    data = copy.deepcopy(CALISTO_CASE["environment"])
    data.update(changes)
    return data


def _round_trips(spec: EnvironmentSpec) -> None:
    dumped = spec.model_dump(mode="json")
    again = EnvironmentSpec.model_validate(dumped)
    assert again == spec
    assert again.model_dump(mode="json") == dumped


def test_calisto_environment_parses_and_round_trips():
    spec = EnvironmentSpec.model_validate(_environment())
    assert spec.atmosphere.kind == "standard"
    assert spec.elevation == 1400
    _round_trips(spec)


@pytest.mark.parametrize(
    "atmosphere",
    [
        {"kind": "standard"},
        {"kind": "custom", "pressure": 101325, "wind_u": 3.0},
        {
            "kind": "custom",
            "pressure": [[0, 101325], [1000, 90000]],
            "temperature": [[0, 288.15], [1000, 281.65]],
            "wind_u": [[0, 0], [1000, 5]],
            "wind_v": 1.5,
        },
        {
            "kind": "sounding",
            "url": "https://weather.uwyo.edu/cgi-bin/sounding?x",
            "resolved": PROFILE,
        },
        {"kind": "forecast", "model": "GFS", "resolved": PROFILE},
        {
            "kind": "forecast",
            "file": {"name": "gfs.nc", "covers": ["2026-11-23", "2026-11-30"]},
            "dictionary": "NOAA",
            "pressure_conversion_factor": "hPa",
        },
        {
            "kind": "reanalysis",
            "file": {"name": "era5.nc"},
            "dictionary": "ECMWF",
        },
        {"kind": "ensemble", "model": "GEFS", "ensemble_member": 3},
        {"kind": "ensemble", "file": {"name": "gefs.nc"}},
    ],
    ids=lambda atmosphere: atmosphere["kind"],
)
def test_every_atmosphere_parses_and_round_trips(atmosphere):
    spec = EnvironmentSpec.model_validate(
        _environment(atmosphere=atmosphere, date="2026-11-24T12:00:00")
    )
    assert spec.atmosphere.kind == atmosphere["kind"]
    _round_trips(spec)


def test_defaults_are_rocketpys():
    spec = EnvironmentSpec()
    assert (spec.latitude, spec.longitude, spec.elevation) == (0, 0, 0)
    assert spec.datum == "SIRGAS2000"
    assert spec.timezone == "UTC"
    assert spec.max_expected_height == 80000
    assert spec.gravity is None
    assert spec.date is None
    assert spec.atmosphere.kind == "standard"
    assert spec.elevation_source == "typed"


def test_a_custom_atmosphere_defaults_to_no_wind_and_standard_profiles():
    spec = EnvironmentSpec(atmosphere={"kind": "custom"})
    assert spec.atmosphere.pressure is None
    assert spec.atmosphere.temperature is None
    assert spec.atmosphere.wind_u == 0
    assert spec.atmosphere.wind_v == 0


@pytest.mark.parametrize("kind", ["forecast", "ensemble"])
def test_a_forecast_or_ensemble_needs_a_model_or_a_file(kind):
    with pytest.raises(ValidationError, match="give one of the two"):
        EnvironmentSpec(atmosphere={"kind": kind})


def test_a_forecast_cannot_have_both_a_model_and_a_file():
    with pytest.raises(ValidationError, match="give one of the two"):
        EnvironmentSpec(
            atmosphere={
                "kind": "forecast",
                "model": "GFS",
                "file": {"name": "gfs.nc"},
            }
        )


def test_a_reanalysis_needs_its_file():
    with pytest.raises(ValidationError, match="needs the file"):
        EnvironmentSpec(atmosphere={"kind": "reanalysis"})


def test_an_unknown_forecast_model_is_rejected():
    with pytest.raises(ValidationError):
        EnvironmentSpec(atmosphere={"kind": "forecast", "model": "ECMWF"})


def test_an_unknown_atmosphere_kind_is_rejected():
    with pytest.raises(ValidationError):
        EnvironmentSpec(atmosphere={"kind": "windy", "model": "ECMWF"})


def test_a_profile_needs_every_table():
    profile = {k: v for k, v in PROFILE.items() if k != "wind_v"}
    with pytest.raises(ValidationError, match="wind_v"):
        EnvironmentSpec(
            atmosphere={
                "kind": "forecast",
                "model": "GFS",
                "resolved": profile,
            }
        )


def test_the_wind_gust_takes_rocketpys_argument_names():
    spec = EnvironmentSpec(wind_gust={"wind_gust_x": 2.0, "wind_gust_y": -1})
    assert (spec.wind_gust.wind_gust_x, spec.wind_gust.wind_gust_y) == (2, -1)
    with pytest.raises(ValidationError):
        EnvironmentSpec(wind_gust={"x": 2.0, "y": -1})


@pytest.mark.parametrize(
    "changes",
    [{"latitude": 91}, {"longitude": -181}, {"datum": "ED50"}],
    ids=["latitude", "longitude", "datum"],
)
def test_values_out_of_range_are_rejected(changes):
    with pytest.raises(ValidationError):
        EnvironmentSpec.model_validate(_environment(**changes))


@pytest.mark.parametrize(
    "data",
    [
        _environment(atmospheric_model_type="standard_atmosphere"),
        _environment(atmosphere={"kind": "standard", "file": "x"}),
        _environment(wind_gust={"wind_gust_x": 1, "wind_gust_y": 1, "z": 1}),
    ],
    ids=["environment", "atmosphere", "wind gust"],
)
def test_an_unknown_field_is_rejected(data):
    with pytest.raises(ValidationError, match="Extra inputs"):
        EnvironmentSpec.model_validate(data)
