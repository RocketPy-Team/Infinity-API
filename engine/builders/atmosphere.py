"""Fetching an atmosphere's profile: a Wyoming sounding, a forecast, a
reanalysis or an ensemble, read by RocketPy and kept as the four tables a
flight is flown from (``Profile``).

This is the only place an atmosphere is downloaded or read from a file.
RocketPy does the fetching and the interpolation to the site, with its own
``Environment.set_atmospheric_model``; the tables are then read from the
functions it built, so a profile holds exactly the rows RocketPy would fly.

Whatever goes wrong (no connection, a server that does not answer, a date
or a site outside the data, a page that is not a sounding, a missing file)
is raised as a :class:`BuildError` with one problem saying what to do.
"""

from __future__ import annotations

import inspect
import os
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Callable, Optional
from urllib.parse import urlparse

import numpy as np

from engine.rocketpy_info import ROCKETPY_VERSION
from engine.specs.common import BuildError, Table, problem
from engine.specs.environment import (
    EnsembleAtmosphere,
    EnvironmentSpec,
    GridPoint,
    Profile,
    ProfileSource,
    ProfileValidity,
    SoundingAtmosphere,
    StandardAtmosphere,
)

if TYPE_CHECKING:
    from rocketpy import Environment

# RocketPy tries the latest run of a model up to ten times, waiting up to
# ten minutes between tries. A person waiting on a page is better told
# after a few tries that the server does not answer.
FETCH_ATTEMPTS = 3

# Where RocketPy's fetchers for the latest run of each model go.
MODEL_HOSTS = {
    "AIGFS": "thredds.ucar.edu",
    "GFS": "thredds.ucar.edu",
    "NAM": "thredds.ucar.edu",
    "RAP": "thredds.ucar.edu",
    "HRRR": "thredds.ucar.edu",
    "HIRESW": "nomads.ncep.noaa.gov",
    "GEFS": "nomads.ncep.noaa.gov",
}

# RocketPy's ``type`` for each atmosphere that is fetched.
ROCKETPY_TYPES = {
    "sounding": "wyoming_sounding",
    "forecast": "Forecast",
    "reanalysis": "Reanalysis",
    "ensemble": "Ensemble",
}

WYOMING = "weather.uwyo.edu"


def _silent(*_args) -> None:
    return None


def fetch_profile(
    spec: EnvironmentSpec,
    file: Optional[str] = None,
    *,
    report: Callable = _silent,
) -> Profile:
    """Fetch the atmosphere of ``spec`` with RocketPy, for its site, date,
    time zone and datum. ``file`` is the path or the OPeNDAP address of the
    data file, for an atmosphere read from one.

    ``report(fraction, stage, message)`` is told each step in plain words.
    Raises :class:`BuildError` with one problem when nothing is fetched.
    """
    atmosphere = spec.atmosphere
    if atmosphere.kind not in ROCKETPY_TYPES:
        raise _failed(
            f"There is nothing to fetch for the {atmosphere.kind} "
            "atmosphere: it is flown as it is set here."
        )
    environment = _site(spec)
    if isinstance(atmosphere, SoundingAtmosphere):
        source = _fetch_sounding(environment, atmosphere, report)
    else:
        source = _fetch_weather(environment, atmosphere, file, report)

    tables = profile_tables(environment)
    if any(not rows for rows in tables.values()):
        raise _failed(
            f"RocketPy read no usable rows from {_what(atmosphere, file)}: "
            "check that it holds the site and the launch date."
        )
    source.levels = len(tables["wind_u"])
    source.top = max(rows[-1][0] for rows in tables.values())

    now = datetime.now(timezone.utc)
    # A sounding needs no date: without one it holds for whenever it is
    # flown, and the instant it was fetched for is now.
    date = environment.datetime_date or now
    return Profile(
        fetched_at=now,
        valid_for=ProfileValidity(
            date=date.astimezone(timezone.utc),
            latitude=spec.latitude,
            longitude=spec.longitude,
        ),
        source=source,
        **tables,
    )


def profile_tables(environment: Environment) -> dict[str, Table]:
    """The four tables of a ``Profile`` from what RocketPy built: after a
    sounding, a forecast, a reanalysis or an ensemble, its pressure,
    temperature and wind functions are each a table of (height above sea
    level, value) rows, which is what a custom atmosphere takes back.

    Rows are sorted by height; a row RocketPy left without a number is
    dropped, as a project file cannot hold one.
    """
    functions = {
        "pressure": environment.pressure,
        "temperature": environment.temperature,
        "wind_u": environment.wind_velocity_x,
        "wind_v": environment.wind_velocity_y,
    }
    tables: dict[str, Table] = {}
    for name, function in functions.items():
        source = function.source
        if not (isinstance(source, np.ndarray) and source.ndim == 2):
            tables[name] = []
            continue
        rows = np.asarray(np.ma.filled(source, np.nan), dtype=float)[:, :2]
        rows = rows[np.isfinite(rows).all(axis=1)]
        rows = rows[np.argsort(rows[:, 0], kind="stable")]
        tables[name] = [(float(h), float(v)) for h, v in rows]
    return tables


# ---- the site ----


def _site(spec: EnvironmentSpec) -> Environment:
    """RocketPy's ``Environment`` for the site, date, time zone and datum of
    ``spec``, built as a flight builds it. The gravity and the wind gust do
    not change what is fetched, so a problem with either does not stop a
    fetch."""
    from engine.builders.environment import build_environment

    return build_environment(
        spec.model_copy(
            update={
                "atmosphere": StandardAtmosphere(),
                "wind_gust": None,
                "gravity": None,
            }
        )
    )


# ---- a sounding ----


def _fetch_sounding(
    environment: Environment,
    atmosphere: SoundingAtmosphere,
    report: Callable,
) -> ProfileSource:
    url = atmosphere.url.strip()
    parsed = urlparse(url)
    host = parsed.hostname or ""
    if parsed.scheme not in ("http", "https") or not (
        host == "uwyo.edu" or host.endswith(".uwyo.edu")
    ):
        # Refused before RocketPy is asked: it would try the address five
        # times, a minute in all, before giving up on it.
        raise _failed(
            f"'{url}' is not a University of Wyoming sounding: copy the "
            "address of a sounding shown as Text: List on "
            f"{WYOMING}."
        )
    report(0.1, "contacting", f"Contacting {host}")
    try:
        environment.set_atmospheric_model(
            type=ROCKETPY_TYPES["sounding"], file=url
        )
    except Exception as error:  # noqa: BLE001 - each becomes a problem
        raise _failed(sounding_message(error, host)) from error
    report(0.85, "reading", "Reading the sounding's table")
    return ProfileSource(kind="sounding", url=url)


def sounding_message(error: BaseException, host: str = WYOMING) -> str:
    """What to do about ``error``, raised while RocketPy fetched or read a
    Wyoming sounding."""
    import requests

    why = _why(error)
    text = str(error)
    if isinstance(error, (requests.ConnectionError, requests.Timeout)):
        return (
            f"Could not reach {host}: check the internet connection, or try "
            f"again later (RocketPy: {why})."
        )
    if isinstance(error, requests.RequestException):
        return (
            "This address cannot be opened as a sounding: copy the address "
            f"of a sounding shown as Text: List on {WYOMING} "
            f"(RocketPy: {why})."
        )
    if "Can't get" in text:
        return (
            "Wyoming has no sounding for this station and time: check the "
            f"station number and the date in the address (RocketPy: {why})."
        )
    if "Invalid OUTPUT" in text:
        return (
            "The sounding is not shown as Text: List: choose that output on "
            f"{WYOMING} and copy the address again (RocketPy: {why})."
        )
    if isinstance(error, ImportError):
        # RocketPy's word for a page that did not load.
        return (
            f"{host} did not return the sounding: check the address, or try "
            f"again later (RocketPy: {why})."
        )
    message = (
        "The page at this address is not a sounding table RocketPy can "
        f"read: copy the address of a sounding shown as Text: List on "
        f"{WYOMING} (RocketPy: {why})."
    )
    if not reads_present_soundings():
        # Wyoming changed its pages; RocketPy reads the present ones from
        # 1.13.0 on, and an older one fails on a good address too.
        message += (
            f" This engine runs RocketPy {ROCKETPY_VERSION}, which cannot "
            "read Wyoming's present pages: RocketPy reads them from "
            "version 1.13 on."
        )
    return message


def reads_present_soundings(version: str = ROCKETPY_VERSION) -> bool:
    """Whether a RocketPy of ``version`` reads the pages Wyoming serves
    now (its fix came with 1.13.0). A version that cannot be read as
    numbers is taken to."""
    try:
        major, minor = (int(part) for part in version.split(".")[:2])
    except ValueError:
        return True
    return (major, minor) >= (1, 13)


# ---- a forecast, a reanalysis, an ensemble ----


def _fetch_weather(
    environment: Environment,
    atmosphere,
    file: Optional[str],
    report: Callable,
) -> ProfileSource:
    kind = atmosphere.kind
    model = getattr(atmosphere, "model", None)
    what = _what(atmosphere, file)
    if environment.datetime_date is None:
        raise BuildError(
            [
                problem(
                    "environment",
                    f"Set the launch date and time: {what} is read for one "
                    "instant.",
                    field="date",
                )
            ]
        )
    seen = _Seen(environment.datetime_date, atmosphere.dictionary or model)

    if model is not None:
        host = MODEL_HOSTS.get(model, "the model's server")
        if not _watch_fetchers(environment, seen, report, host, what):
            report(0.05, "contacting", f"Contacting {host}")
        data = model
    elif file is None:
        raise _failed(
            f"Choose the file '{atmosphere.file.name}' again: the project "
            "keeps only its name, and reading it needs the file itself."
        )
    else:
        host = urlparse(file).hostname if _is_url(file) else None
        data = _open(file, host, seen, report)

    try:
        environment.set_atmospheric_model(
            type=ROCKETPY_TYPES[kind],
            file=data,
            dictionary=atmosphere.dictionary,
            pressure_conversion_factor=atmosphere.pressure_conversion_factor,
        )
        if isinstance(atmosphere, EnsembleAtmosphere):
            environment.select_ensemble_member(atmosphere.ensemble_member)
    except Exception as error:  # noqa: BLE001 - each becomes a problem
        raise _failed(
            weather_message(
                error,
                what=what,
                host=host,
                launch=environment.datetime_date,
                covers=seen.covers,
                dictionary=atmosphere.dictionary or model,
                members=getattr(environment, "num_ensemble_members", None),
            )
        ) from error
    # RocketPy reads the four grid points and interpolates them to the site
    # in the same call: this marks the end of it.
    report(0.85, "interpolating", "Interpolating to the site")

    ensemble = isinstance(atmosphere, EnsembleAtmosphere)
    url = seen.url or (file if file is not None and _is_url(file) else None)
    return ProfileSource(
        kind=kind,
        model=model,
        file=_file_name(file) if model is None and file else None,
        url=url,
        dictionary=atmosphere.dictionary or model,
        pressure_conversion_factor=atmosphere.pressure_conversion_factor,
        ensemble_member=atmosphere.ensemble_member if ensemble else None,
        members=(
            getattr(environment, "num_ensemble_members", None)
            if ensemble
            else None
        ),
        init_date=seen.init_date
        or (seen.covers[0] if seen.covers and kind != "reanalysis" else None),
        covers=seen.covers,
        interval_hours=seen.interval_hours,
        grid=_grid(environment, seen),
    )


def weather_message(
    error: BaseException,
    *,
    what: str,
    host: Optional[str] = None,
    launch: Optional[datetime] = None,
    covers: Optional[tuple[datetime, datetime]] = None,
    dictionary: Optional[str] = None,
    members: Optional[int] = None,
) -> str:
    """What to do about ``error``, raised while RocketPy fetched or read a
    forecast, a reanalysis or an ensemble (``what``, such as "the latest GFS
    forecast" or "'era5.nc'")."""
    why = _why(error)
    text = str(error)
    if isinstance(error, RuntimeError) and "Unable to load" in text:
        # RocketPy's fetchers give up with this once every try failed.
        return (
            f"Could not reach {host or 'the server'} for {what}: check the "
            f"internet connection, or try again later (RocketPy: {why})."
        )
    if "deactivated" in text or "currently unavailable" in text:
        return (
            f"RocketPy cannot fetch {what} at the moment: use another model, "
            f"or a file (RocketPy: {why})."
        )
    if "launch time" in text and "not available" in text:
        when = (
            f", {launch.astimezone(timezone.utc):%Y-%m-%d %H:%M} UTC,"
            if launch
            else ""
        )
        span = (
            f", from {_utc(covers[0])} to {_utc(covers[1])} UTC"
            if covers
            else ""
        )
        return (
            f"The launch date{when} is outside the times {what} holds"
            f"{span}: choose a date within them (RocketPy: {why})."
        )
    if "not inside region covered" in text:
        return (
            f"The site is outside the area {what} covers: choose a site "
            f"inside it, or another source (RocketPy: {why})."
        )
    if "choose member" in text:
        count = (
            f"{_capital(what)} has {members} members, numbered 0 to "
            f"{members - 1}: choose one of them"
            if members
            else "Choose a member the ensemble has"
        )
        return f"{count} (RocketPy: {why})."
    if isinstance(error, TypeError) and "dictionary" in text:
        return (
            f"Name the variables of {what} (its dictionary), such as "
            "'ECMWF' or 'GFS': RocketPy cannot tell them from the file "
            f"alone (RocketPy: {why})."
        )
    if isinstance(error, KeyError) and "WeatherModelMapping" in text:
        return (
            f"'{dictionary}' is not one of RocketPy's dictionaries: use one "
            f"of its names, such as 'ECMWF' or 'GFS' (RocketPy: {why})."
        )
    if isinstance(error, KeyError) or "Check file and dictionary" in text:
        return (
            f"The variables of {what} do not match the '{dictionary}' "
            "dictionary: choose the one the file was made with "
            f"(RocketPy: {why})."
        )
    if isinstance(error, OSError) and host:
        return (
            f"Could not read {what} from {host}: check the internet "
            f"connection, or try again later (RocketPy: {why})."
        )
    return f"{_capital(what)} could not be read (RocketPy: {why})."


def _open(file: str, host: Optional[str], seen: _Seen, report: Callable):
    """The data file at ``file`` (a path or an OPeNDAP address), opened, so
    that what it holds can be described before RocketPy reads it and
    closes it."""
    import netCDF4

    name = _file_name(file)
    if host:
        report(0.05, "contacting", f"Contacting {host}")
    try:
        dataset = netCDF4.Dataset(file)
    except FileNotFoundError as error:
        raise _failed(
            f"The file '{file}' was not found: check that it is still "
            "there, or choose it again."
        ) from error
    except OSError as error:
        if host:
            raise _failed(
                f"Could not open '{file}': check the address and the "
                f"internet connection (RocketPy: {_why(error)})."
            ) from error
        raise _failed(
            f"'{name}' could not be read as a netCDF file "
            f"(RocketPy: {_why(error)})."
        ) from error
    report(0.3, "reading", f"Reading {name}")
    seen.inspect(dataset)
    return dataset


def _watch_fetchers(
    environment: Environment,
    seen: _Seen,
    report: Callable,
    host: str,
    what: str,
) -> bool:
    """Have RocketPy's fetchers of the latest run of each model, as this
    ``environment`` holds them, tell when they contact the server and when
    the data is open, try only ``FETCH_ATTEMPTS`` times, and let what the
    data holds be described before RocketPy closes it.

    RocketPy keeps the fetchers in a private table of each ``Environment``.
    Wrapping them there leaves everything else to RocketPy: its shortcuts,
    the models it refuses, the dictionary it picks for a model. Returns
    False when this RocketPy keeps no such table, and the fetch then goes
    unwatched.
    """
    table = getattr(
        environment, "_Environment__atm_type_file_to_function_map", None
    )
    if not isinstance(table, dict):
        return False

    def watched(fetch):
        def call(*args, **kwargs):
            if _takes(fetch, "max_attempts"):
                kwargs.setdefault("max_attempts", FETCH_ATTEMPTS)
            report(0.05, "contacting", f"Contacting {host}")
            dataset = fetch(*args, **kwargs)
            report(0.3, "reading", f"Reading {what}")
            seen.inspect(dataset)
            return dataset

        return call

    for fetchers in table.values():
        for name in list(fetchers):
            fetchers[name] = watched(fetchers[name])
    return True


class _Seen:
    """What a data file holds, read from it before RocketPy does: the model
    run, the dates it covers, the hours between them, the address it was
    read from, and how its grid is projected. None of it changes what is
    fetched, so a file that does not say is fine."""

    def __init__(self, launch: datetime, dictionary: Optional[str]):
        self.launch = launch
        self.dictionary = dictionary
        self.url: Optional[str] = None
        self.init_date: Optional[datetime] = None
        self.covers: Optional[tuple[datetime, datetime]] = None
        self.interval_hours: Optional[float] = None
        self.projections: dict[str, dict] = {}
        self.units: dict[str, Optional[str]] = {}

    def inspect(self, dataset) -> None:
        try:
            self._inspect(dataset)
        except Exception:  # noqa: BLE001 - only describes, never stops
            pass

    def _inspect(self, dataset) -> None:
        import netCDF4

        path = dataset.filepath()
        if _is_url(path):
            self.url = path
        variables = dataset.variables
        for name, variable in variables.items():
            if variable.ndim == 1:
                self.units[name] = getattr(variable, "units", None)
            if "grid_mapping_name" in variable.ncattrs():
                self.projections[name] = {
                    key: variable.getncattr(key) for key in variable.ncattrs()
                }

        time = variables[_time_name(self.dictionary)]
        times = np.asarray(np.ma.filled(time[:], np.nan), dtype=float)
        launch = netCDF4.date2num(
            self.launch, time.units, calendar="gregorian"
        )
        index = int(np.nanargmin(np.abs(times - launch)))
        self.covers = (
            _date(np.nanmin(times), time.units),
            _date(np.nanmax(times), time.units),
        )
        if len(times) > 1:
            other = index + 1 if index + 1 < len(times) else index - 1
            step = _date(times[other], time.units) - _date(
                times[index], time.units
            )
            self.interval_hours = abs(step.total_seconds()) / 3600

        # The model run, as THREDDS and CF files name it: one per time of a
        # "Best" series, which mixes runs, or one for the whole file.
        for variable in variables.values():
            if (
                getattr(variable, "standard_name", None)
                != "forecast_reference_time"
            ):
                continue
            if variable.dimensions == time.dimensions:
                value = variable[index]
            elif variable.ndim == 0:
                value = variable.getValue()
            else:
                continue
            self.init_date = _date(float(value), variable.units)
            break


def _grid(environment: Environment, seen: _Seen) -> Optional[list]:
    """The four grid points RocketPy interpolated between, in degrees.

    RocketPy keeps their coordinates as the file gives them: degrees, or
    for a Lambert conformal grid (NAM, RAP, HRRR) projected x and y, which
    are turned back into degrees with the file's projection.
    """
    lats = getattr(environment, "lat_array", None)
    lons = getattr(environment, "lon_array", None)
    if not lats or not lons or len(lats) != 2 or len(lons) != 2:
        return None
    dictionary = environment.atmospheric_model_dict or {}
    projection = dictionary.get("projection")
    points = [(float(a), float(b)) for a in lats for b in lons]
    if projection == "LambertConformal_Projection":
        attributes = seen.projections.get(projection)
        if attributes is None:
            return None
        units = seen.units.get(dictionary.get("longitude")) or "m"
        points = [
            lambert_conformal_to_geodesic(x, y, attributes, units)
            for y, x in points
        ]
    return [
        GridPoint(latitude=lat, longitude=_signed_longitude(lon))
        for lat, lon in points
    ]


def lambert_conformal_to_geodesic(
    x: float, y: float, projection: dict, x_units: str = "m"
) -> tuple[float, float]:
    """Latitude and longitude, in degrees, of projected ``x`` and ``y``:
    the inverse of RocketPy's ``geodesic_to_lambert_conformal``, with the
    same constants, so a point goes back where RocketPy put it."""
    import math

    if str(x_units).lower().startswith("km"):
        x, y = 1000.0 * x, 1000.0 * y
    lat_origin = math.radians(
        float(projection["latitude_of_projection_origin"])
    )
    lon_origin = math.radians(
        float(projection["longitude_of_central_meridian"])
    )
    parallels = np.atleast_1d(
        np.asarray(projection["standard_parallel"], dtype=float)
    ).tolist()
    phi_1 = math.radians(parallels[0])
    if len(parallels) >= 2:
        phi_2 = math.radians(parallels[1])
        n = math.log(math.cos(phi_1) / math.cos(phi_2)) / math.log(
            math.tan(math.pi / 4 + phi_2 / 2)
            / math.tan(math.pi / 4 + phi_1 / 2)
        )
    else:
        n = math.sin(phi_1)
    radius = float(projection.get("earth_radius", 6371229.0))
    f_const = (math.cos(phi_1) * math.tan(math.pi / 4 + phi_1 / 2) ** n) / n
    rho_origin = (
        radius * f_const / (math.tan(math.pi / 4 + lat_origin / 2) ** n)
    )
    sign = 1.0 if n > 0 else -1.0
    rho = sign * math.hypot(x, rho_origin - y)
    theta = math.atan2(sign * x, sign * (rho_origin - y))
    lat = 2 * math.atan((radius * f_const / rho) ** (1 / n)) - math.pi / 2
    lon = lon_origin + theta / n
    return math.degrees(lat), math.degrees(lon)


# ---- the elevation of a site ----


def find_elevation(latitude: float, longitude: float):
    """The elevation of a point from Open-Elevation, with RocketPy's own
    fetcher, as an ``ElevationFound``: the elevation, or one problem on the
    environment's elevation saying it is to be typed."""
    from rocketpy.environment import fetchers

    from engine.results.environment import ElevationFound

    try:
        elevation = float(fetchers.fetch_open_elevation(latitude, longitude))
    except Exception as error:  # noqa: BLE001 - each becomes a problem
        return ElevationFound(
            message="No elevation found",
            problems=[
                problem(
                    "environment",
                    elevation_message(error),
                    field="elevation",
                )
            ],
        )
    return ElevationFound(elevation=elevation)


def elevation_message(error: BaseException) -> str:
    """What to do when Open-Elevation gave no elevation."""
    why = _why(error)
    if isinstance(error, RuntimeError):
        # RocketPy's fetcher says this for any request that failed.
        return (
            "Could not reach Open-Elevation: check the internet connection, "
            f"or type the site's elevation (RocketPy: {why})."
        )
    return (
        "Open-Elevation gave no elevation for this point: type the site's "
        f"elevation (RocketPy: {why})."
    )


# ---- small helpers ----


def _failed(message: str) -> BuildError:
    return BuildError([problem("environment", message, field="atmosphere")])


def _what(atmosphere, file: Optional[str]) -> str:
    """How a message names what is fetched."""
    model = getattr(atmosphere, "model", None)
    if model is not None:
        noun = "ensemble" if atmosphere.kind == "ensemble" else "forecast"
        return f"the latest {model} {noun}"
    if isinstance(atmosphere, SoundingAtmosphere):
        return "the sounding"
    if file:
        return f"'{_file_name(file)}'"
    if getattr(atmosphere, "file", None) is not None:
        return f"'{atmosphere.file.name}'"
    return f"the {atmosphere.kind}"


def _why(error: BaseException) -> str:
    """RocketPy's words, on one line, without the closing full stop."""
    text = " ".join(str(error).split()).strip("'\"") or type(error).__name__
    return text[:-1] if text.endswith(".") else text


def _capital(text: str) -> str:
    return text[:1].upper() + text[1:]


def _is_url(text: Optional[str]) -> bool:
    return bool(text) and urlparse(text).scheme in ("http", "https")


def _file_name(file: str) -> str:
    """The name of a file from its path or address, never the path."""
    if _is_url(file):
        path = urlparse(file).path.rstrip("/")
        return path.rsplit("/", 1)[-1] or file
    return os.path.basename(file.rstrip("/\\")) or file


def _time_name(dictionary: Optional[str]) -> str:
    """The name of the time variable in RocketPy's dictionary of that
    name ("time" when there is none)."""
    if dictionary:
        from rocketpy.environment.weather_model_mapping import (
            WeatherModelMapping,
        )

        try:
            return WeatherModelMapping().get(dictionary)["time"]
        except KeyError:
            pass
    return "time"


def _date(value: float, units: str) -> datetime:
    import netCDF4

    date = netCDF4.num2date(
        float(value),
        units,
        calendar="standard",
        only_use_cftime_datetimes=False,
        only_use_python_datetimes=True,
    )
    return date.replace(tzinfo=timezone.utc)


def _utc(date: datetime) -> str:
    return f"{date.astimezone(timezone.utc):%Y-%m-%d %H:%M}"


def _signed_longitude(longitude: float) -> float:
    """A longitude from -180 to 180, as the page's map takes it."""
    return (longitude + 180.0) % 360.0 - 180.0


def _takes(function: Callable, name: str) -> bool:
    try:
        return name in inspect.signature(function).parameters
    except (TypeError, ValueError):
        return False
