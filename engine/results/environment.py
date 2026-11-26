"""What the Environment page asks of the engine, and what it gets back: the
atmosphere drawn against height, a fetched profile, the site's elevation.

The sampling functions take a built RocketPy ``Environment`` and read only
what RocketPy computes, so the page draws what a flight would fly.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal, Optional

import numpy as np
from pydantic import Field

from engine.specs.common import Problem, SpecModel
from engine.specs.environment import (
    EnvironmentSpec,
    Profile,
    StandardAtmosphere,
)
from engine.views.interface import ApiBaseView

if TYPE_CHECKING:
    from rocketpy import Environment

# Below this wind speed, in m/s, the wind has no direction worth drawing.
CALM = 1e-6


# ---- requests ----


class EnvironmentProfileRequest(SpecModel):
    """An environment to draw, at ``points`` heights."""

    environment: EnvironmentSpec
    points: int = Field(120, ge=2, le=2000)


class AtmosphereFetchRequest(SpecModel):
    """An environment whose atmosphere is to be fetched. ``file`` is the
    path or the OPeNDAP address of the data file, for the atmospheres read
    from one: the spec itself keeps only the file's name."""

    environment: EnvironmentSpec
    file: Optional[str] = Field(None, min_length=1)


class ElevationRequest(SpecModel):
    """A point whose elevation is asked of Open-Elevation."""

    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=360)


# ---- responses ----


class Conditions(SpecModel):
    """The atmosphere at one height above sea level, in SI units."""

    height: float
    pressure: float
    temperature: float
    density: float
    # Including the wind gust.
    wind_speed: float
    # Degrees the wind blows from, 0 is north, clockwise. None when calm.
    wind_direction: Optional[float]
    wind_u: float
    wind_v: float
    speed_of_sound: float
    dynamic_viscosity: float


class PadConditions(Conditions):
    """The atmosphere at the site's elevation, and gravity there."""

    gravity: float


class EnvironmentProfile(ApiBaseView):
    """The atmosphere at evenly spaced heights, from the site's elevation to
    the environment's ``max_expected_height``, each list matching
    ``heights``. With problems the lists are empty and ``pad`` is None."""

    message: str = "Environment profile"
    problems: list[Problem] = Field(default_factory=list)
    heights: list[float] = Field(default_factory=list)
    pressure: list[float] = Field(default_factory=list)
    temperature: list[float] = Field(default_factory=list)
    density: list[float] = Field(default_factory=list)
    wind_speed: list[float] = Field(default_factory=list)
    wind_direction: list[Optional[float]] = Field(default_factory=list)
    wind_u: list[float] = Field(default_factory=list)
    wind_v: list[float] = Field(default_factory=list)
    speed_of_sound: list[float] = Field(default_factory=list)
    dynamic_viscosity: list[float] = Field(default_factory=list)
    pad: Optional[PadConditions] = None
    # Gravity at the pad in m/s², given even when the atmosphere has
    # problems, since it does not depend on it. None when gravity itself
    # cannot be built.
    gravity: Optional[float] = None
    # Heights of the rows of the wind table, within the drawn range, for
    # markers. Empty for an atmosphere not made of tables.
    levels: list[float] = Field(default_factory=list)


class AtmosphereFetched(ApiBaseView):
    """A fetched atmosphere. One that could not be fetched has ``status``
    "failed" and one problem saying why."""

    message: str = "Atmosphere fetched"
    status: Literal["fetched", "failed"] = "fetched"
    problems: list[Problem] = Field(default_factory=list)
    profile: Optional[Profile] = None


class ElevationFound(ApiBaseView):
    """The elevation Open-Elevation gives for a point, in m above sea
    level. None, with a problem, when it gave none."""

    message: str = "Elevation found"
    elevation: Optional[float] = None
    problems: list[Problem] = Field(default_factory=list)


# ---- sampling ----


def environment_profile(
    spec: EnvironmentSpec, points: int = 120
) -> EnvironmentProfile:
    """The profile the page draws for ``spec``: built as a flight builds
    it, so nothing is fetched here."""
    from engine.builders.environment import build_environment
    from engine.specs.common import BuildError

    try:
        environment = build_environment(spec)
    except BuildError as error:
        return EnvironmentProfile(
            problems=error.problems, gravity=_pad_gravity_alone(spec)
        )
    heights = np.linspace(
        environment.elevation, environment.max_expected_height, points
    )
    pad = pad_conditions(environment)
    return EnvironmentProfile(
        heights=_floats(heights),
        **sample_profile(environment, heights),
        pad=pad,
        gravity=pad.gravity,
        levels=wind_levels(environment, heights[0], heights[-1]),
    )


def sample_profile(environment: Environment, heights) -> dict:
    """Each quantity of ``environment`` at ``heights`` (m above sea level),
    as lists named as :class:`EnvironmentProfile` names them."""
    heights = np.asarray(heights, dtype=float)
    u = _values(environment.wind_velocity_x, heights)
    v = _values(environment.wind_velocity_y, heights)
    speed, direction = wind_speed_and_direction(u, v)
    return {
        "pressure": _floats(_values(environment.pressure, heights)),
        "temperature": _floats(_values(environment.temperature, heights)),
        "density": _floats(_values(environment.density, heights)),
        "wind_speed": _floats(speed),
        "wind_direction": [
            None if s < CALM else float(d) for s, d in zip(speed, direction)
        ],
        "wind_u": _floats(u),
        "wind_v": _floats(v),
        "speed_of_sound": _floats(
            _values(environment.speed_of_sound, heights)
        ),
        "dynamic_viscosity": _floats(
            _values(environment.dynamic_viscosity, heights)
        ),
    }


def pad_conditions(environment: Environment) -> PadConditions:
    """The atmosphere and gravity at the site's elevation."""
    height = float(environment.elevation)
    sampled = sample_profile(environment, [height])
    return PadConditions(
        height=height,
        gravity=float(environment.gravity(height)),
        **{name: values[0] for name, values in sampled.items()},
    )


def wind_speed_and_direction(u, v) -> tuple[np.ndarray, np.ndarray]:
    """Speed and direction of the wind from its east (``u``) and north
    (``v``) parts.

    RocketPy's ``wind_heading`` is where the wind blows to and its
    ``wind_direction`` where it blows from (heading minus 180), as weather
    reports give it: the direction here is RocketPy's ``wind_direction``.
    It is worked out from u and v with RocketPy's own functions, since
    ``add_wind_gust`` updates the speed and the heading but leaves
    ``wind_direction`` as it was before the gust.
    """
    from rocketpy.environment.tools import (
        calculate_wind_heading,
        calculate_wind_speed,
        convert_wind_heading_to_direction,
    )

    u = np.asarray(u, dtype=float)
    v = np.asarray(v, dtype=float)
    speed = calculate_wind_speed(u, v)
    direction = convert_wind_heading_to_direction(calculate_wind_heading(u, v))
    return speed, direction


def wind_levels(environment: Environment, low: float, high: float) -> list:
    """Heights of the rows of the wind tables between ``low`` and ``high``:
    the rows a sounding, a forecast or a custom table was made of. A wind
    that is a constant, as the standard atmosphere's, has none."""
    found: set[float] = set()
    for function in (environment.wind_velocity_x, environment.wind_velocity_y):
        source = function.source
        if isinstance(source, np.ndarray) and source.ndim == 2:
            found.update(float(h) for h in source[:, 0])
    return sorted(h for h in found if low <= h <= high)


def _pad_gravity_alone(spec: EnvironmentSpec) -> Optional[float]:
    """Gravity at the pad of ``spec`` built with the standard atmosphere,
    for an environment whose atmosphere cannot be built."""
    from engine.builders.environment import build_environment
    from engine.specs.common import BuildError

    alone = spec.model_copy(
        update={"atmosphere": StandardAtmosphere(), "wind_gust": None}
    )
    try:
        environment = build_environment(alone)
    except BuildError:
        return None
    return float(environment.gravity(environment.elevation))


def _values(function, heights: np.ndarray) -> np.ndarray:
    return np.asarray(
        [function.get_value(float(h)) for h in heights], dtype=float
    )


def _floats(values) -> list[float]:
    return [float(value) for value in values]
