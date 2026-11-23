"""The specs' defaults are RocketPy's: each is checked against the default of
the argument it stands for, read from the RocketPy installed."""

import inspect

import pytest
import rocketpy

from engine.specs import environment, flight, motor, rocket

# (spec model, its field, the RocketPy callable, its argument)
SAME_DEFAULTS = [
    (environment.EnvironmentSpec, "latitude", rocketpy.Environment, None),
    (environment.EnvironmentSpec, "longitude", rocketpy.Environment, None),
    (environment.EnvironmentSpec, "elevation", rocketpy.Environment, None),
    (environment.EnvironmentSpec, "date", rocketpy.Environment, None),
    (environment.EnvironmentSpec, "datum", rocketpy.Environment, None),
    (environment.EnvironmentSpec, "timezone", rocketpy.Environment, None),
    (environment.EnvironmentSpec, "gravity", rocketpy.Environment, None),
    (
        environment.EnvironmentSpec,
        "max_expected_height",
        rocketpy.Environment,
        None,
    ),
    (
        environment.CustomAtmosphere,
        "pressure",
        rocketpy.Environment.set_atmospheric_model,
        None,
    ),
    (
        environment.CustomAtmosphere,
        "temperature",
        rocketpy.Environment.set_atmospheric_model,
        None,
    ),
    (
        environment.CustomAtmosphere,
        "wind_u",
        rocketpy.Environment.set_atmospheric_model,
        None,
    ),
    (
        environment.CustomAtmosphere,
        "wind_v",
        rocketpy.Environment.set_atmospheric_model,
        None,
    ),
    (
        environment.ForecastAtmosphere,
        "pressure_conversion_factor",
        rocketpy.Environment.set_atmospheric_model,
        None,
    ),
    (
        environment.EnsembleAtmosphere,
        "ensemble_member",
        rocketpy.Environment.select_ensemble_member,
        "member",
    ),
    (motor.MotorSpec, "burn_time", rocketpy.SolidMotor, None),
    (motor.MotorSpec, "nozzle_position", rocketpy.SolidMotor, None),
    (motor.MotorSpec, "throat_radius", rocketpy.SolidMotor, None),
    (motor.MotorSpec, "throat_radius", rocketpy.HybridMotor, None),
    (motor.MotorSpec, "reshape_thrust_curve", rocketpy.SolidMotor, None),
    (motor.MotorSpec, "interpolation_method", rocketpy.SolidMotor, None),
    (
        motor.MotorSpec,
        "coordinate_system_orientation",
        rocketpy.SolidMotor,
        None,
    ),
    (motor.MotorSpec, "reference_pressure", rocketpy.SolidMotor, None),
    (
        rocket.RocketSpec,
        "coordinate_system_orientation",
        rocketpy.Rocket,
        None,
    ),
    (rocket.RocketSpec, "length", rocketpy.Rocket, None),
    (rocket.NosePart, "base_radius", rocketpy.Rocket.add_nose, None),
    (rocket.NosePart, "bluffness", rocketpy.Rocket.add_nose, None),
    (rocket.NosePart, "power", rocketpy.Rocket.add_nose, None),
    (
        rocket.TrapezoidalFinsPart,
        "cant_angle",
        rocketpy.Rocket.add_trapezoidal_fins,
        None,
    ),
    (
        rocket.TrapezoidalFinsPart,
        "sweep_length",
        rocketpy.Rocket.add_trapezoidal_fins,
        None,
    ),
    (
        rocket.TrapezoidalFinsPart,
        "sweep_angle",
        rocketpy.Rocket.add_trapezoidal_fins,
        None,
    ),
    (
        rocket.TrapezoidalFinsPart,
        "radius",
        rocketpy.Rocket.add_trapezoidal_fins,
        None,
    ),
    (
        rocket.TrapezoidalFinsPart,
        "airfoil",
        rocketpy.Rocket.add_trapezoidal_fins,
        None,
    ),
    (
        rocket.EllipticalFinsPart,
        "cant_angle",
        rocketpy.Rocket.add_elliptical_fins,
        None,
    ),
    (
        rocket.FreeFormFinsPart,
        "cant_angle",
        rocketpy.Rocket.add_free_form_fins,
        None,
    ),
    (rocket.TailPart, "radius", rocketpy.Rocket.add_tail, None),
    (
        rocket.RailButtonsPart,
        "angular_position",
        rocketpy.Rocket.set_rail_buttons,
        None,
    ),
    (rocket.RailButtonsPart, "radius", rocketpy.Rocket.set_rail_buttons, None),
    (
        rocket.ParachutePart,
        "sampling_rate",
        rocketpy.Rocket.add_parachute,
        None,
    ),
    (rocket.ParachutePart, "lag", rocketpy.Rocket.add_parachute, None),
    (rocket.ParachutePart, "noise", rocketpy.Rocket.add_parachute, None),
    (rocket.ParachutePart, "radius", rocketpy.Rocket.add_parachute, None),
    (rocket.ParachutePart, "height", rocketpy.Rocket.add_parachute, None),
    (rocket.ParachutePart, "porosity", rocketpy.Rocket.add_parachute, None),
    (
        rocket.ParachutePart,
        "drag_coefficient",
        rocketpy.Rocket.add_parachute,
        None,
    ),
    (
        rocket.GenericSurfacePart,
        "center_of_pressure",
        rocketpy.GenericSurface,
        None,
    ),
    (
        rocket.GenericSurfacePart,
        "active_during",
        rocketpy.GenericSurface,
        None,
    ),
    (rocket.GenericSurfacePart, "active", rocketpy.GenericSurface, None),
    (
        rocket.GenericSurfacePart,
        "control_defaults",
        rocketpy.GenericSurface,
        None,
    ),
    (
        rocket.GenericSurfacePart,
        "control_limits",
        rocketpy.GenericSurface,
        None,
    ),
    (rocket.AirBrakesPart, "clamp", rocketpy.AirBrakes, None),
    (rocket.AirBrakesPart, "override_rocket_drag", rocketpy.AirBrakes, None),
    (
        rocket.AirBrakesPart,
        "initial_deployment_level",
        rocketpy.AirBrakes,
        None,
    ),
    (rocket.AirBrakesPart, "active_during", rocketpy.AirBrakes, None),
    (
        rocket.AirBrakesPart,
        "reference_area",
        rocketpy.Rocket.add_air_brakes,
        None,
    ),
    (rocket.AirBrakesPart, "position", rocketpy.Rocket.add_air_brakes, None),
    (rocket.ControlFinsPart, "hinge_position", rocketpy.ControlFins, None),
    (rocket.ControlFinsPart, "deflection_limits", rocketpy.ControlFins, None),
    (rocket.ControlFinsPart, "active", rocketpy.ControlFins, None),
    (
        rocket.ThrustEffectorPart,
        "control_defaults",
        rocketpy.ThrustEffector,
        None,
    ),
    (
        rocket.ForceEffectorPart,
        "position",
        rocketpy.Rocket.add_effector,
        None,
    ),
    (
        rocket.ForceEffectorPart,
        "angular_position",
        rocketpy.Rocket.add_effector,
        None,
    ),
    (rocket.ForceEffectorPart, "radius", rocketpy.Rocket.add_effector, None),
    (rocket.BarometerSettings, "resolution", rocketpy.Barometer, None),
    (rocket.BarometerSettings, "noise_density", rocketpy.Barometer, None),
    (rocket.BarometerSettings, "noise_variance", rocketpy.Barometer, None),
    (
        rocket.BarometerSettings,
        "random_walk_variance",
        rocketpy.Barometer,
        None,
    ),
    (rocket.BarometerSettings, "constant_bias", rocketpy.Barometer, None),
    (
        rocket.AccelerometerSettings,
        "orientation",
        rocketpy.Accelerometer,
        None,
    ),
    (
        rocket.AccelerometerSettings,
        "consider_gravity",
        rocketpy.Accelerometer,
        None,
    ),
    (
        rocket.AccelerometerSettings,
        "cross_axis_sensitivity",
        rocketpy.Accelerometer,
        None,
    ),
    (
        rocket.GyroscopeSettings,
        "acceleration_sensitivity",
        rocketpy.Gyroscope,
        None,
    ),
    (rocket.GnssSettings, "position_accuracy", rocketpy.GnssReceiver, None),
    (rocket.GnssSettings, "altitude_accuracy", rocketpy.GnssReceiver, None),
    (rocket.SampledControllerPart, "enabled", rocketpy.Controller, None),
    (
        rocket.SampledControllerPart,
        "time_overshootable",
        rocketpy.Controller,
        None,
    ),
    (flight.FlightSpec, "name", rocketpy.Flight, None),
    (flight.FlightSpec, "inclination", rocketpy.Flight, None),
    (flight.FlightSpec, "heading", rocketpy.Flight, None),
    (flight.FlightSpec, "terminate_on_apogee", rocketpy.Flight, None),
    (flight.FlightSpec, "max_time", rocketpy.Flight, None),
    (flight.FlightSpec, "min_time_step", rocketpy.Flight, None),
    (flight.FlightSpec, "rtol", rocketpy.Flight, None),
    (flight.FlightSpec, "atol", rocketpy.Flight, None),
    (flight.FlightSpec, "time_overshoot", rocketpy.Flight, None),
    (flight.FlightSpec, "equations_of_motion", rocketpy.Flight, None),
    (flight.FlightSpec, "ode_solver", rocketpy.Flight, None),
    (flight.FlightEventSpec, "sampling_rate", rocketpy.Event, None),
    (flight.FlightEventSpec, "trigger_only_once", rocketpy.Event, None),
    (flight.FlightEventSpec, "time_overshootable", rocketpy.Event, None),
    (flight.FlightEventSpec, "enabled", rocketpy.Event, None),
    (flight.FlightEventSpec, "priority", rocketpy.Event, None),
]


@pytest.mark.parametrize(
    "model, field, function, argument",
    SAME_DEFAULTS,
    ids=[f"{m.__name__}.{f}" for m, f, _, _ in SAME_DEFAULTS],
)
def test_the_default_is_rocketpys(model, field, function, argument):
    parameter = inspect.signature(function).parameters[argument or field]
    assert parameter.default is not inspect.Parameter.empty
    assert model.model_fields[field].default == parameter.default


# Where RocketPy's default is infinity, which JSON cannot hold, the spec's
# None stands for it.
@pytest.mark.parametrize(
    "model, field, function, argument",
    [
        (flight.FlightSpec, "max_time_step", rocketpy.Flight, None),
        (
            rocket.BarometerSettings,
            "measurement_range",
            rocketpy.Barometer,
            None,
        ),
    ],
)
def test_none_stands_for_rocketpys_infinity(model, field, function, argument):
    parameter = inspect.signature(function).parameters[argument or field]
    assert parameter.default == float("inf")
    assert model.model_fields[field].default is None
