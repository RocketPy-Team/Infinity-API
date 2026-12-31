import json
import math
from typing import ClassVar, List, Literal, Optional, Self

from pydantic import BaseModel, Field, field_validator
from src.models.interface import ApiBaseModel
from src.models.rocket import RocketModel
from src.models.environment import EnvironmentModel


def _validate_initial_solution(
    value: Optional[List[float]],
) -> Optional[List[float]]:
    if value is None:
        return None
    if len(value) != 14:
        raise ValueError(
            "initial_solution must contain exactly 14 values: "
            "[t, x, y, z, vx, vy, vz, e0, e1, e2, e3, w1, w2, w3]."
        )
    if not all(math.isfinite(item) for item in value):
        raise ValueError("initial_solution values must all be finite numbers.")
    e0, e1, e2, e3 = value[7:11]
    q_norm = math.sqrt(e0 * e0 + e1 * e1 + e2 * e2 + e3 * e3)
    if q_norm < 1e-9:
        raise ValueError(
            "initial_solution attitude quaternion (indices 7..10) "
            "must be non-zero."
        )
    if abs(q_norm - 1.0) > 1e-2:
        raise ValueError(
            "initial_solution attitude quaternion (indices 7..10) "
            f"must be a unit quaternion (norm={q_norm:.4f})."
        )
    return value


class FlightModel(ApiBaseModel):
    NAME: ClassVar = "flight"
    METHODS: ClassVar = ("POST", "GET", "PUT", "DELETE")

    name: str = "flight"
    environment: EnvironmentModel
    rocket: RocketModel
    rail_length: float = 1
    time_overshoot: bool = True
    terminate_on_apogee: bool = False
    equations_of_motion: Literal['standard', 'solid_propulsion'] = 'standard'

    # Optional parameters
    inclination: float = 90.0
    heading: float = 0.0
    initial_solution: Optional[List[float]] = Field(
        default=None,
        description=(
            "Optional 14-element initial state vector "
            "[t, x, y, z, vx, vy, vz, e0, e1, e2, e3, w1, w2, w3] "
            "in SI units (bypasses launch rail when provided)."
        ),
    )
    max_time: Optional[int] = None
    max_time_step: Optional[float] = None
    min_time_step: Optional[int] = None
    rtol: Optional[float] = None
    atol: Optional[float] = None
    verbose: Optional[bool] = None

    @field_validator('initial_solution')
    @classmethod
    def _check_initial_solution(cls, value):
        return _validate_initial_solution(value)

    def get_additional_parameters(self):
        return {
            key: value
            for key, value in self.model_dump().items()
            if value is not None
            and key
            not in [
                "flight_id",
                "name",
                "environment",
                "rocket",
                "rail_length",
                "time_overshoot",
                "terminate_on_apogee",
                "equations_of_motion",
            ]
        }

    @staticmethod
    def UPDATED():
        return

    @staticmethod
    def DELETED():
        return

    @staticmethod
    def CREATED(model_id: str):
        from src.views.flight import FlightCreated

        return FlightCreated(flight_id=model_id)

    @staticmethod
    def RETRIEVED(model_instance: type(Self)):
        from src.views.flight import FlightRetrieved, FlightView

        return FlightRetrieved(
            flight=FlightView(
                flight_id=model_instance.get_id(),
                **model_instance.model_dump(),
            )
        )

    @field_validator('environment', mode='before')
    @classmethod
    def _coerce_environment(cls, value):
        if isinstance(value, str):
            try:
                return json.loads(value)
            except json.JSONDecodeError as exc:
                raise ValueError(
                    'Invalid JSON for environment payload'
                ) from exc
        return value

    @field_validator('rocket', mode='before')
    @classmethod
    def _coerce_rocket(cls, value):
        if isinstance(value, str):
            try:
                return json.loads(value)
            except json.JSONDecodeError as exc:
                raise ValueError('Invalid JSON for rocket payload') from exc
        return value


class FlightPartialModel(BaseModel):
    """Flight attributes required when rocket/environment are referenced."""

    name: str = Field(default="flight")
    rail_length: float = 1
    time_overshoot: bool = True
    terminate_on_apogee: bool = False
    equations_of_motion: Literal['standard', 'solid_propulsion'] = 'standard'
    inclination: float = 90.0
    heading: float = 0.0
    initial_solution: Optional[List[float]] = Field(
        default=None,
        description=(
            "Optional 14-element initial state vector "
            "[t, x, y, z, vx, vy, vz, e0, e1, e2, e3, w1, w2, w3] "
            "in SI units (bypasses launch rail when provided)."
        ),
    )
    max_time: Optional[int] = None
    max_time_step: Optional[float] = None
    min_time_step: Optional[int] = None
    rtol: Optional[float] = None
    atol: Optional[float] = None
    verbose: Optional[bool] = None

    @field_validator('initial_solution')
    @classmethod
    def _check_initial_solution(cls, value):
        return _validate_initial_solution(value)

    def assemble(
        self,
        *,
        environment: EnvironmentModel,
        rocket: RocketModel,
    ) -> FlightModel:
        """Compose a full flight model using referenced resources."""

        flight_data = self.model_dump(exclude_none=True)
        return FlightModel(
            environment=environment,
            rocket=rocket,
            **flight_data,
        )


class FlightWithReferencesRequest(BaseModel):
    """Payload for creating or updating flights via component references."""

    environment_id: str
    rocket_id: str
    flight: FlightPartialModel

    @field_validator('flight', mode='before')
    @classmethod
    def _coerce_flight(cls, value):
        if isinstance(value, str):
            try:
                value = json.loads(value)
            except json.JSONDecodeError as exc:
                raise ValueError('Invalid JSON for flight payload') from exc
        return value
