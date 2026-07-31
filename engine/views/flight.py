from engine.models.flight import FlightModel
from engine.views.interface import ApiBaseView
from engine.views.rocket import RocketView


class FlightView(FlightModel):
    flight_id: str
    rocket: RocketView


class FlightCreated(ApiBaseView):
    message: str = "Flight successfully created"
    flight_id: str


class FlightImported(ApiBaseView):
    message: str = "Flight successfully imported from .rpy file"
    flight_id: str
    rocket_id: str
    motor_id: str
    environment_id: str


class FlightRetrieved(ApiBaseView):
    message: str = "Flight successfully retrieved"
    flight: FlightView
