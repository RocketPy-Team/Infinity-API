"""The environment spec as the code that builds the ``Environment``
``engine.builders.environment`` builds.

An atmosphere fetched from the network (a sounding, a forecast, a
reanalysis, an ensemble) is flown by the engine from its fetched profile,
as a custom atmosphere of the profile's tables: so it is written, the
tables inline. One not fetched yet is written as RocketPy fetches it, from
the latest run of a model or a sounding's address; one read from a file on
the user's disk cannot be written until it is fetched.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from engine.specs.common import BuildError, problem
from engine.specs.environment import (
    CustomAtmosphere,
    EnsembleAtmosphere,
    EnvironmentSpec,
    Profile,
    SoundingAtmosphere,
    StandardAtmosphere,
)
from engine.script.writer import (
    Call,
    Cell,
    Raw,
    comment,
    given,
    keywords,
    statement,
    uses_math,
)

# RocketPy's ``type`` for each atmosphere fetched from the network.
_FETCHED_TYPES = {
    "sounding": "wyoming_sounding",
    "forecast": "Forecast",
    "reanalysis": "Reanalysis",
    "ensemble": "Ensemble",
}


def write_environment(spec: EnvironmentSpec, cell: Cell) -> None:
    """Add to ``cell`` the code of ``spec``'s environment, as
    ``environment``. Raises :class:`BuildError` for an atmosphere that
    cannot be written."""
    from rocketpy import Environment

    atmosphere = _atmosphere(spec, cell)
    cell.imports.add("rocketpy", "Environment")

    values = {
        "gravity": rows(spec.gravity),
        "date": _date(spec.date, cell),
        "latitude": spec.latitude,
        "longitude": spec.longitude,
        "elevation": spec.elevation,
        "datum": spec.datum,
        "timezone": spec.timezone,
        "max_expected_height": spec.max_expected_height,
    }
    constructor = Call(
        "Environment", [], keywords(Environment, values, keep=given(spec))
    )
    if uses_math(constructor):
        cell.imports.module("math")
    written = [statement(constructor, "environment"), *atmosphere]
    # Set after the atmosphere, which changes it.
    written.append(
        statement(spec.max_expected_height, "environment.max_expected_height")
    )
    if spec.wind_gust is not None:
        written.append(
            statement(
                Call(
                    "environment.add_wind_gust",
                    [],
                    [
                        ("wind_gust_x", spec.wind_gust.wind_gust_x),
                        ("wind_gust_y", spec.wind_gust.wind_gust_y),
                    ],
                )
            )
        )
    cell.add(*written)


def _atmosphere(spec: EnvironmentSpec, cell: Cell) -> list[str]:
    """The statements that set the atmosphere."""
    from rocketpy import Environment

    atmosphere = spec.atmosphere
    set_model = Environment.set_atmospheric_model
    if isinstance(atmosphere, StandardAtmosphere):
        return [
            statement(
                Call(
                    "environment.set_atmospheric_model",
                    [],
                    [("type", "standard_atmosphere")],
                )
            )
        ]
    if isinstance(atmosphere, CustomAtmosphere):
        tables, said = atmosphere, None
    elif atmosphere.resolved is not None:
        tables, said = atmosphere.resolved, _fetched(atmosphere)
    else:
        return _to_fetch(spec, cell)
    values = {
        "type": "custom_atmosphere",
        "pressure": rows(tables.pressure),
        "temperature": rows(tables.temperature),
        "wind_u": rows(tables.wind_u),
        "wind_v": rows(tables.wind_v),
    }
    call = Call(
        "environment.set_atmospheric_model",
        [],
        keywords(set_model, values, keep=given(tables, "type")),
    )
    if uses_math(call):
        cell.imports.module("math")
    written = statement(call)
    return [comment(said), written] if said else [written]


def _fetched(atmosphere) -> str:
    """What a fetched profile is, for the comment above its tables."""
    profile: Profile = atmosphere.resolved
    model = getattr(atmosphere, "model", None)
    if isinstance(atmosphere, SoundingAtmosphere):
        what = f"The sounding at {atmosphere.url}"
    elif model is not None and isinstance(atmosphere, EnsembleAtmosphere):
        what = (
            f"Member {atmosphere.ensemble_member} of the latest {model} "
            "ensemble"
        )
    elif model is not None:
        what = f"The latest {model} forecast"
    else:
        what = f"The {atmosphere.kind} read from {atmosphere.file.name}"
    fetched = _utc(profile.fetched_at)
    valid = _utc(profile.valid_for.date)
    return (
        f"{what}, as fetched on {fetched} UTC for {valid} UTC: rows of "
        "(height above sea level in m, value), the pressure in Pa, the "
        "temperature in K and the wind towards the east (wind_u) and the "
        "north (wind_v) in m/s."
    )


def _utc(date: datetime) -> str:
    if date.tzinfo is not None:
        date = date.astimezone(timezone.utc)
    return f"{date:%Y-%m-%d %H:%M}"


def _to_fetch(spec: EnvironmentSpec, cell: Cell) -> list[str]:
    """An atmosphere not fetched yet, as RocketPy fetches it: from a
    sounding's address or the latest run of a model. One read from a file
    cannot be written."""
    from rocketpy import Environment

    atmosphere = spec.atmosphere
    kind = atmosphere.kind
    if isinstance(atmosphere, SoundingAtmosphere):
        source = atmosphere.url.strip()
        values = {"type": _FETCHED_TYPES[kind], "file": source}
        said = "Downloads the sounding when run."
    elif getattr(atmosphere, "model", None) is not None:
        values = {
            "type": _FETCHED_TYPES[kind],
            "file": atmosphere.model,
            "dictionary": atmosphere.dictionary,
            "pressure_conversion_factor": (
                atmosphere.pressure_conversion_factor
            ),
        }
        noun = "ensemble" if kind == "ensemble" else "forecast"
        said = f"Downloads the latest {atmosphere.model} {noun} when run."
    else:
        raise BuildError(
            [
                problem(
                    "environment",
                    f"The {kind} atmosphere is read from the file "
                    f"'{atmosphere.file.name}', which a notebook cannot "
                    "read from this computer: fetch it, so that its tables "
                    "are written into the code.",
                    field="atmosphere",
                )
            ]
        )
    call = Call(
        "environment.set_atmospheric_model",
        [],
        keywords(
            Environment.set_atmospheric_model,
            values,
            keep=given(atmosphere, "type", "file"),
        ),
    )
    written = [comment(said), statement(call)]
    if isinstance(atmosphere, EnsembleAtmosphere):
        written.append(
            statement(
                Call(
                    "environment.select_ensemble_member",
                    [atmosphere.ensemble_member],
                )
            )
        )
    return written


def _date(date, cell: Cell):
    """The launch date as a ``datetime``, with its offset when it has
    one."""
    if date is None:
        return None
    cell.imports.add("datetime", "datetime")
    parts = [date.year, date.month, date.day, date.hour, date.minute]
    if date.second or date.microsecond:
        parts.append(date.second)
    if date.microsecond:
        parts.append(date.microsecond)
    written = ", ".join(str(part) for part in parts)
    offset = date.utcoffset()
    if offset is None:
        return Raw(f"datetime({written})")
    if offset == timedelta(0):
        cell.imports.add("datetime", "timezone")
        return Raw(f"datetime({written}, tzinfo=timezone.utc)")
    cell.imports.add("datetime", "timedelta", "timezone")
    minutes = offset.total_seconds() / 60
    if minutes % 60 == 0:
        shift = f"hours={int(minutes // 60)}"
    else:
        shift = f"minutes={minutes:g}"
    return Raw(f"datetime({written}, tzinfo=timezone(timedelta({shift})))")


def rows(value):
    """A table as a list of rows, each a list; anything else as it is."""
    if isinstance(value, list):
        return [list(row) for row in value]
    return value
