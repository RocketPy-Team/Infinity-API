from typing import Self

import dill

from rocketpy.environment.environment import Environment as RocketPyEnvironment
from engine.models.environment import EnvironmentModel
from engine.views.environment import EnvironmentSimulation
from engine.views.summary import Curve, CurveList
from engine.curves import ENVIRONMENT_CURVES, build_curve, list_curves
from engine.serialization import collect_attributes


class EnvironmentService:
    _environment: RocketPyEnvironment

    def __init__(self, environment: RocketPyEnvironment = None):
        self._environment = environment

    @classmethod
    def from_env_model(cls, env: EnvironmentModel) -> Self:
        """
        Get the rocketpy env object.

        Returns:
            RocketPyEnvironment
        """
        rocketpy_env = RocketPyEnvironment(
            latitude=env.latitude,
            longitude=env.longitude,
            elevation=env.elevation,
            date=env.date,
        )
        rocketpy_env.set_atmospheric_model(
            type=env.atmospheric_model_type,
            file=env.atmospheric_model_file,
            pressure=env.pressure,
            temperature=env.temperature,
            wind_u=env.wind_u,
            wind_v=env.wind_v,
        )
        return cls(environment=rocketpy_env)

    @property
    def environment(self) -> RocketPyEnvironment:
        return self._environment

    @environment.setter
    def environment(self, environment: RocketPyEnvironment):
        self._environment = environment

    def get_environment_simulation(self) -> EnvironmentSimulation:
        """
        Get the simulation of the environment.

        Returns:
            EnvironmentSimulation
        """

        encoded_attributes = collect_attributes(
            self.environment,
            [EnvironmentSimulation],
        )
        env_simulation = EnvironmentSimulation(**encoded_attributes)
        return env_simulation

    def list_curves(self) -> CurveList:
        """List the plottable environment profiles available for fetch."""
        return CurveList(
            message="Available environment curves",
            curves=list_curves(self._environment, ENVIRONMENT_CURVES),
        )

    def get_curve(self, name: str, max_points: int = 800) -> Curve:
        """Return a single decimated environment profile by name."""
        return build_curve(
            self._environment, name, ENVIRONMENT_CURVES, max_points
        )

    def get_environment_binary(self) -> bytes:
        """
        Get the binary representation of the environment.

        Returns:
            bytes
        """
        return dill.dumps(self.environment)
