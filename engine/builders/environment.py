"""The environment spec into RocketPy's ``Environment``.

Nothing here touches the network. ``elevation_source`` only says where the
elevation came from: the spec's ``elevation`` is the one flown. An atmosphere
that needs the network (a sounding, a forecast, a reanalysis, an ensemble) is
flown from its ``resolved`` profile, as a custom atmosphere made of the
profile's tables; without one it is a problem, not a download
(``design/DECISIONS.md`` 13.3 and 14.6).
"""

from __future__ import annotations

from contextlib import contextmanager
from typing import TYPE_CHECKING, Callable, Optional

from engine.specs.common import BuildError, problem
from engine.specs.environment import (
    Atmosphere,
    CustomAtmosphere,
    EnvironmentSpec,
    StandardAtmosphere,
)

if TYPE_CHECKING:
    from rocketpy import Environment


def build_environment(spec: EnvironmentSpec) -> Environment:
    """RocketPy's ``Environment`` for ``spec``.

    Raises :class:`engine.specs.common.BuildError` when the atmosphere has not
    been fetched, or when RocketPy refuses a value.
    """
    from pytz import UnknownTimeZoneError  # RocketPy's own dependency
    from rocketpy import Environment

    atmosphere = _atmosphere_arguments(spec.atmosphere)

    try:
        with _placed(None):
            environment = Environment(
                date=spec.date,
                latitude=spec.latitude,
                longitude=spec.longitude,
                elevation=spec.elevation,
                datum=spec.datum,
                timezone=spec.timezone,
                max_expected_height=spec.max_expected_height,
            )
    except UnknownTimeZoneError as error:
        raise BuildError(
            [
                problem(
                    "environment",
                    f"'{spec.timezone}' is not a known time zone: use a name "
                    "from the tz database, such as 'America/Denver'.",
                    field="timezone",
                )
            ]
        ) from error

    # Set the way the constructor sets it, as a step of its own so that a
    # table RocketPy refuses is placed on its field.
    if spec.gravity is not None:
        with _placed("gravity", _gravity_message):
            environment.gravity = environment.set_gravity_model(spec.gravity)

    with _placed("atmosphere", _atmosphere_message):
        environment.set_atmospheric_model(**atmosphere)

    # The constructor stores this, then sets the standard atmosphere, which
    # resets it to 80 km, and a custom atmosphere raises it to the top of its
    # tables. It is set last, as RocketPy's ``Environment.from_dict`` does.
    with _placed("max_expected_height"):
        environment.max_expected_height = spec.max_expected_height

    if spec.wind_gust is not None:
        with _placed("wind_gust"):
            environment.add_wind_gust(
                spec.wind_gust.wind_gust_x, spec.wind_gust.wind_gust_y
            )

    return environment


def _atmosphere_arguments(atmosphere: Atmosphere) -> dict:
    """The arguments of RocketPy's ``set_atmospheric_model`` for
    ``atmosphere``. One that needs the network is its ``resolved`` profile as
    a custom atmosphere, or a problem when it has none."""
    if isinstance(atmosphere, StandardAtmosphere):
        return {"type": "standard_atmosphere"}
    if isinstance(atmosphere, CustomAtmosphere):
        tables = atmosphere
    elif atmosphere.resolved is not None:
        tables = atmosphere.resolved
    else:
        raise BuildError(
            [
                problem(
                    "environment",
                    f"The {atmosphere.kind} atmosphere has not been fetched "
                    "yet and must be fetched before a flight can be solved.",
                    field="atmosphere",
                )
            ]
        )
    return {
        "type": "custom_atmosphere",
        "pressure": tables.pressure,
        "temperature": tables.temperature,
        "wind_u": tables.wind_u,
        "wind_v": tables.wind_v,
    }


def _atmosphere_message(error: ValueError) -> str:
    # RocketPy takes any number or any table with a row: what it refuses is
    # an empty table, in words that do not say so.
    return (
        "Each table of the atmosphere needs at least one row "
        f"(RocketPy: {_sentence(error)[:-1]})."
    )


def _gravity_message(error: ValueError) -> str:
    # A constant is always taken: what RocketPy refuses is a table, and its
    # own words (from interpolating it) do not say what is wrong with it.
    return (
        "The gravity table needs at least two rows, at different heights "
        f"(RocketPy: {_sentence(error)[:-1]})."
    )


@contextmanager
def _placed(
    field: Optional[str],
    message: Optional[Callable[[ValueError], str]] = None,
):
    """A ``ValueError``, which is how RocketPy refuses a value, raised as a
    problem on ``field`` of the environment. Any other error is not a value
    refused, and is left as it is."""
    try:
        yield
    except ValueError as error:
        text = message(error) if message else _sentence(error)
        raise BuildError(
            [problem("environment", text, field=field)]
        ) from error


def _sentence(error: BaseException) -> str:
    """RocketPy's message on one line, ending with a full stop."""
    text = " ".join(str(error).split()) or type(error).__name__
    return text if text.endswith((".", "!", "?")) else f"{text}."
