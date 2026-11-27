"""Fetching an atmosphere with RocketPy, offline: the weather files are small
netCDF files written here, the servers are fakes, and every way RocketPy
reaches the network fails."""

import socket
import warnings
from datetime import datetime, timezone
from types import SimpleNamespace

import numpy as np
import pytest
import requests
import rocketpy.environment.environment as rocketpy_environment
import rocketpy.environment.fetchers as rocketpy_fetchers
from rocketpy.environment.tools import geodesic_to_lambert_conformal

from engine.builders import atmosphere
from engine.builders.atmosphere import (
    FETCH_ATTEMPTS,
    fetch_profile,
    find_elevation,
    lambert_conformal_to_geodesic,
)
from engine.builders.environment import build_environment
from engine.jobs.runner import run_atmosphere_fetch
from engine.specs.common import BuildError
from engine.specs.environment import EnvironmentSpec, Profile

SITE = {"latitude": 32.99, "longitude": -106.97, "elevation": 1400.0}
LAUNCH = "2026-11-26T09:00:00Z"

# One column of the atmosphere, the same at every grid point and time.
PRESSURES = [100000.0, 85000.0, 70000.0, 50000.0, 30000.0, 10000.0]
HEIGHTS = [100.0, 1450.0, 3000.0, 5600.0, 9200.0, 16200.0]
TEMPERATURES = [300.0, 290.0, 280.0, 260.0, 230.0, 210.0]
WIND_U = [1.0, 2.0, 3.0, 4.0, 5.0, 6.0]
WIND_V = [0.0, -1.0, -2.0, -3.0, -4.0, -5.0]

SOUNDING_URL = (
    "https://weather.uwyo.edu/cgi-bin/sounding?region=naconf"
    "&TYPE=TEXT%3ALIST&YEAR=2026&MONTH=11&FROM=2612&TO=2612&STNM=72364"
)
SOUNDING_PAGE = """<HTML><BODY><H2>72364 EPZ Santa Teresa</H2>
<PRE>
-----------------------------------------------------------------------------
   PRES   HGHT   TEMP   DWPT   RELH   MIXR   DRCT   SKNT   THTA   THTE   THTV
    hPa     m      C      C      %    g/kg    deg   knot     K      K      K
-----------------------------------------------------------------------------
  880.0   1252   12.0    2.0     50   5.00    180     10  296.0  311.0  297.0
  700.0   3100    2.0  -10.0     40   2.00    270     20  304.0  310.0  304.4
  500.0   5800  -15.0  -30.0     30   0.50    270     40  314.0  316.0  314.1
</PRE><H3>Station information and sounding indices</H3><PRE>
                         Station identifier: EPZ
                             Station number: 72364
                           Observation time: 261126/1200
                           Station latitude: 31.87
                          Station longitude: -106.70
                          Station elevation: 1252.0
</PRE></BODY></HTML>
"""


@pytest.fixture(autouse=True)
def network_calls(monkeypatch):
    """Every way RocketPy reaches the network fails here, and is recorded.
    A test that needs a server replaces the one fetcher it needs."""
    calls = []

    def refuse(name):
        def call(*args, **kwargs):
            calls.append(name)
            raise ConnectionError(f"{name}: no network in these tests")

        return call

    for name in ("create_connection", "getaddrinfo"):
        monkeypatch.setattr(socket, name, refuse(f"socket.{name}"))
    for name in dir(rocketpy_environment):
        if name.startswith("fetch_"):
            monkeypatch.setattr(rocketpy_environment, name, refuse(name))
    monkeypatch.setattr(
        rocketpy_fetchers.requests, "get", refuse("requests.get")
    )
    return calls


@pytest.fixture(autouse=True)
def _quiet():
    # RocketPy warns when the launch time falls between two of the file's.
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        yield


def _spec(atmosphere, **changes) -> EnvironmentSpec:
    data = {**SITE, "date": LAUNCH, "atmosphere": atmosphere, **changes}
    return EnvironmentSpec.model_validate(data)


def _only_problem(spec, file=None, field="atmosphere"):
    with pytest.raises(BuildError) as error:
        fetch_profile(spec, file)
    (found,) = error.value.problems
    assert (found.stage, found.field) == ("environment", field)
    return found.message


# ---- weather files ----


def write_gfs_file(path, *, lats=None, lons=None, members=None):
    """A GFS-shaped file (RocketPy's "GFS" dictionary), or a GEFS-shaped
    one (its "GEFS" dictionary) with ``members``: five times, three hours
    apart, from 2026-11-26 00:00 UTC, and a model run per time."""
    import netCDF4

    lats = lats or [32.5, 32.75, 33.0, 33.25]
    lons = lons or [252.75, 253.0, 253.25]
    gefs = members is not None
    names = (
        ("lev", "tmpprs", "hgtprs", "ugrdprs", "vgrdprs")
        if gefs
        else (
            "isobaric",
            "Temperature_isobaric",
            "Geopotential_height_isobaric",
            "u-component_of_wind_isobaric",
            "v-component_of_wind_isobaric",
        )
    )
    level, temperature, height, u, v = names
    with netCDF4.Dataset(path, "w") as data:
        data.createDimension("time", 5)
        data.createDimension(level, len(PRESSURES))
        data.createDimension("lat", len(lats))
        data.createDimension("lon", len(lons))
        time = data.createVariable("time", "f8", ("time",))
        time.units = "Hour since 2026-11-26T00:00:00Z"
        time[:] = [0, 3, 6, 9, 12]
        run = data.createVariable("reftime", "f8", ("time",))
        run.units = time.units
        run.standard_name = "forecast_reference_time"
        run[:] = [0, 0, 6, 6, 6]
        data.createVariable("lat", "f8", ("lat",))[:] = lats
        data.createVariable("lon", "f8", ("lon",))[:] = lons
        data.createVariable(level, "f8", (level,))[:] = (
            np.array(PRESSURES) / 100 if gefs else PRESSURES
        )
        dims = ("time", level, "lat", "lon")
        shape = (5, len(PRESSURES), len(lats), len(lons))
        if gefs:
            data.createDimension("ens", members)
            data.createVariable("ens", "f8", ("ens",))[:] = range(members)
            dims = ("ens",) + dims
            shape = (members,) + shape
        for name, column in (
            (temperature, TEMPERATURES),
            (height, HEIGHTS),
            (u, WIND_U),
            (v, WIND_V),
        ):
            values = np.broadcast_to(
                np.array(column)[:, None, None], shape
            ).copy()
            if gefs:  # each member's wind a little stronger
                values += np.arange(members).reshape(-1, 1, 1, 1, 1) * (
                    name in (u, v)
                )
            data.createVariable(name, "f8", dims)[:] = values
        if not gefs:
            surface = data.createVariable(
                "Geopotential_height_surface", "f8", ("time", "lat", "lon")
            )
            surface[:] = 1400.0
    return str(path)


NAM_PROJECTION = {
    "grid_mapping_name": "lambert_conformal_conic",
    "latitude_of_projection_origin": 25.0,
    "longitude_of_central_meridian": 265.0,
    "standard_parallel": 25.0,
    "earth_radius": 6371229.0,
}


def write_nam_file(path):
    """A NAM-shaped file (RocketPy's "NAM" dictionary): a Lambert conformal
    grid of x and y in km, 12 km apart around the site."""
    import netCDF4

    x0, y0 = geodesic_to_lambert_conformal(
        SITE["latitude"],
        SITE["longitude"],
        SimpleNamespace(**NAM_PROJECTION),
        x_units="km",
    )
    with netCDF4.Dataset(path, "w") as data:
        data.createDimension("time", 5)
        data.createDimension("isobaric", len(PRESSURES))
        data.createDimension("y", 2)
        data.createDimension("x", 2)
        time = data.createVariable("time", "f8", ("time",))
        time.units = "Hour since 2026-11-26T00:00:00Z"
        time[:] = [0, 3, 6, 9, 12]
        x = data.createVariable("x", "f8", ("x",))
        x.units = "km"
        x[:] = [x0 - 6, x0 + 6]
        y = data.createVariable("y", "f8", ("y",))
        y.units = "km"
        y[:] = [y0 - 6, y0 + 6]
        projection = data.createVariable(
            "LambertConformal_Projection", "i4", ()
        )
        for key, value in NAM_PROJECTION.items():
            projection.setncattr(key, value)
        data.createVariable("isobaric", "f8", ("isobaric",))[:] = PRESSURES
        for name, column in (
            ("Temperature_isobaric", TEMPERATURES),
            ("Geopotential_height_isobaric", HEIGHTS),
            ("u-component_of_wind_isobaric", WIND_U),
            ("v-component_of_wind_isobaric", WIND_V),
        ):
            data.createVariable(name, "f8", ("time", "isobaric", "y", "x"))[
                :
            ] = np.broadcast_to(
                np.array(column)[:, None, None], (5, len(PRESSURES), 2, 2)
            )
    return str(path)


@pytest.fixture
def gfs_file(tmp_path):
    return write_gfs_file(tmp_path / "gfs.nc")


def _serve_model(monkeypatch, name, path, seen=None):
    """RocketPy's fetcher of the latest run of a model, giving ``path``."""
    import netCDF4

    def fetch(max_attempts=10, base_delay=2):
        if seen is not None:
            seen.append(max_attempts)
        return netCDF4.Dataset(path)

    monkeypatch.setattr(rocketpy_environment, name, fetch)


# ---- a forecast ----


def test_a_forecast_file_gives_the_tables_rocketpy_built(gfs_file):
    spec = _spec(
        {"kind": "forecast", "file": {"name": "gfs.nc"}, "dictionary": "GFS"}
    )
    steps = []
    profile = fetch_profile(spec, gfs_file, report=lambda *a: steps.append(a))

    assert [t for _, t in profile.temperature] == TEMPERATURES
    assert [u for _, u in profile.wind_u] == WIND_U
    assert [v for _, v in profile.wind_v] == WIND_V
    assert [p for _, p in profile.pressure] == PRESSURES
    heights = [h for h, _ in profile.pressure]
    # Geopotential heights made geometric by RocketPy, a little higher
    assert heights == sorted(heights)
    assert all(g >= h for g, h in zip(heights, HEIGHTS))
    assert heights[1] == pytest.approx(1450, abs=1)

    assert profile.valid_for.date == datetime(
        2026, 11, 26, 9, tzinfo=timezone.utc
    )
    assert (profile.valid_for.latitude, profile.valid_for.longitude) == (
        32.99,
        -106.97,
    )
    assert profile.fetched_at.tzinfo is not None

    source = profile.source
    assert source.kind == "forecast" and source.model is None
    assert (source.file, source.url, source.dictionary) == (
        "gfs.nc",
        None,
        "GFS",
    )
    assert source.init_date == datetime(2026, 11, 26, 6, tzinfo=timezone.utc)
    assert source.covers == (
        datetime(2026, 11, 26, 0, tzinfo=timezone.utc),
        datetime(2026, 11, 26, 12, tzinfo=timezone.utc),
    )
    assert source.interval_hours == 3
    assert {(p.latitude, p.longitude) for p in source.grid} == {
        (32.75, -107.0),
        (32.75, -106.75),
        (33.0, -107.0),
        (33.0, -106.75),
    }
    assert source.levels == 6
    assert source.top == pytest.approx(heights[-1])
    assert [stage for _, stage, _ in steps] == ["reading", "interpolating"]
    assert steps[0][2] == "Reading gfs.nc"


def test_a_fetched_profile_is_flown_as_the_spec_resolved(gfs_file):
    spec = _spec(
        {"kind": "forecast", "file": {"name": "gfs.nc"}, "dictionary": "GFS"}
    )
    profile = fetch_profile(spec, gfs_file)
    flown = spec.model_copy(deep=True)
    flown.atmosphere.resolved = Profile.model_validate(
        profile.model_dump(mode="json")
    )
    environment = build_environment(flown)
    assert environment.temperature(profile.temperature[2][0]) == (
        pytest.approx(TEMPERATURES[2])
    )


def test_the_latest_run_of_a_model_is_fetched_by_rocketpy(
    monkeypatch, gfs_file
):
    tries = []
    _serve_model(monkeypatch, "fetch_gfs_file_return_dataset", gfs_file, tries)
    steps = []
    profile = fetch_profile(
        _spec({"kind": "forecast", "model": "GFS"}),
        report=lambda *a: steps.append(a),
    )
    assert [t for _, t in profile.temperature] == TEMPERATURES
    source = profile.source
    assert (source.model, source.file, source.dictionary) == (
        "GFS",
        None,
        "GFS",
    )
    assert source.init_date == datetime(2026, 11, 26, 6, tzinfo=timezone.utc)
    assert len(source.grid) == 4
    # A few tries, not RocketPy's ten
    assert tries == [FETCH_ATTEMPTS]
    assert [message for _, _, message in steps] == [
        "Contacting thredds.ucar.edu",
        "Reading the latest GFS forecast",
        "Interpolating to the site",
    ]
    fractions = [fraction for fraction, _, _ in steps]
    assert fractions == sorted(fractions)


def test_a_lambert_grid_is_given_back_in_degrees(monkeypatch, tmp_path):
    path = write_nam_file(tmp_path / "nam.nc")
    _serve_model(monkeypatch, "fetch_nam_file_return_dataset", path)
    profile = fetch_profile(_spec({"kind": "forecast", "model": "NAM"}))
    grid = profile.source.grid
    assert len(grid) == 4
    for point in grid:
        # 6 km from the site each way: a few hundredths of a degree
        assert abs(point.latitude - SITE["latitude"]) < 0.1
        assert abs(point.longitude - SITE["longitude"]) < 0.1
    assert len({(p.latitude, p.longitude) for p in grid}) == 4


def test_the_lambert_inverse_takes_a_point_back_where_rocketpy_put_it():
    projection = SimpleNamespace(
        **{**NAM_PROJECTION, "standard_parallel": [25.0, 35.0]}
    )
    for lat, lon in ((32.99, -106.97), (45.0, -80.0), (20.0, 250.0)):
        x, y = geodesic_to_lambert_conformal(lat, lon, projection, "km")
        back = lambert_conformal_to_geodesic(x, y, vars(projection), "km")
        assert back[0] == pytest.approx(lat, abs=1e-9)
        assert (back[1] - lon) % 360 == pytest.approx(0, abs=1e-9)


def test_an_ensemble_flies_the_member_chosen(tmp_path):
    path = write_gfs_file(tmp_path / "gefs.nc", members=3)
    spec = _spec(
        {
            "kind": "ensemble",
            "file": {"name": "gefs.nc"},
            "dictionary": "GEFS",
            "pressure_conversion_factor": "hPa",
            "ensemble_member": 2,
        }
    )
    profile = fetch_profile(spec, path)
    assert [u for _, u in profile.wind_u] == [u + 2 for u in WIND_U]
    assert [p for _, p in profile.pressure] == pytest.approx(PRESSURES)
    source = profile.source
    assert (source.kind, source.members, source.ensemble_member) == (
        "ensemble",
        3,
        2,
    )
    assert source.pressure_conversion_factor == "hPa"


def test_a_reanalysis_has_no_model_run_unless_the_file_names_one(tmp_path):
    import netCDF4

    path = write_gfs_file(tmp_path / "era.nc")
    with netCDF4.Dataset(path, "a") as data:
        data.renameVariable("reftime", "something_else")
        data.variables["something_else"].standard_name = "time"
    spec = _spec(
        {
            "kind": "reanalysis",
            "file": {"name": "era.nc"},
            "dictionary": "GFS",
        }
    )
    source = fetch_profile(spec, path).source
    assert source.kind == "reanalysis"
    assert source.init_date is None
    assert source.covers is not None


# ---- a sounding ----


def _serve_sounding(monkeypatch, page=SOUNDING_PAGE, error=None):
    asked = []

    def fetch(url):
        asked.append(url)
        if error is not None:
            raise error
        return SimpleNamespace(text=page)

    monkeypatch.setattr(rocketpy_environment, "fetch_wyoming_sounding", fetch)
    return asked


def test_a_sounding_gives_its_rows(monkeypatch):
    asked = _serve_sounding(monkeypatch)
    steps = []
    profile = fetch_profile(
        _spec({"kind": "sounding", "url": SOUNDING_URL}, date=None),
        report=lambda *a: steps.append(a),
    )
    assert asked == [SOUNDING_URL]
    assert [p for _, p in profile.pressure] == [88000.0, 70000.0, 50000.0]
    assert profile.temperature[0][1] == pytest.approx(285.15)
    # 10 knots from the south: blowing north
    assert profile.wind_u[0][1] == pytest.approx(0, abs=1e-9)
    assert profile.wind_v[0][1] == pytest.approx(10 * 1.852 / 3.6)
    assert profile.source.kind == "sounding"
    assert profile.source.url == SOUNDING_URL
    assert profile.source.levels == 3
    assert steps[0][2] == "Contacting weather.uwyo.edu"
    # Without a date, the profile holds for the instant it was fetched
    assert profile.valid_for.date == profile.fetched_at


@pytest.mark.parametrize(
    "error, words",
    [
        (
            requests.ConnectionError("Max retries exceeded"),
            "Could not reach weather.uwyo.edu: check the internet "
            "connection, or try again later (RocketPy: Max retries exceeded)",
        ),
        (
            ValueError(
                "Can't get 72364 EPZ Observations at 12Z 26 Nov 2026. "
                "Check station number and date."
            ),
            "Wyoming has no sounding for this station and time: check the "
            "station number and the date in the address",
        ),
        (
            ValueError(
                "Invalid OUTPUT: specified. Make sure the output is Text: "
                "List."
            ),
            "The sounding is not shown as Text: List: choose that output",
        ),
        (
            ImportError(f"Unable to load {SOUNDING_URL}."),
            "weather.uwyo.edu did not return the sounding: check the "
            "address, or try again later",
        ),
    ],
)
def test_a_sounding_that_fails_says_what_to_do(monkeypatch, error, words):
    _serve_sounding(monkeypatch, error=error)
    message = _only_problem(_spec({"kind": "sounding", "url": SOUNDING_URL}))
    assert message.startswith(words)
    assert "(RocketPy: " in message


def test_a_page_that_is_not_a_sounding_table(monkeypatch):
    _serve_sounding(monkeypatch, page="<html>Hello</html>")
    message = _only_problem(_spec({"kind": "sounding", "url": SOUNDING_URL}))
    assert message.startswith(
        "The page at this address is not a sounding table RocketPy can read"
    )


def test_a_rocketpy_before_wyomings_present_pages_is_named(monkeypatch):
    _serve_sounding(monkeypatch, page="<html>Hello</html>")
    monkeypatch.setattr(atmosphere, "ROCKETPY_VERSION", "1.12.1")
    monkeypatch.setattr(atmosphere, "reads_present_soundings", lambda: False)
    message = _only_problem(_spec({"kind": "sounding", "url": SOUNDING_URL}))
    assert message.endswith(
        "This engine runs RocketPy 1.12.1, which cannot read Wyoming's "
        "present pages: RocketPy reads them from version 1.13 on."
    )

    monkeypatch.setattr(atmosphere, "reads_present_soundings", lambda: True)
    message = _only_problem(_spec({"kind": "sounding", "url": SOUNDING_URL}))
    assert "This engine runs" not in message


@pytest.mark.parametrize(
    "version, reads",
    [
        ("1.12.1", False),
        ("1.13.0", True),
        ("1.13.0.post1", True),
        ("2.0.0", True),
        ("unknown", True),
    ],
)
def test_the_rocketpy_that_reads_wyomings_present_pages(version, reads):
    assert atmosphere.reads_present_soundings(version) is reads


def test_an_address_that_is_not_wyoming_is_refused_unasked(monkeypatch):
    asked = _serve_sounding(monkeypatch)
    message = _only_problem(
        _spec({"kind": "sounding", "url": "https://example.com/sounding"})
    )
    assert message == (
        "'https://example.com/sounding' is not a University of Wyoming "
        "sounding: copy the address of a sounding shown as Text: List on "
        "weather.uwyo.edu."
    )
    assert asked == []


# ---- what keeps a forecast, a reanalysis or an ensemble from a fetch ----


def test_a_server_that_does_not_answer(monkeypatch, network_calls):
    def fetch(max_attempts=10, base_delay=2):
        raise RuntimeError(
            "Unable to load latest weather data for GFS through "
            "https://thredds.ucar.edu/thredds/dodsC/grib/NCEP/GFS/"
            "Global_0p25deg/Best"
        )

    monkeypatch.setattr(
        rocketpy_environment, "fetch_gfs_file_return_dataset", fetch
    )
    message = _only_problem(_spec({"kind": "forecast", "model": "GFS"}))
    assert message.startswith(
        "Could not reach thredds.ucar.edu for the latest GFS forecast: "
        "check the internet connection, or try again later (RocketPy: "
        "Unable to load latest weather data for GFS"
    )


def test_a_model_rocketpy_refuses_is_not_fetched(network_calls):
    message = _only_problem(_spec({"kind": "forecast", "model": "HIRESW"}))
    assert message.startswith(
        "RocketPy cannot fetch the latest HIRESW forecast at the moment: "
        "use another model, or a file (RocketPy: The HIRESW"
    )
    assert network_calls == []


def test_a_date_outside_the_forecast(gfs_file):
    spec = _spec(
        {"kind": "forecast", "file": {"name": "gfs.nc"}, "dictionary": "GFS"},
        date="2026-12-10T12:00:00Z",
    )
    message = _only_problem(spec, gfs_file)
    assert message.startswith(
        "The launch date, 2026-12-10 12:00 UTC, is outside the times "
        "'gfs.nc' holds, from 2026-11-26 00:00 to 2026-11-26 12:00 UTC: "
        "choose a date within them (RocketPy: Chosen launch time is not "
        "available"
    )


def test_a_site_outside_the_model(gfs_file):
    spec = _spec(
        {"kind": "forecast", "file": {"name": "gfs.nc"}, "dictionary": "GFS"},
        latitude=-30.0,
    )
    message = _only_problem(spec, gfs_file)
    assert message.startswith(
        "The site is outside the area 'gfs.nc' covers: choose a site "
        "inside it, or another source (RocketPy: Latitude not inside region"
    )


def test_a_missing_file(tmp_path):
    path = str(tmp_path / "gone.nc")
    spec = _spec(
        {
            "kind": "reanalysis",
            "file": {"name": "gone.nc"},
            "dictionary": "GFS",
        }
    )
    assert _only_problem(spec, path) == (
        f"The file '{path}' was not found: check that it is still there, "
        "or choose it again."
    )


def test_a_file_that_is_not_netcdf(tmp_path):
    path = tmp_path / "notes.nc"
    path.write_text("not a weather file")
    spec = _spec(
        {
            "kind": "reanalysis",
            "file": {"name": "notes.nc"},
            "dictionary": "GFS",
        }
    )
    assert _only_problem(spec, str(path)).startswith(
        "'notes.nc' could not be read as a netCDF file (RocketPy: "
    )


def test_a_file_kept_by_name_only_must_be_chosen_again():
    spec = _spec({"kind": "reanalysis", "file": {"name": "era5.nc"}})
    assert _only_problem(spec) == (
        "Choose the file 'era5.nc' again: the project keeps only its name, "
        "and reading it needs the file itself."
    )


def test_an_unreachable_opendap_address(monkeypatch):
    import netCDF4

    def refuse(path):
        raise OSError(-70, "NetCDF: DAP server error")

    monkeypatch.setattr(netCDF4, "Dataset", refuse)
    url = "https://example.org/thredds/dodsC/era5"
    spec = _spec(
        {"kind": "reanalysis", "file": {"name": "era5"}, "dictionary": "GFS"}
    )
    assert _only_problem(spec, url).startswith(
        f"Could not open '{url}': check the address and the internet "
        "connection (RocketPy: "
    )


def test_a_file_without_its_dictionary(gfs_file):
    spec = _spec({"kind": "reanalysis", "file": {"name": "gfs.nc"}})
    assert _only_problem(spec, gfs_file).startswith(
        "Name the variables of 'gfs.nc' (its dictionary), such as 'ECMWF' "
        "or 'GFS': RocketPy cannot tell them from the file alone"
    )


def test_a_dictionary_rocketpy_does_not_know(gfs_file):
    spec = _spec(
        {"kind": "reanalysis", "file": {"name": "gfs.nc"}, "dictionary": "X"}
    )
    assert _only_problem(spec, gfs_file).startswith(
        "'X' is not one of RocketPy's dictionaries: use one of its names"
    )


def test_a_file_whose_variables_do_not_match(tmp_path):
    import netCDF4

    path = write_gfs_file(tmp_path / "odd.nc")
    with netCDF4.Dataset(path, "a") as data:
        data.renameVariable("u-component_of_wind_isobaric", "wind")
    spec = _spec(
        {"kind": "reanalysis", "file": {"name": "odd.nc"}, "dictionary": "GFS"}
    )
    assert _only_problem(spec, path).startswith(
        "The variables of 'odd.nc' do not match the 'GFS' dictionary: "
        "choose the one the file was made with (RocketPy: Unable to read "
        "wind-u component"
    )


def test_an_ensemble_member_the_file_does_not_have(tmp_path):
    path = write_gfs_file(tmp_path / "gefs.nc", members=2)
    spec = _spec(
        {
            "kind": "ensemble",
            "file": {"name": "gefs.nc"},
            "dictionary": "GEFS",
            "pressure_conversion_factor": "hPa",
            "ensemble_member": 5,
        }
    )
    assert _only_problem(spec, path) == (
        "'gefs.nc' has 2 members, numbered 0 to 1: choose one of them "
        "(RocketPy: Please choose member from 0 to 1)."
    )


def test_a_forecast_needs_a_date(gfs_file):
    spec = _spec({"kind": "forecast", "model": "GFS"}, date=None)
    assert _only_problem(spec, field="date") == (
        "Set the launch date and time: the latest GFS forecast is read for "
        "one instant."
    )


def test_an_unknown_time_zone(gfs_file):
    spec = _spec({"kind": "forecast", "model": "GFS"}, timezone="Mars/Base")
    message = _only_problem(spec, field="timezone")
    assert "'Mars/Base' is not a known time zone" in message


@pytest.mark.parametrize("kind", ["standard", "custom"])
def test_nothing_to_fetch(kind, network_calls):
    assert _only_problem(_spec({"kind": kind})) == (
        f"There is nothing to fetch for the {kind} atmosphere: it is flown "
        "as it is set here."
    )
    assert network_calls == []


# ---- the job ----


def test_the_job_returns_the_profile(gfs_file):
    result = run_atmosphere_fetch(
        {
            "environment": _spec(
                {
                    "kind": "forecast",
                    "file": {"name": "gfs.nc"},
                    "dictionary": "GFS",
                }
            ).model_dump(mode="json"),
            "file": gfs_file,
        },
        report=lambda *a: None,
    )
    assert result["status"] == "fetched" and result["problems"] == []
    assert result["profile"]["source"]["levels"] == 6


def test_a_fetch_that_fails_is_a_job_that_completes(network_calls):
    result = run_atmosphere_fetch(
        {
            "environment": _spec(
                {"kind": "forecast", "model": "HIRESW"}
            ).model_dump(mode="json")
        },
        report=lambda *a: None,
    )
    assert result["status"] == "failed" and result["profile"] is None
    (found,) = result["problems"]
    assert (found["stage"], found["field"]) == ("environment", "atmosphere")


# ---- the elevation ----


def test_the_elevation_open_elevation_gives(monkeypatch):
    asked = []

    def fetch(lat, lon):
        asked.append((lat, lon))
        return 1401

    monkeypatch.setattr(rocketpy_fetchers, "fetch_open_elevation", fetch)
    found = find_elevation(32.99, -106.97)
    assert (found.elevation, found.problems) == (1401.0, [])
    assert asked == [(32.99, -106.97)]


def test_open_elevation_out_of_reach(monkeypatch):
    def fetch(lat, lon):
        raise RuntimeError("Unable to reach Open-Elevation API servers.")

    monkeypatch.setattr(rocketpy_fetchers, "fetch_open_elevation", fetch)
    found = find_elevation(32.99, -106.97)
    assert found.elevation is None
    (problem,) = found.problems
    assert (problem.stage, problem.field) == ("environment", "elevation")
    assert problem.message == (
        "Could not reach Open-Elevation: check the internet connection, or "
        "type the site's elevation (RocketPy: Unable to reach "
        "Open-Elevation API servers)."
    )


def test_open_elevation_without_an_answer(monkeypatch):
    def fetch(lat, lon):
        raise KeyError("results")

    monkeypatch.setattr(rocketpy_fetchers, "fetch_open_elevation", fetch)
    (problem,) = find_elevation(32.99, -106.97).problems
    assert problem.message == (
        "Open-Elevation gave no elevation for this point: type the site's "
        "elevation (RocketPy: results)."
    )
