"""The environment a rocket is flown in: the site, the date and the
atmosphere (``design/DECISIONS.md`` 13.3).

Field names are the arguments of RocketPy's ``Environment``,
``Environment.set_atmospheric_model`` and ``Environment.add_wind_gust``, with
RocketPy's defaults. An atmosphere that needs the network (a sounding, a
forecast, a reanalysis, an ensemble) is flown from its ``resolved`` profile;
fetching that profile is not the spec's business.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal, Optional, Union

from pydantic import Field, model_validator

from engine.specs.common import ScalarOrTable, SourceFile, SpecModel, Table

# RocketPy's names for the latest forecast of each model (the ``file``
# shortcuts of ``set_atmospheric_model``). RocketPy refuses HIRESW and GEFS
# for now, since NOAA's OPeNDAP server they came from is off.
ForecastModel = Literal["AIGFS", "GFS", "NAM", "RAP", "HRRR", "HIRESW"]
EnsembleModel = Literal["GEFS"]

# RocketPy's ``pressure_conversion_factor``: a unit, or a positive number
# the file's pressure is multiplied by to give Pa.
PressureConversion = Union[
    Literal["Pa", "hPa", "mbar"], Annotated[float, Field(gt=0)]
]


class ProfileValidity(SpecModel):
    """The date and the place a fetched profile holds for."""

    date: datetime
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=360)


class GridPoint(SpecModel):
    """A point of a weather model's grid, in degrees."""

    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=360)


class ProfileSource(SpecModel):
    """What a profile was fetched with and what it holds, so the app can say
    so once the project is reopened, and can tell when the atmosphere's
    settings have changed since. What RocketPy does not expose for a source
    is left out (None)."""

    kind: Literal["sounding", "forecast", "reanalysis", "ensemble"]
    # The settings it was fetched with.
    model: Optional[Union[ForecastModel, EnsembleModel]] = None
    # The name of the data file, never its path.
    file: Optional[str] = None
    # The sounding's address, or the OPeNDAP address that was read.
    url: Optional[str] = None
    dictionary: Optional[str] = None
    pressure_conversion_factor: Optional[PressureConversion] = None
    ensemble_member: Optional[int] = Field(None, ge=0)
    # What the data holds: how many members (an ensemble), the model run the
    # values at the launch time come from, the first and last date, and the
    # hours between its times around the launch time.
    members: Optional[int] = Field(None, ge=1)
    init_date: Optional[datetime] = None
    covers: Optional[tuple[datetime, datetime]] = None
    interval_hours: Optional[float] = None
    # The four grid points around the site that RocketPy interpolates
    # between, when the data is gridded.
    grid: Optional[list[GridPoint]] = None
    # Rows of the wind table, and the highest height of the tables in m.
    levels: Optional[int] = Field(None, ge=0)
    top: Optional[float] = None


class Profile(SpecModel):
    """What was downloaded or read for an atmosphere: this is what is flown.

    Each quantity is a table of (height above sea level in m, value) rows, as
    RocketPy's ``custom_atmosphere`` takes it: pressure in Pa, temperature in
    K, wind towards the east (``wind_u``) and the north (``wind_v``) in m/s.
    """

    fetched_at: datetime
    valid_for: ProfileValidity
    pressure: Table = Field(min_length=1)
    temperature: Table = Field(min_length=1)
    wind_u: Table = Field(min_length=1)
    wind_v: Table = Field(min_length=1)
    source: Optional[ProfileSource] = None


class StandardAtmosphere(SpecModel):
    """The International Standard Atmosphere (ISO 2533), with no wind."""

    kind: Literal["standard"] = "standard"


class CustomAtmosphere(SpecModel):
    """Profiles given by the user, each a constant or a table of (height
    above sea level in m, value) rows. RocketPy's defaults: pressure and
    temperature of the standard atmosphere, no wind."""

    kind: Literal["custom"] = "custom"
    pressure: Optional[ScalarOrTable] = None
    temperature: Optional[ScalarOrTable] = None
    wind_u: ScalarOrTable = 0
    wind_v: ScalarOrTable = 0


class SoundingAtmosphere(SpecModel):
    """A Wyoming sounding. RocketPy takes its URL as ``file``; the spec names
    it ``url``, as section 13.3 does."""

    kind: Literal["sounding"] = "sounding"
    url: str = Field(min_length=1)
    resolved: Optional[Profile] = None


class _WeatherFile(SpecModel):
    """What a forecast, a reanalysis and an ensemble share: the file the
    values were read from (RocketPy's ``file``, a path or an OPeNDAP URL, of
    which only the name is kept), RocketPy's ``dictionary`` naming the file's
    variables (a built-in mapping such as ``"ECMWF"``) and the unit of its
    pressure."""

    file: Optional[SourceFile] = None
    dictionary: Optional[str] = None
    pressure_conversion_factor: PressureConversion = "Pa"
    resolved: Optional[Profile] = None


class ForecastAtmosphere(_WeatherFile):
    """A forecast: the latest of a model (``model``), or a file."""

    kind: Literal["forecast"] = "forecast"
    model: Optional[ForecastModel] = None

    @model_validator(mode="after")
    def _model_or_file(self):
        _check_model_or_file(self.model, self.file, "A forecast")
        return self


class ReanalysisAtmosphere(_WeatherFile):
    """A reanalysis, read from a file: RocketPy has no shortcut for one."""

    kind: Literal["reanalysis"] = "reanalysis"

    @model_validator(mode="after")
    def _file_given(self):
        if self.file is None:
            raise ValueError("A reanalysis needs the file it is read from.")
        return self


class EnsembleAtmosphere(_WeatherFile):
    """An ensemble forecast: the latest of a model, or a file, and which of
    its members is flown (RocketPy's ``select_ensemble_member``)."""

    kind: Literal["ensemble"] = "ensemble"
    model: Optional[EnsembleModel] = None
    ensemble_member: int = Field(0, ge=0)

    @model_validator(mode="after")
    def _model_or_file(self):
        _check_model_or_file(self.model, self.file, "An ensemble")
        return self


def _check_model_or_file(model, file, what):
    if (model is None) == (file is None):
        raise ValueError(
            f"{what} is read either from the latest run of a model or "
            "from a file: give one of the two."
        )


Atmosphere = Annotated[
    Union[
        StandardAtmosphere,
        CustomAtmosphere,
        SoundingAtmosphere,
        ForecastAtmosphere,
        ReanalysisAtmosphere,
        EnsembleAtmosphere,
    ],
    Field(discriminator="kind"),
]


class WindGust(SpecModel):
    """A wind added to every height of the atmosphere's, in m/s, as RocketPy's
    ``add_wind_gust(wind_gust_x, wind_gust_y)`` takes it: towards the east
    and towards the north."""

    wind_gust_x: float
    wind_gust_y: float


class EnvironmentSpec(SpecModel):
    """The launch site, the date and the atmosphere."""

    latitude: float = Field(0.0, ge=-90, le=90)
    # RocketPy takes -180 to 180, or 0 to 360.
    longitude: float = Field(0.0, ge=-180, le=360)
    # Height above sea level in m. With ``open_elevation`` it is the value
    # Open-Elevation gave for the site, kept so the case flies offline.
    elevation: float = 0.0
    elevation_source: Literal["typed", "open_elevation"] = "typed"
    # The name of a known site, for display only.
    site: Optional[str] = None
    # Launch date and time. Without an offset it is local time in
    # ``timezone``, as RocketPy's ``set_date`` reads it; with one,
    # ``timezone`` is not used for it.
    date: Optional[datetime] = None
    # A name from the tz database, such as "America/Denver".
    timezone: str = "UTC"
    datum: Literal["SAD69", "WGS84", "NAD83", "SIRGAS2000"] = "SIRGAS2000"
    # Gravity in m/s², a constant or a table of (height above sea level in m,
    # value) rows. None: the Somigliana formula for the site's latitude.
    gravity: Optional[ScalarOrTable] = None
    max_expected_height: float = Field(80000.0, gt=0)
    atmosphere: Atmosphere = Field(default_factory=StandardAtmosphere)
    wind_gust: Optional[WindGust] = None
