from datetime import datetime, timezone
import json
import math
import numbers
import os
import tempfile
from typing import Self, Tuple

import numpy as np

from rocketpy.simulation.flight import Flight as RocketPyFlight
from rocketpy.simulation.flight_data_exporter import FlightDataExporter
from rocketpy._encoders import RocketPyEncoder, RocketPyDecoder
from rocketpy.mathutils.function import Function
from rocketpy.tools import euler313_to_quaternions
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

from src.services.environment import EnvironmentService
from src.services.rocket import RocketService
from src.models.environment import EnvironmentModel
from src.models.motor import MotorModel, MotorKinds
from src.models.rocket import RocketModel
from src.models.flight import FlightModel
from src.models.sub.aerosurfaces import (
    NoseCone,
    Fins,
    Tail,
    Parachute,
)
from src.models.sub.tanks import MotorTank, TankFluids, TankKinds
from src.views.flight import FlightSimulation
from src.views.rocket import RocketSimulation
from src.views.motor import MotorSimulation
from src.views.environment import EnvironmentSimulation
from src.utils import collect_attributes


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
        rocket_service = RocketService.from_rocket_model(flight.rocket)
        rocket_service.require_motor()
        rocketpy_rocket = rocket_service.rocket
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
        explicit_flag = data.get("initial_solution_given")
        if isinstance(explicit_flag, bool):
            flight._initial_solution_given = explicit_flag
        else:
            flight._initial_solution_given = cls._infer_initial_solution_given(
                flight
            )
        return cls(flight=flight)

    @staticmethod
    def _infer_initial_solution_given(flight: RocketPyFlight) -> bool:
        """Infer explicit initial_solution provenance for native .rpy files."""
        raw = getattr(flight, "initial_solution", None)
        if raw is None or len(raw) != 14:
            return False

        out_of_rail_idx = getattr(flight, "out_of_rail_time_index", None)
        if (
            isinstance(out_of_rail_idx, numbers.Real)
            and not isinstance(out_of_rail_idx, bool)
            and out_of_rail_idx > 0
        ):
            return False

        env_elev = getattr(getattr(flight, "env", None), "elevation", 0.0)
        elev = 0.0
        if isinstance(env_elev, numbers.Real) and not isinstance(
            env_elev, bool
        ):
            elev_val = float(env_elev)
            if math.isfinite(elev_val):
                elev = elev_val

        deltas = (
            raw[0],
            raw[1],
            raw[2],
            raw[3] - elev,
            raw[4],
            raw[5],
            raw[6],
            raw[11],
            raw[12],
            raw[13],
        )
        if any(abs(float(delta)) > 1e-6 for delta in deltas):
            return True

        phi_init = 0.0
        rocket = getattr(flight, "rocket", None)
        rail_buttons = getattr(rocket, "rail_buttons", None)
        if rail_buttons:
            ang = rail_buttons[0].component.angular_position_rad
            csys = getattr(rocket, "_csys", 1)
            phi_init = ang if csys == 1 else 2 * math.pi - ang

        psi_init = math.radians(-float(getattr(flight, "heading", 0.0)))
        theta_init = math.radians(
            float(getattr(flight, "inclination", 90.0)) - 90.0
        )
        expected_q = euler313_to_quaternions(phi_init, theta_init, psi_init)
        actual_q = tuple(float(v) for v in raw[7:11])
        same_q = all(
            math.isclose(a, b, abs_tol=1e-5)
            for a, b in zip(actual_q, expected_q)
        )
        neg_q = all(
            math.isclose(a, -b, abs_tol=1e-5)
            for a, b in zip(actual_q, expected_q)
        )
        return not (same_q or neg_q)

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
    def _matches_isa_profile(fn, isa_fn) -> bool:
        """Return True when fn matches RocketPy's reference ISA Function."""
        if isa_fn is None:
            return False
        if fn is isa_fn:
            return True
        if not (isinstance(fn, Function) and isinstance(isa_fn, Function)):
            return False
        arrays = (
            getattr(fn, "x_array", None),
            getattr(fn, "y_array", None),
            getattr(isa_fn, "x_array", None),
            getattr(isa_fn, "y_array", None),
        )
        if not all(isinstance(arr, np.ndarray) for arr in arrays):
            return False
        fn_x, fn_y, isa_x, isa_y = arrays
        if fn_x.shape != isa_x.shape or fn_y.shape != isa_y.shape:
            return False
        return bool(np.allclose(fn_x, isa_x) and np.allclose(fn_y, isa_y))

    @staticmethod
    def _extract_env_profile(fn, isa_fn=None):
        """Extract an API-compatible scalar or tabulated profile from Function."""
        if fn is None or FlightService._matches_isa_profile(fn, isa_fn):
            return None

        source = getattr(fn, "source", fn)
        if (
            isinstance(source, (int, float))
            and not isinstance(source, bool)
            and math.isfinite(source)
        ):
            return float(source)

        if (
            isinstance(source, np.ndarray)
            and source.ndim == 2
            and source.shape[1] == 2
        ):
            return [(float(x), float(y)) for x, y in source]

        if isinstance(source, (list, tuple)) and all(
            isinstance(item, (list, tuple, np.ndarray)) and len(item) == 2
            for item in source
        ):
            return [(float(x), float(y)) for x, y in source]

        if isinstance(fn, Function):
            fn_x = getattr(fn, "x_array", None)
            fn_y = getattr(fn, "y_array", None)
            if (
                isinstance(fn_x, np.ndarray)
                and isinstance(fn_y, np.ndarray)
                and len(fn_x) > 0
                and len(fn_x) == len(fn_y)
            ):
                return [(float(x), float(y)) for x, y in zip(fn_x, fn_y)]

        return None

    @staticmethod
    def _extract_environment(env) -> EnvironmentModel:
        date = getattr(env, "date", None)
        if isinstance(date, (list, tuple)):
            dt_attr = getattr(env, "datetime_date", None)
            if isinstance(dt_attr, datetime):
                date = dt_attr
            elif len(date) >= 3:
                date = datetime(
                    int(date[0]),
                    int(date[1]),
                    int(date[2]),
                    int(date[3]) if len(date) > 3 else 0,
                    int(date[4]) if len(date) > 4 else 0,
                    int(date[5]) if len(date) > 5 else 0,
                    tzinfo=timezone.utc,
                )
            else:
                date = None

        pressure = None
        temperature = None
        wind_u = None
        wind_v = None
        if env.atmospheric_model_type == "custom_atmosphere":
            pressure = FlightService._extract_env_profile(
                getattr(env, "pressure", None),
                getattr(env, "pressure_ISA", None),
            )
            temperature = FlightService._extract_env_profile(
                getattr(env, "temperature", None),
                getattr(env, "temperature_ISA", None),
            )
            wind_u = FlightService._extract_env_profile(
                getattr(env, "wind_velocity_x", None)
            )
            wind_v = FlightService._extract_env_profile(
                getattr(env, "wind_velocity_y", None)
            )

        atm_file = getattr(env, "atmospheric_model_file", None)
        return EnvironmentModel(
            latitude=env.latitude,
            longitude=env.longitude,
            elevation=env.elevation,
            pressure=pressure,
            temperature=temperature,
            wind_u=wind_u,
            wind_v=wind_v,
            atmospheric_model_type=env.atmospheric_model_type,
            atmospheric_model_file=(
                atm_file if isinstance(atm_file, str) else None
            ),
            date=date,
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
    def _extract_fluid_density(fluid):
        """Project a rocketpy Fluid's density back onto the API schema.

        The API accepts either a scalar or a list of (T_K, density)
        samples. Rocketpy may store density as either a raw scalar or a
        ``Function`` wrapping a 2D ``(T, P) -> density`` callable. A
        full sample round-trip is not supported in this iteration;
        Function-valued densities are collapsed to a scalar evaluated
        at rocketpy's default reference (273.15 K, 101325 Pa).
        """
        density = fluid.density
        if isinstance(density, Function):
            return float(density(273.15, 101325))
        return density

    @staticmethod
    def _segment_constant_radius(bounds, func):
        """Return scalar radius if a geometry segment is constant, else None."""
        source = getattr(func, "source", None)
        if (
            isinstance(source, (int, float))
            and not isinstance(source, bool)
            and math.isfinite(source)
        ):
            return float(source)

        lo, hi = float(bounds[0]), float(bounds[1])
        if hi <= lo:
            val = float(func(lo))
            return val if math.isfinite(val) else None

        samples = [float(func(float(z))) for z in np.linspace(lo, hi, 9)]
        if all(math.isfinite(v) for v in samples) and all(
            math.isclose(v, samples[0], rel_tol=1e-9, abs_tol=1e-9)
            for v in samples[1:]
        ):
            return samples[0]
        return None

    @staticmethod
    def _extract_tank_geometry(geometry) -> dict:
        """Preserve spherical/cylindrical geometry or discretize varying segments."""
        if isinstance(geometry, SphericalTank):
            total_h = float(getattr(geometry, "total_height", 0.0))
            if total_h > 0:
                return {
                    "geometry_kind": "spherical",
                    "radius": 0.5 * total_h,
                }

        if isinstance(geometry, CylindricalTank):
            items = list(geometry.geometry.items())
            if len(items) == 1:
                const_r = FlightService._segment_constant_radius(*items[0])
                if const_r is not None:
                    return {
                        "geometry_kind": "cylindrical",
                        "radius": const_r,
                        "height": float(geometry.total_height),
                        "spherical_caps": False,
                    }
            elif len(items) == 3:
                const_radii = [
                    (idx, r)
                    for idx, item in enumerate(items)
                    if (r := FlightService._segment_constant_radius(*item))
                    is not None
                ]
                if len(const_radii) == 1:
                    mid_idx, radius = const_radii[0]
                    cap_names = {
                        getattr(
                            getattr(items[i][1], "source", None),
                            "__name__",
                            "",
                        )
                        for i in range(3)
                        if i != mid_idx
                    }
                    if cap_names == {"bottom_cap_radius", "upper_cap_radius"}:
                        return {
                            "geometry_kind": "cylindrical",
                            "radius": radius,
                            "height": float(geometry.total_height),
                            "spherical_caps": True,
                        }

        geometry_segments = []
        n_bins = 20
        for bounds, func in geometry.geometry.items():
            lo, hi = float(bounds[0]), float(bounds[1])
            const_r = FlightService._segment_constant_radius(bounds, func)
            if const_r is not None or hi <= lo:
                val = (
                    const_r
                    if const_r is not None
                    else float(func(0.5 * (lo + hi)))
                )
                geometry_segments.append(((lo, hi), val))
                continue

            step = (hi - lo) / n_bins
            for idx in range(n_bins):
                z0 = lo + idx * step
                z1 = hi if idx == n_bins - 1 else lo + (idx + 1) * step
                radius = float(func(0.5 * (z0 + z1)))
                geometry_segments.append(((z0, z1), radius))

        return {
            "geometry_kind": "custom",
            "geometry": geometry_segments,
        }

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

            data: dict = {
                "geometry": FlightService._extract_tank_geometry(
                    tank.geometry
                ),
                "gas": TankFluids(
                    name=tank.gas.name,
                    density=FlightService._extract_fluid_density(tank.gas),
                ),
                "liquid": TankFluids(
                    name=tank.liquid.name,
                    density=FlightService._extract_fluid_density(tank.liquid),
                ),
                "flux_time": tank.flux_time,
                "position": position,
                "discretize": tank.discretize,
                "tank_kind": tank_kind,
                "name": tank.name,
            }

            _f = FlightService._to_float
            match tank_kind:
                case TankKinds.LEVEL:
                    data["liquid_height"] = _f(tank.liquid_height)
                case TankKinds.MASS:
                    data["liquid_mass"] = _f(tank.liquid_mass)
                    data["gas_mass"] = _f(tank.gas_mass)
                case TankKinds.MASS_FLOW:
                    data |= {
                        "gas_mass_flow_rate_in": _f(
                            tank.gas_mass_flow_rate_in
                        ),
                        "gas_mass_flow_rate_out": _f(
                            tank.gas_mass_flow_rate_out
                        ),
                        "liquid_mass_flow_rate_in": _f(
                            tank.liquid_mass_flow_rate_in
                        ),
                        "liquid_mass_flow_rate_out": _f(
                            tank.liquid_mass_flow_rate_out
                        ),
                        "initial_liquid_mass": _f(tank.initial_liquid_mass),
                        "initial_gas_mass": _f(tank.initial_gas_mass),
                    }
                case TankKinds.ULLAGE:
                    data["ullage"] = _f(tank.ullage)

            tanks.append(MotorTank(**data))
        return tanks

    @staticmethod
    def _drag_to_list(fn) -> list:
        match getattr(fn, "source", None):
            case np.ndarray() as arr:
                return arr.tolist()
            case _:
                return [(0, 0)]

    @staticmethod
    def _extract_rocket(rocket, motor_model: MotorModel) -> RocketModel:
        nose = None
        fins_list: list[Fins] = []
        tail = None

        for surface, position in rocket.aerodynamic_surfaces:
            if hasattr(position, "z"):
                pos_z = float(position.z)
            else:
                match position:
                    case (_, _, z):
                        pos_z = z
                    case [_, _, z]:
                        pos_z = z
                    case _:
                        pos_z = position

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
            motor_position=rocket.motor_position,
            center_of_mass_without_motor=(rocket.center_of_mass_without_motor),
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
                "rtol",
                "atol",
                "verbose",
            )
            if (val := getattr(flight, attr, None)) is not None
            and isinstance(val, (int, float))
            and (isinstance(val, bool) or math.isfinite(val))
        }

        initial_solution = None
        if getattr(flight, "_initial_solution_given", False):
            raw_init = getattr(flight, "initial_solution", None)
            if raw_init is not None and len(raw_init) == 14:
                candidate = [float(val) for val in raw_init]
                if all(math.isfinite(val) for val in candidate):
                    initial_solution = candidate

        return FlightModel(
            environment=env,
            rocket=rocket,
            rail_length=flight.rail_length,
            time_overshoot=flight.time_overshoot,
            terminate_on_apogee=flight.terminate_on_apogee,
            equations_of_motion=eom,
            inclination=flight.inclination,
            heading=flight.heading,
            initial_solution=initial_solution,
            **optional,
        )

    # ------------------------------------------------------------------
    # Simulation & export
    # ------------------------------------------------------------------

    def get_flight_simulation(self) -> FlightSimulation:
        """
        Get the simulation of the flight.

        Returns:
            FlightSimulation
        """
        encoded_attributes = collect_attributes(
            self.flight,
            [
                FlightSimulation,
                RocketSimulation,
                MotorSimulation,
                EnvironmentSimulation,
            ],
        )
        flight_simulation = FlightSimulation(**encoded_attributes)

        # Project the deployment list down to name + time. Encoding the
        # Parachute objects wholesale drags each one's noise_signal - thousands
        # of samples per chute - into every simulate response, and a client
        # plotting deployment markers needs neither.
        flight_simulation.parachute_events = [
            {"name": parachute.name, "time": deploy_time}
            for deploy_time, parachute in self.flight.parachute_events
        ]
        return flight_simulation

    def get_flight_kml(self) -> bytes:
        """
        Get the flight trajectory as a KML file for Google Earth.

        Returns:
            bytes (UTF-8 encoded KML)
        """
        with tempfile.NamedTemporaryFile(suffix=".kml", delete=False) as tmp:
            tmp_path = tmp.name
        try:
            FlightDataExporter(self.flight).export_kml(file_name=tmp_path)
            with open(tmp_path, "rb") as fh:
                return fh.read()
        finally:
            if os.path.exists(tmp_path):
                os.unlink(tmp_path)

    def get_flight_rpy(self) -> bytes:
        """
        Get the portable JSON ``.rpy`` representation of the flight.

        Returns:
            bytes (UTF-8 encoded JSON)
        """
        payload = {
            "simulation": self.flight,
            "initial_solution_given": bool(
                getattr(self.flight, "_initial_solution_given", False)
            ),
        }
        return json.dumps(
            payload,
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
