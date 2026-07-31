from typing import Optional
from datetime import datetime, timezone, timedelta
from pydantic import ConfigDict, Field
from engine.views.interface import ApiBaseView
from engine.models.environment import EnvironmentModel


def _default_future_datetime() -> datetime:
    """Factory function to create timezone-aware datetime one day in the future."""
    return datetime.now(timezone.utc) + timedelta(days=1)


class EnvironmentSimulation(ApiBaseView):
    """
    Typed scalar summary of a RocketPy Environment.

    Only fully-typed scalars live here (no ``Any``). The discretized
    atmospheric ``Function`` profiles (pressure, temperature, wind, ...) are
    served, decimated, from the environment per-curve endpoints instead.
    """

    model_config = ConfigDict(ser_json_exclude_none=True, extra='ignore')

    message: str = "Environment successfully simulated"

    # Core Environment attributes (always present)
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    elevation: Optional[float] = 1
    atmospheric_model_type: Optional[str] = None
    air_gas_constant: Optional[float] = None
    standard_g: Optional[float] = None
    earth_radius: Optional[float] = None
    datum: Optional[str] = None
    timezone: Optional[str] = None
    initial_utm_zone: Optional[int] = None
    initial_utm_letter: Optional[str] = None
    initial_north: Optional[float] = None
    initial_east: Optional[float] = None
    initial_hemisphere: Optional[str] = None
    initial_ew: Optional[str] = None
    max_expected_height: Optional[float] = None
    date: Optional[datetime] = Field(default_factory=_default_future_datetime)
    local_date: Optional[datetime] = Field(
        default_factory=_default_future_datetime
    )
    datetime_date: Optional[datetime] = Field(
        default_factory=_default_future_datetime
    )


class EnvironmentView(EnvironmentModel):
    environment_id: Optional[str] = None


class EnvironmentCreated(ApiBaseView):
    message: str = "Environment successfully created"
    environment_id: str


class EnvironmentRetrieved(ApiBaseView):
    message: str = "Environment successfully retrieved"
    environment: EnvironmentView
