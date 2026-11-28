import json
from datetime import datetime, timezone
from typing import Optional, Self, Tuple

import numpy as np

from rocketpy.simulation.flight import Flight as RocketPyFlight
from rocketpy._encoders import RocketPyEncoder, RocketPyDecoder
from rocketpy.mathutils.function import Function
from rocketpy.motors.solid_motor import SolidMotor
from rocketpy.motors.liquid_motor import LiquidMotor
from rocketpy.motors.hybrid_motor import HybridMotor
from rocketpy import (
    CylindricalTank,
    LevelBasedTank,
    MassBasedTank,
    SphericalTank,
    UllageBasedTank,
)
from rocketpy.rocket.aero_surface import (
    NoseCone as RocketPyNoseCone,
    TrapezoidalFins as RocketPyTrapezoidalFins,
    EllipticalFins as RocketPyEllipticalFins,
    Tail as RocketPyTail,
)

from engine.services.environment import EnvironmentService
from engine.services.rocket import RocketService
from engine.models.environment import EnvironmentModel
from engine.models.motor import MotorModel, MotorKinds
from engine.models.rocket import RocketModel
from engine.models.flight import FlightModel
from engine.models.sub.aerosurfaces import (
    NoseCone,
    Fins,
    Tail,
    Parachute,
)
from engine.builders.tanks import DEFAULT_PRESSURE, DEFAULT_TEMPERATURE
from engine.models.sub.tanks import (
    MotorTank,
    TankFluids,
    TankKinds,
    TankShapes,
)
from engine.views.summary import (
    AttitudeCurve,
    Curve,
    CurveList,
    FlightEvent,
    FlightSummary,
    TrajectoryCurve,
)
from engine.curves import (
    FLIGHT_CURVES,
    build_attitude,
    build_curve,
    build_trajectory,
    list_curves,
)


class FlightService:
    _flight: RocketPyFlight

    def __init__(self, flight: RocketPyFlight = None):
        self._flight = flight

    @classmethod
    def from_flight_model(cls, flight: FlightModel) -> Self:
        """
        Get the rocketpy flight object.

        Returns:
            FlightService containing the rocketpy flight object.
        """
        rocketpy_env = EnvironmentService.from_env_model(
            flight.environment
        ).environment
        rocketpy_rocket = RocketService.from_rocket_model(flight.rocket).rocket
        rocketpy_flight = RocketPyFlight(
            rocket=rocketpy_rocket,
            environment=rocketpy_env,
            rail_length=flight.rail_length,
            terminate_on_apogee=flight.terminate_on_apogee,
            time_overshoot=flight.time_overshoot,
            equations_of_motion=flight.equations_of_motion,
            **flight.get_additional_parameters(),
        )
        return cls(flight=rocketpy_flight)

    @classmethod
    def from_rpy(cls, content: bytes) -> Self:
        """
        Deserialize a JSON-based ``.rpy`` file into a FlightService.

        The ``.rpy`` format is RocketPy's native portable
        serialization (plain JSON via ``RocketPyEncoder`` /
        ``RocketPyDecoder``).  It is architecture-, OS-, and
        Python-version-agnostic.

        Args:
            content: raw bytes of a ``.rpy`` JSON file.

        Returns:
            FlightService wrapping the deserialized flight.

        Raises:
            ValueError: If the payload is not valid ``.rpy`` JSON
                        or does not contain a Flight.
        """
        data = json.loads(content)
        if not isinstance(data, dict):
            raise ValueError("File does not contain a valid .rpy JSON object")
        simulation = data.get("simulation", data)
        flight = json.loads(
            json.dumps(simulation),
            cls=RocketPyDecoder,
            resimulate=False,
        )
        if not isinstance(flight, RocketPyFlight):
            raise ValueError("File does not contain a RocketPy Flight object")
        return cls(flight=flight)

    @property
    def flight(self) -> RocketPyFlight:
        return self._flight

    @flight.setter
    def flight(self, flight: RocketPyFlight):
        self._flight = flight

    def extract_models(
        self,
    ) -> Tuple[EnvironmentModel, MotorModel, RocketModel, FlightModel]:
        """
        Decompose a live RocketPy Flight into the API model
        hierarchy: Environment, Motor, Rocket, Flight.

        Returns:
            (EnvironmentModel, MotorModel, RocketModel, FlightModel)
        """
        env_model = self._extract_environment(self.flight.env)
        motor_model = self._extract_motor(self.flight.rocket.motor)
        rocket_model = self._extract_rocket(self.flight.rocket, motor_model)
        flight_model = self._extract_flight(
            self.flight, env_model, rocket_model
        )
        return env_model, motor_model, rocket_model, flight_model

    # ------------------------------------------------------------------
    # Private extraction helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _coerce_date(date) -> Optional[datetime]:
        """Normalize a RocketPy ``env.date`` into a datetime (or None).

        RocketPy stores the launch date as a ``(year, month, day, hour)``
        tuple in UTC, but :class:`EnvironmentModel` expects a datetime. A
        round-tripped ``.rpy`` therefore yields a list here; pass real
        datetimes through untouched.
        """
        if date is None or isinstance(date, datetime):
            return date
        if isinstance(date, (tuple, list)) and date:
            parts = [int(p) for p in date[:5]]
            year, month, day = parts[0], parts[1], parts[2]
            hour = parts[3] if len(parts) > 3 else 0
            minute = parts[4] if len(parts) > 4 else 0
            return datetime(
                year, month, day, hour, minute, tzinfo=timezone.utc
            )
        return None

    @classmethod
    def _extract_environment(cls, env) -> EnvironmentModel:
        return EnvironmentModel(
            latitude=env.latitude,
            longitude=env.longitude,
            elevation=env.elevation,
            atmospheric_model_type=env.atmospheric_model_type,
            date=cls._coerce_date(env.date),
        )

    @staticmethod
    def _extract_motor(motor) -> MotorModel:
        match motor:
            case SolidMotor():
                kind = MotorKinds.SOLID
            case HybridMotor():
                kind = MotorKinds.HYBRID
            case LiquidMotor():
                kind = MotorKinds.LIQUID
            case _:
                kind = MotorKinds.GENERIC

        thrust = motor.thrust_source
        match thrust:
            case np.ndarray():
                thrust = thrust.tolist()
            case _ if callable(thrust):
                # A thrust given as a function (or a ``Function``): the
                # points RocketPy read it at, which are what it flies.
                thrust = np.asarray(motor.thrust.source).tolist()

        data = {
            "thrust_source": thrust,
            "burn_time": motor.burn_duration,
            "nozzle_radius": motor.nozzle_radius,
            "dry_mass": motor.dry_mass,
            "dry_inertia": (
                motor.dry_I_11,
                motor.dry_I_22,
                motor.dry_I_33,
            ),
            "center_of_dry_mass_position": (motor.center_of_dry_mass_position),
            "motor_kind": kind,
            "interpolation_method": motor.interpolate,
            "coordinate_system_orientation": (
                motor.coordinate_system_orientation
            ),
        }

        match kind:
            case MotorKinds.SOLID | MotorKinds.HYBRID:
                data |= {
                    "grain_number": motor.grain_number,
                    "grain_density": motor.grain_density,
                    "grain_outer_radius": motor.grain_outer_radius,
                    "grain_initial_inner_radius": (
                        motor.grain_initial_inner_radius
                    ),
                    "grain_initial_height": (motor.grain_initial_height),
                    "grain_separation": motor.grain_separation,
                    "grains_center_of_mass_position": (
                        motor.grains_center_of_mass_position
                    ),
                    "throat_radius": motor.throat_radius,
                }
                if kind is MotorKinds.HYBRID:
                    data["tanks"] = FlightService._extract_tanks(motor)
            case MotorKinds.LIQUID:
                data["tanks"] = FlightService._extract_tanks(motor)
            case MotorKinds.GENERIC:
                data |= {
                    "chamber_radius": getattr(motor, "chamber_radius", None),
                    "chamber_height": getattr(motor, "chamber_height", None),
                    "chamber_position": getattr(
                        motor, "chamber_position", None
                    ),
                    "propellant_initial_mass": getattr(
                        motor,
                        "propellant_initial_mass",
                        None,
                    ),
                    "nozzle_position": getattr(motor, "nozzle_position", None),
                }

        return MotorModel(**data)

    @staticmethod
    def _to_float(value) -> float:
        """Extract a plain float from a RocketPy Function or scalar."""
        match value:
            case Function():
                return float(value(0))
            case _:
                return float(value)

    @staticmethod
    def _extract_tanks(motor) -> list[MotorTank]:
        tanks: list[MotorTank] = []
        for entry in motor.positioned_tanks:
            tank, position = entry["tank"], entry["position"]

            match tank:
                case LevelBasedTank():
                    tank_kind = TankKinds.LEVEL
                case MassBasedTank():
                    tank_kind = TankKinds.MASS
                case UllageBasedTank():
                    tank_kind = TankKinds.ULLAGE
                case _:
                    tank_kind = TankKinds.MASS_FLOW

            _t = FlightService._timed
            data: dict = {
                **FlightService._tank_shape(tank.geometry),
                "gas": TankFluids(
                    name=tank.gas.name,
                    density=FlightService._density(tank.gas),
                ),
                "liquid": TankFluids(
                    name=tank.liquid.name,
                    density=FlightService._density(tank.liquid),
                ),
                "flux_time": tank.flux_time,
                "position": position,
                "discretize": tank.discretize,
                "temperature": _t(tank.temperature),
                "pressure": _t(tank.pressure),
                "tank_kind": tank_kind,
                "name": tank.name,
            }

            _f = FlightService._to_float
            match tank_kind:
                case TankKinds.LEVEL:
                    data["liquid_height"] = _t(tank.liquid_height)
                case TankKinds.MASS:
                    data["liquid_mass"] = _t(tank.liquid_mass)
                    data["gas_mass"] = _t(tank.gas_mass)
                case TankKinds.MASS_FLOW:
                    data |= {
                        "gas_mass_flow_rate_in": _t(
                            tank.gas_mass_flow_rate_in
                        ),
                        "gas_mass_flow_rate_out": _t(
                            tank.gas_mass_flow_rate_out
                        ),
                        "liquid_mass_flow_rate_in": _t(
                            tank.liquid_mass_flow_rate_in
                        ),
                        "liquid_mass_flow_rate_out": _t(
                            tank.liquid_mass_flow_rate_out
                        ),
                        "initial_liquid_mass": _f(tank.initial_liquid_mass),
                        "initial_gas_mass": _f(tank.initial_gas_mass),
                    }
                case TankKinds.ULLAGE:
                    data["ullage"] = _t(tank.ullage)

            tanks.append(MotorTank(**data))
        return tanks

    @staticmethod
    def _tank_shape(geometry) -> dict:
        """A RocketPy tank geometry as the fields of ``MotorTank``: its own
        shape for a cylinder or a sphere, else its stretches, each with its
        radius at its middle."""
        match geometry:
            case CylindricalTank():
                described = geometry.to_dict()
                return {
                    "tank_shape": TankShapes.CYLINDER,
                    "radius": float(described["radius"]),
                    "height": float(described["height"]),
                    "spherical_caps": bool(described["spherical_caps"]),
                }
            case SphericalTank():
                return {
                    "tank_shape": TankShapes.SPHERE,
                    "radius": float(geometry.to_dict()["radius"]),
                }
            case _:
                return {
                    "geometry": [
                        (
                            (float(low), float(high)),
                            float(radius((low + high) / 2)),
                        )
                        for (low, high), radius in geometry.geometry.items()
                    ]
                }

    @staticmethod
    def _timed(value):
        """A RocketPy value of time as ``MotorTank`` takes it: a number when
        it does not change, else its (time, value) rows."""
        match value:
            case Function() if (
                isinstance(value.source, np.ndarray)
                and value.source.ndim == 2
                and value.source.shape[1] == 2
            ):
                rows = value.source
                if np.all(rows[:, 1] == rows[0, 1]):
                    return float(rows[0, 1])
                return [(float(t), float(v)) for t, v in rows]
            case Function():
                return float(value(0))
            case _:
                return float(value)

    @staticmethod
    def _density(fluid):
        """A RocketPy fluid's density as ``TankFluids`` takes it: a number,
        or its (temperature, pressure, density) rows."""
        density = fluid.density
        match density:
            case Function() if (
                isinstance(density.source, np.ndarray)
                and density.source.ndim == 2
                and density.source.shape[1] == 3
            ):
                return [tuple(float(v) for v in row) for row in density.source]
            case Function():
                return float(
                    fluid.density_function(
                        DEFAULT_TEMPERATURE, DEFAULT_PRESSURE
                    )
                )
            case _:
                return float(density)

    @staticmethod
    def _drag_to_list(fn) -> list:
        match getattr(fn, "source", None):
            case np.ndarray() as arr:
                return arr.tolist()
            case _:
                return [(0, 0)]

    @staticmethod
    def _axial(value) -> float:
        """Reduce a RocketPy position to its axial (z) component as a float.

        Surface/motor positions round-trip out of a ``.rpy`` as RocketPy
        ``Vector`` objects (and are Vectors on live rockets too), while a
        freshly built model may carry a plain scalar or a 3-tuple. Normalize
        all of them to the single axial coordinate the API models store.
        """
        z = getattr(value, "z", None)
        if z is not None:
            return float(z)
        if isinstance(value, (tuple, list)) and len(value) >= 3:
            return float(value[2])
        return float(value)

    @staticmethod
    def _extract_rocket(rocket, motor_model: MotorModel) -> RocketModel:
        nose = None
        fins_list: list[Fins] = []
        tail = None

        for surface, position in rocket.aerodynamic_surfaces:
            pos_z = FlightService._axial(position)

            match surface:
                case RocketPyNoseCone():
                    nose = NoseCone(
                        name=surface.name,
                        length=surface.length,
                        kind=surface.kind,
                        position=pos_z,
                        base_radius=surface.base_radius,
                        rocket_radius=surface.rocket_radius,
                    )
                case RocketPyTrapezoidalFins():
                    fins_list.append(
                        Fins(
                            fins_kind="trapezoidal",
                            name=surface.name,
                            n=surface.n,
                            root_chord=surface.root_chord,
                            span=surface.span,
                            position=pos_z,
                            tip_chord=getattr(surface, "tip_chord", None),
                            cant_angle=getattr(surface, "cant_angle", None),
                            rocket_radius=surface.rocket_radius,
                        )
                    )
                case RocketPyEllipticalFins():
                    fins_list.append(
                        Fins(
                            fins_kind="elliptical",
                            name=surface.name,
                            n=surface.n,
                            root_chord=surface.root_chord,
                            span=surface.span,
                            position=pos_z,
                            rocket_radius=surface.rocket_radius,
                        )
                    )
                case RocketPyTail():
                    tail = Tail(
                        name=surface.name,
                        top_radius=surface.top_radius,
                        bottom_radius=surface.bottom_radius,
                        length=surface.length,
                        position=pos_z,
                        radius=surface.rocket_radius,
                    )

        parachutes = (
            [
                Parachute(
                    name=p.name,
                    cd_s=p.cd_s,
                    trigger=p.trigger,
                    sampling_rate=p.sampling_rate,
                    lag=p.lag,
                    noise=p.noise,
                )
                for p in rocket.parachutes
            ]
            if rocket.parachutes
            else None
        )

        inertia = (
            rocket.I_11_without_motor,
            rocket.I_22_without_motor,
            rocket.I_33_without_motor,
        )

        # Schema requires at least one Fins entry; n=0 means
        # no physical fins (safe for downstream aero calculations).
        default_fins = [
            Fins(
                fins_kind="trapezoidal",
                name="default",
                n=0,
                root_chord=0,
                span=0,
                position=0,
            )
        ]

        return RocketModel(
            motor=motor_model,
            radius=rocket.radius,
            mass=rocket.mass,
            motor_position=FlightService._axial(rocket.motor_position),
            center_of_mass_without_motor=FlightService._axial(
                rocket.center_of_mass_without_motor
            ),
            inertia=inertia,
            power_off_drag=FlightService._drag_to_list(rocket.power_off_drag),
            power_on_drag=FlightService._drag_to_list(rocket.power_on_drag),
            coordinate_system_orientation=(
                rocket.coordinate_system_orientation
            ),
            nose=nose,
            fins=fins_list or default_fins,
            tail=tail,
            parachutes=parachutes,
        )

    @staticmethod
    def _extract_flight(
        flight,
        env: EnvironmentModel,
        rocket: RocketModel,
    ) -> FlightModel:
        match getattr(flight, "equations_of_motion", "standard"):
            case str() as eom:
                pass
            case _:
                eom = "standard"

        optional = {
            attr: val
            for attr in (
                "max_time",
                "max_time_step",
                "min_time_step",
                "verbose",
            )
            if (val := getattr(flight, attr, None)) is not None
        }
        # rtol/atol may be a scalar OR a per-state list of 13 tolerances in
        # RocketPy; the flat model only carries a scalar, so keep scalars and
        # fall back to the model default for the (uncommon) vector form.
        for attr in ("rtol", "atol"):
            val = getattr(flight, attr, None)
            if isinstance(val, (int, float)):
                optional[attr] = val

        return FlightModel(
            environment=env,
            rocket=rocket,
            rail_length=flight.rail_length,
            time_overshoot=flight.time_overshoot,
            terminate_on_apogee=flight.terminate_on_apogee,
            equations_of_motion=eom,
            inclination=flight.inclination,
            heading=flight.heading,
            **optional,
        )

    # ------------------------------------------------------------------
    # Simulation & export
    # ------------------------------------------------------------------

    def _scalar(self, attr: str):
        """Read a scalar flight attribute as a float, or None if unavailable."""
        try:
            value = getattr(self.flight, attr)
            return None if value is None else float(value)
        except Exception:
            return None

    def _event_timeline(self) -> list[FlightEvent]:
        """Build the flight event timeline from documented scalar attributes.

        Derived from stable, versioned attributes (rail exit, motor burnout,
        apogee, parachute deployments, impact) rather than the internal event
        trigger objects, so it stays robust across RocketPy versions.
        """
        events: list[FlightEvent] = [
            FlightEvent(kind="ignition", name="Ignition", time=0.0)
        ]

        oor = self._scalar("out_of_rail_time")
        if oor is not None:
            events.append(
                FlightEvent(
                    kind="out_of_rail",
                    name="Rail exit",
                    time=oor,
                    velocity=self._scalar("out_of_rail_velocity"),
                )
            )

        try:
            burnout = float(self.flight.rocket.motor.burn_out_time)
        except Exception:
            burnout = None
        if burnout is not None:
            events.append(
                FlightEvent(kind="burnout", name="Motor burnout", time=burnout)
            )

        apogee_time = self._scalar("apogee_time")
        if apogee_time is not None:
            events.append(
                FlightEvent(
                    kind="apogee",
                    name="Apogee",
                    time=apogee_time,
                    altitude=self._scalar("apogee"),
                )
            )

        for entry in getattr(self.flight, "parachute_events", None) or []:
            try:
                deploy_time = float(entry[0])
                parachute = entry[1]
                name = getattr(parachute, "name", "Parachute")
            except Exception:
                continue
            events.append(
                FlightEvent(
                    kind="parachute_deployment",
                    name=f"{name} deployment",
                    time=deploy_time,
                )
            )

        t_final = self._scalar("t_final")
        if t_final is not None:
            events.append(
                FlightEvent(
                    kind="impact",
                    name="Impact",
                    time=t_final,
                    velocity=self._scalar("impact_velocity"),
                )
            )

        events.sort(key=lambda e: e.time)
        return events

    def get_flight_summary(self) -> FlightSummary:
        """
        Build the typed hero-scalars + event-timeline summary (the default
        simulate payload). Heavy discretized curves are served separately by
        the per-curve endpoints.

        Returns:
            FlightSummary
        """
        x_impact = self._scalar("x_impact")
        y_impact = self._scalar("y_impact")
        drift = None
        if x_impact is not None and y_impact is not None:
            drift = float((x_impact**2 + y_impact**2) ** 0.5)

        return FlightSummary(
            apogee=self._scalar("apogee"),
            apogee_time=self._scalar("apogee_time"),
            apogee_x=self._scalar("apogee_x"),
            apogee_y=self._scalar("apogee_y"),
            apogee_freestream_speed=self._scalar("apogee_freestream_speed"),
            max_speed=self._scalar("max_speed"),
            max_speed_time=self._scalar("max_speed_time"),
            max_mach_number=self._scalar("max_mach_number"),
            max_mach_number_time=self._scalar("max_mach_number_time"),
            max_acceleration=self._scalar("max_acceleration"),
            max_acceleration_time=self._scalar("max_acceleration_time"),
            max_dynamic_pressure=self._scalar("max_dynamic_pressure"),
            out_of_rail_time=self._scalar("out_of_rail_time"),
            out_of_rail_velocity=self._scalar("out_of_rail_velocity"),
            out_of_rail_stability_margin=self._scalar(
                "out_of_rail_stability_margin"
            ),
            initial_stability_margin=self._scalar("initial_stability_margin"),
            max_stability_margin=self._scalar("max_stability_margin"),
            min_stability_margin=self._scalar("min_stability_margin"),
            flight_time=self._scalar("t_final"),
            x_impact=x_impact,
            y_impact=y_impact,
            impact_velocity=self._scalar("impact_velocity"),
            drift=drift,
            events=self._event_timeline(),
        )

    def list_curves(self) -> CurveList:
        """List the plottable flight curves available for decimated fetch."""
        return CurveList(
            flight_time=self._scalar("t_final"),
            curves=list_curves(self.flight, FLIGHT_CURVES),
        )

    def get_curve(self, name: str, max_points: int = 800) -> Curve:
        """Return a single decimated flight curve by name."""
        return build_curve(self.flight, name, FLIGHT_CURVES, max_points)

    def get_trajectory(self, max_points: int = 1000) -> TrajectoryCurve:
        """Return the decimated 3-D trajectory (ground track / playback)."""
        return build_trajectory(self.flight, max_points)

    def get_attitude(self, max_points: int = 1000) -> AttitudeCurve:
        """Return the decimated attitude quaternion (playback data source)."""
        return build_attitude(self.flight, max_points)

    def get_flight_rpy(self) -> bytes:
        """
        Get the portable JSON ``.rpy`` representation of the flight.

        Returns:
            bytes (UTF-8 encoded JSON)
        """
        return json.dumps(
            {"simulation": self.flight},
            cls=RocketPyEncoder,
            indent=2,
            include_outputs=False,
        ).encode()

    @staticmethod
    def generate_notebook(flight_id: str) -> dict:
        """
        Generate a Jupyter notebook dict for a given flight.

        The notebook loads the flight's ``.rpy`` file and calls
        ``flight.all_info()``, giving power users a quick
        playground.

        Args:
            flight_id: Persisted flight identifier.

        Returns:
            dict representing a valid .ipynb (nbformat 4).
        """
        rpy_filename = f"rocketpy_flight_{flight_id}.rpy"
        cells = [
            {
                "cell_type": "markdown",
                "metadata": {},
                "source": [
                    "# RocketPy Flight Analysis\n",
                    "\n",
                    "This notebook was auto-generated by "
                    "**Infinity API**.\n",
                    "\n",
                    "It loads a serialised RocketPy `Flight` "
                    "object so you can inspect and extend the "
                    "analysis interactively.",
                ],
            },
            {
                "cell_type": "code",
                "execution_count": None,
                "metadata": {},
                "outputs": [],
                "source": [
                    "from rocketpy.utilities import load_from_rpy\n",
                    "import matplotlib\n",
                ],
            },
            {
                "cell_type": "code",
                "execution_count": None,
                "metadata": {},
                "outputs": [],
                "source": [
                    "flight = load_from_rpy("
                    f'"{rpy_filename}", '
                    "resimulate=True)\n",
                    "\n",
                    "flight.all_info()",
                ],
            },
        ]
        notebook = {
            "nbformat": 4,
            "nbformat_minor": 5,
            "metadata": {
                "kernelspec": {
                    "display_name": "Python 3",
                    "language": "python",
                    "name": "python3",
                },
                "language_info": {
                    "name": "python",
                    "version": "3.12.0",
                },
            },
            "cells": cells,
        }
        return notebook
