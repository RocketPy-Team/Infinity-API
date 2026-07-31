from fastapi import HTTPException, status

from src.controllers.interface import (
    ControllerBase,
    controller_exception_handler,
)
from engine.views.flight import FlightCreated, FlightImported
from engine.views.summary import (
    AttitudeCurve,
    Curve,
    CurveList,
    FlightSummary,
    TrajectoryCurve,
)
from engine.models.flight import (
    FlightModel,
    FlightWithReferencesRequest,
)
from engine.models.environment import EnvironmentModel
from engine.models.motor import MotorModel
from engine.models.rocket import RocketModel
from src.repositories.interface import RepositoryInterface
from engine.services.flight import FlightService


class FlightController(ControllerBase):
    """
    Controller for the Flight model.

    Enables:
        - Simulation of a RocketPy Flight.
        - CRUD for Flight BaseApiModel.
        - Import/export as portable .rpy files and Jupyter notebooks.
    """

    def __init__(self):
        super().__init__(models=[FlightModel])

    async def _load_environment(self, environment_id: str) -> EnvironmentModel:
        repo_cls = RepositoryInterface.get_model_repo(EnvironmentModel)
        async with repo_cls() as repo:
            environment = await repo.read_environment_by_id(environment_id)
        if environment is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Environment not found",
            )
        return environment

    async def _load_rocket(self, rocket_id: str) -> RocketModel:
        repo_cls = RepositoryInterface.get_model_repo(RocketModel)
        async with repo_cls() as repo:
            rocket = await repo.read_rocket_by_id(rocket_id)
        if rocket is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Rocket not found",
            )
        return rocket

    @controller_exception_handler
    async def create_flight_from_references(
        self, payload: FlightWithReferencesRequest
    ) -> FlightCreated:
        environment = await self._load_environment(payload.environment_id)
        rocket = await self._load_rocket(payload.rocket_id)
        flight_model = payload.flight.assemble(
            environment=environment,
            rocket=rocket,
        )
        return await self.post_flight(flight_model)

    @controller_exception_handler
    async def update_flight_from_references(
        self,
        flight_id: str,
        payload: FlightWithReferencesRequest,
    ) -> None:
        environment = await self._load_environment(payload.environment_id)
        rocket = await self._load_rocket(payload.rocket_id)
        flight_model = payload.flight.assemble(
            environment=environment,
            rocket=rocket,
        )
        flight_model.set_id(flight_id)
        await self.put_flight_by_id(flight_id, flight_model)
        return

    @controller_exception_handler
    async def update_environment_by_flight_id(
        self, flight_id: str, *, environment: EnvironmentModel
    ) -> None:
        """
        Update a models.Flight.environment in the database.

        Args:
            flight_id: str
            environment: models.Environment

        Returns:
            None

        Raises:
            HTTP 404 Not Found: If the flight is not found in the database.
        """
        flight = await self.get_flight_by_id(flight_id)
        flight.environment = environment
        await self.update_flight_by_id(flight_id, flight)
        return

    @controller_exception_handler
    async def update_rocket_by_flight_id(
        self, flight_id: str, *, rocket: RocketModel
    ) -> None:
        """
        Update a models.Flight.rocket in the database.

        Args:
            flight_id: str
            rocket: models.Rocket

        Returns:
            None

        Raises:
            HTTP 404 Not Found: If the flight is not found in the database.
        """
        flight = await self.get_flight_by_id(flight_id)
        flight.rocket = rocket
        await self.update_flight_by_id(flight_id, flight)
        return

    @controller_exception_handler
    async def get_rocketpy_flight_rpy(
        self,
        flight_id: str,
    ) -> bytes:
        """
        Get rocketpy.flight as a portable ``.rpy`` JSON file.

        Args:
            flight_id: str

        Returns:
            bytes (UTF-8 encoded JSON)

        Raises:
            HTTP 404 Not Found: If the flight is not found
                in the database.
        """
        flight = await self.get_flight_by_id(flight_id)
        flight_service = FlightService.from_flight_model(flight.flight)
        return flight_service.get_flight_rpy()

    @controller_exception_handler
    async def get_flight_summary(
        self,
        flight_id: str,
    ) -> FlightSummary:
        """
        Simulate a flight and return the typed hero-scalars + event timeline.

        Args:
            flight_id: str

        Returns:
            FlightSummary

        Raises:
            HTTP 404 Not Found: If the flight does not exist in the database.
        """
        flight = await self.get_flight_by_id(flight_id)
        flight_service = FlightService.from_flight_model(flight.flight)
        return flight_service.get_flight_summary()

    @controller_exception_handler
    async def list_flight_curves(self, flight_id: str) -> CurveList:
        """List the plottable curves available for a simulated flight."""
        flight = await self.get_flight_by_id(flight_id)
        flight_service = FlightService.from_flight_model(flight.flight)
        return flight_service.list_curves()

    @controller_exception_handler
    async def get_flight_curve(
        self, flight_id: str, name: str, max_points: int = 800
    ) -> Curve:
        """Return a single decimated flight curve by name."""
        flight = await self.get_flight_by_id(flight_id)
        flight_service = FlightService.from_flight_model(flight.flight)
        return flight_service.get_curve(name, max_points)

    @controller_exception_handler
    async def get_flight_trajectory(
        self, flight_id: str, max_points: int = 1000
    ) -> TrajectoryCurve:
        """Return the decimated 3-D trajectory for a simulated flight."""
        flight = await self.get_flight_by_id(flight_id)
        flight_service = FlightService.from_flight_model(flight.flight)
        return flight_service.get_trajectory(max_points)

    @controller_exception_handler
    async def get_flight_attitude(
        self, flight_id: str, max_points: int = 1000
    ) -> AttitudeCurve:
        """Return the decimated attitude quaternion for a simulated flight."""
        flight = await self.get_flight_by_id(flight_id)
        flight_service = FlightService.from_flight_model(flight.flight)
        return flight_service.get_attitude(max_points)

    async def _persist_model(self, model_cls, model_instance) -> str:
        repo_cls = RepositoryInterface.get_model_repo(model_cls)
        async with repo_cls() as repo:
            creator = getattr(repo, f"create_{model_cls.NAME}")
            return await creator(model_instance)

    @controller_exception_handler
    async def import_flight_from_rpy(
        self,
        content: bytes,
    ) -> FlightImported:
        """
        Import a ``.rpy`` JSON file: decompose the RocketPy Flight
        into Environment, Motor, Rocket and Flight models, persist
        each one via the normal CRUD pipeline, and return all IDs.

        Args:
            content: raw bytes of a ``.rpy`` JSON file.

        Returns:
            FlightImported with environment_id, motor_id,
            rocket_id, and flight_id.

        Raises:
            HTTP 422: If the file is not a valid ``.rpy`` Flight.
        """
        try:
            flight_service = FlightService.from_rpy(content)
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Invalid .rpy file: {exc}",
            ) from exc

        env, motor, rocket, flight = flight_service.extract_models()

        env_id = await self._persist_model(EnvironmentModel, env)
        motor_id = await self._persist_model(MotorModel, motor)
        rocket_id = await self._persist_model(RocketModel, rocket)
        flight_id = await self._persist_model(FlightModel, flight)

        return FlightImported(
            flight_id=flight_id,
            rocket_id=rocket_id,
            motor_id=motor_id,
            environment_id=env_id,
        )

    @controller_exception_handler
    async def get_flight_notebook(
        self,
        flight_id: str,
    ) -> dict:
        """
        Generate a Jupyter notebook for a persisted flight.

        Args:
            flight_id: str

        Returns:
            dict representing a valid .ipynb.

        Raises:
            HTTP 404 Not Found: If the flight does not exist.
        """
        await self.get_flight_by_id(flight_id)
        return FlightService.generate_notebook(flight_id)
