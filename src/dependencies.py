from functools import cache
from typing import Annotated

from fastapi import Depends

from engine.jobs import JobManager
from src.controllers.rocket import RocketController
from src.controllers.motor import MotorController
from src.controllers.environment import EnvironmentController
from src.controllers.flight import FlightController


@cache
def get_rocket_controller() -> RocketController:
    """
    Provides a singleton RocketController instance.

    The controller is stateless and can be safely reused across requests.
    Using functools.cache memoizes this function so a single instance is reused per process; it does not by itself guarantee thread-safe initialization in multi-threaded setups.

    Returns:
        RocketController: Shared controller instance for rocket operations.
    """
    return RocketController()


@cache
def get_motor_controller() -> MotorController:
    """
    Provides a singleton MotorController instance.

    Returns:
        MotorController: Shared controller instance for motor operations.
    """
    return MotorController()


@cache
def get_environment_controller() -> EnvironmentController:
    """
    Provides a singleton EnvironmentController instance.

    Returns:
        EnvironmentController: Shared controller instance for environment operations.
    """
    return EnvironmentController()


@cache
def get_flight_controller() -> FlightController:
    """
    Provides a singleton FlightController instance.

    Returns:
        FlightController: Shared controller instance for flight operations.
    """
    return FlightController()


@cache
def get_job_manager() -> JobManager:
    """
    Provides a process-wide singleton JobManager.

    One instance owns all worker processes and the result cache for the life
    of the API process (the desktop sidecar is single-process). Using
    functools.cache guarantees the routes and the WebSocket share the same
    manager instance.

    Returns:
        JobManager: Shared simulation-job manager.
    """
    return JobManager()


RocketControllerDep = Annotated[
    RocketController, Depends(get_rocket_controller)
]
MotorControllerDep = Annotated[MotorController, Depends(get_motor_controller)]
EnvironmentControllerDep = Annotated[
    EnvironmentController, Depends(get_environment_controller)
]
FlightControllerDep = Annotated[
    FlightController, Depends(get_flight_controller)
]
JobManagerDep = Annotated[JobManager, Depends(get_job_manager)]
