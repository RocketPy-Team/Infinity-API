from typing import Self

import dill
import numpy as np

from rocketpy.motors.motor import Motor as RocketPyMotor
from rocketpy.motors.solid_motor import SolidMotor
from rocketpy.motors.liquid_motor import LiquidMotor
from rocketpy.motors.hybrid_motor import HybridMotor
from rocketpy.motors import (
    EmptyMotor,
    Fluid,
    GenericMotor,
    LevelBasedTank,
    MassBasedTank,
    MassFlowRateBasedTank,
    UllageBasedTank,
    TankGeometry,
)

from engine.exceptions import EngineValidationError

from engine import logger
from engine.models.sub.tanks import TankKinds
from engine.models.motor import MotorKinds, MotorModel
from engine.views.motor import MotorSimulation, MotorDrawingGeometryView
from engine.views.drawing import (
    DrawingBounds,
    MotorDrawingGeometry,
    MotorPatch,
)
from engine.views.summary import Curve, CurveList
from engine.curves import MOTOR_CURVES, build_curve, list_curves
from engine.serialization import collect_attributes


# ---------------------------------------------------------------------------
# Drawing-geometry helpers (module-level, shared by the motor and rocket
# drawing paths). Kept private with the `_` prefix; consumers should go
# through `MotorService.get_drawing_geometry` for the motor-only response
# or through `RocketService.get_drawing_geometry` for the composed rocket
# view (which delegates motor assembly here).
# ---------------------------------------------------------------------------
def _polygon_xy(patch) -> dict:
    """Extract (x, y) coordinate lists from a matplotlib Polygon patch.

    Rocketpy's `_MotorPlots` generator helpers return matplotlib `Polygon`
    objects; we only ever read `patch.xy` (an Nx2 numpy array) as a data
    carrier, never for rendering.
    """
    xy = np.asarray(patch.xy)
    return {"x": xy[:, 0].tolist(), "y": xy[:, 1].tolist()}


def _rebuild_polygon(x: list[float], y: list[float]):
    """Rebuild a matplotlib `Polygon` from coordinate lists.

    Used only so `_MotorPlots._generate_motor_region` can read `patch.xy`
    bounds when we assemble the motor outline.
    """
    from matplotlib.patches import (
        Polygon,
    )  # local import keeps service cold-start lean

    return Polygon(np.column_stack([np.asarray(x), np.asarray(y)]))


def _build_generic_chamber_patch(
    center_x: float, chamber_height: float, chamber_radius: float
):
    """Build a rectangular combustion-chamber polygon for a GenericMotor.

    Mirrors the vertex order of
    `rocketpy.plots.motor_plots._generate_combustion_chamber` so the patch
    can flow through `_generate_motor_region` for outline computation
    identically to a SolidMotor chamber.
    """
    from matplotlib.patches import (
        Polygon,
    )  # local import keeps service cold-start lean

    half_len = chamber_height / 2.0
    x = np.array([-half_len, half_len, half_len, -half_len])
    y = np.array(
        [chamber_radius, chamber_radius, -chamber_radius, -chamber_radius]
    )
    x = x + center_x
    return Polygon(np.column_stack([x, y]))


class MotorService:
    _motor: RocketPyMotor

    def __init__(self, motor: RocketPyMotor = None):
        self._motor = motor

    @classmethod
    def from_motor_model(cls, motor: MotorModel) -> Self:
        """
        Get the rocketpy motor object.

        Returns:
            MotorService containing the rocketpy motor object.
        """

        reshape_thrust_curve = motor.reshape_thrust_curve
        if isinstance(reshape_thrust_curve, bool):
            reshape_thrust_curve = False
        elif isinstance(reshape_thrust_curve, list):
            reshape_thrust_curve = tuple(reshape_thrust_curve)

        motor_core = {
            "thrust_source": motor.thrust_source,
            "burn_time": motor.burn_time,
            "nozzle_radius": motor.nozzle_radius,
            "dry_mass": motor.dry_mass,
            "dry_inertia": motor.dry_inertia,
            "center_of_dry_mass_position": motor.center_of_dry_mass_position,
            "coordinate_system_orientation": motor.coordinate_system_orientation,
            "interpolation_method": motor.interpolation_method,
            "reshape_thrust_curve": reshape_thrust_curve,
        }

        match MotorKinds(motor.motor_kind):
            case MotorKinds.LIQUID:
                rocketpy_motor = LiquidMotor(**motor_core)
            case MotorKinds.HYBRID:
                hybrid_optional = {}
                if motor.throat_radius is not None:
                    # Same None-guard as the SOLID branch: an absent throat
                    # radius must fall back to RocketPy's default, not reach
                    # SolidMotor as None (pi * None**2 TypeError).
                    hybrid_optional["throat_radius"] = motor.throat_radius
                rocketpy_motor = HybridMotor(
                    **motor_core,
                    **hybrid_optional,
                    grain_number=motor.grain_number,
                    grain_density=motor.grain_density,
                    grain_outer_radius=motor.grain_outer_radius,
                    grain_initial_inner_radius=motor.grain_initial_inner_radius,
                    grain_initial_height=motor.grain_initial_height,
                    grain_separation=motor.grain_separation,
                    grains_center_of_mass_position=motor.grains_center_of_mass_position,
                )
            case MotorKinds.SOLID:
                grain_params = {
                    'grain_number': motor.grain_number,
                    'grain_density': motor.grain_density,
                    'grain_outer_radius': motor.grain_outer_radius,
                    'grain_initial_inner_radius': motor.grain_initial_inner_radius,
                    'grain_initial_height': motor.grain_initial_height,
                    'grain_separation': motor.grain_separation,
                    'grains_center_of_mass_position': motor.grains_center_of_mass_position,
                }

                missing = [
                    key for key, value in grain_params.items() if value is None
                ]
                if missing:
                    raise EngineValidationError(
                        "Solid motor requires grain configuration: missing "
                        + ', '.join(missing)
                    )

                optional_params = {}
                if motor.throat_radius is not None:
                    optional_params['throat_radius'] = motor.throat_radius

                rocketpy_motor = SolidMotor(
                    **motor_core,
                    **grain_params,
                    **optional_params,
                )
            case _:
                rocketpy_motor = GenericMotor(
                    **motor_core,
                    chamber_radius=motor.chamber_radius,
                    chamber_height=motor.chamber_height,
                    chamber_position=motor.chamber_position,
                    propellant_initial_mass=motor.propellant_initial_mass,
                    nozzle_position=motor.nozzle_position,
                )

        if motor.motor_kind not in (MotorKinds.SOLID, MotorKinds.GENERIC):
            for tank in motor.tanks or []:
                # dict() would silently collapse duplicate segment ranges,
                # dropping geometry the user thinks is there — reject instead.
                if len(dict(tank.geometry)) != len(tank.geometry):
                    raise EngineValidationError(
                        f"Tank '{tank.name}' has duplicate geometry segment"
                        " ranges; each [x0, x1] range must be unique."
                    )
                tank_core = {
                    "name": tank.name,
                    "geometry": TankGeometry(
                        geometry_dict=dict(tank.geometry)
                    ),
                    "flux_time": tank.flux_time,
                    # RocketPy needs live Fluid objects — passing the pydantic
                    # TankFluids through crashes on the first density lookup.
                    "gas": Fluid(name=tank.gas.name, density=tank.gas.density),
                    "liquid": Fluid(
                        name=tank.liquid.name, density=tank.liquid.density
                    ),
                    "discretize": tank.discretize,
                }

                match tank.tank_kind:
                    case TankKinds.LEVEL:
                        rocketpy_tank = LevelBasedTank(
                            **tank_core, liquid_height=tank.liquid_height
                        )
                    case TankKinds.MASS:
                        rocketpy_tank = MassBasedTank(
                            **tank_core,
                            liquid_mass=tank.liquid_mass,
                            gas_mass=tank.gas_mass,
                        )
                    case TankKinds.MASS_FLOW:
                        rocketpy_tank = MassFlowRateBasedTank(
                            **tank_core,
                            gas_mass_flow_rate_in=tank.gas_mass_flow_rate_in,
                            gas_mass_flow_rate_out=tank.gas_mass_flow_rate_out,
                            liquid_mass_flow_rate_in=tank.liquid_mass_flow_rate_in,
                            liquid_mass_flow_rate_out=tank.liquid_mass_flow_rate_out,
                            initial_liquid_mass=tank.initial_liquid_mass,
                            initial_gas_mass=tank.initial_gas_mass,
                        )
                    case TankKinds.ULLAGE:
                        rocketpy_tank = UllageBasedTank(
                            **tank_core, ullage=tank.ullage
                        )
                rocketpy_motor.add_tank(rocketpy_tank, tank.position)

        return cls(motor=rocketpy_motor)

    @property
    def motor(self) -> RocketPyMotor:
        return self._motor

    @motor.setter
    def motor(self, motor: RocketPyMotor):
        self._motor = motor

    def get_motor_simulation(self) -> MotorSimulation:
        """
        Get the simulation of the motor.

        Returns:
            MotorSimulation
        """
        encoded_attributes = collect_attributes(
            self.motor,
            [MotorSimulation],
        )
        motor_simulation = MotorSimulation(**encoded_attributes)
        return motor_simulation

    def list_curves(self) -> CurveList:
        """List the plottable motor curves available for decimated fetch."""
        return CurveList(
            message="Available motor curves",
            curves=list_curves(self._motor, MOTOR_CURVES),
        )

    def get_curve(self, name: str, max_points: int = 800) -> Curve:
        """Return a single decimated motor curve by name."""
        return build_curve(self._motor, name, MOTOR_CURVES, max_points)

    def get_motor_binary(self) -> bytes:
        """
        Get the binary representation of the motor.

        Returns:
            bytes
        """
        return dill.dumps(self.motor)

    # --------------------------------------------------------------------
    # Drawing geometry
    # --------------------------------------------------------------------
    def get_drawing_geometry(
        self,
        motor_position: float = 0.0,
        parent_csys: int = 1,
    ) -> MotorDrawingGeometryView:
        """Build a motor-only drawing-geometry response.

        Defaults render the motor at its own coordinate origin
        (`motor_position=0`, `parent_csys=1`) so the payload can be used
        standalone in the playground's "motor-only" view. Callers that
        embed the motor into a rocket (see ``RocketService``) pass the
        rocket-level position + csys to align the motor inside the rocket
        frame.

        Raises:
            EngineValidationError if the motor has no drawable patches.
        """
        motor_geometry, _nozzle_position = self.build_drawing_geometry(
            motor_position=motor_position, parent_csys=parent_csys
        )
        if motor_geometry is None:
            raise EngineValidationError("Motor has no drawable geometry.")
        # Fall back to the nozzle radius when the motor has no drawable
        # patches (e.g. EmptyMotor) so the bounds aren't a zero-height
        # line. Every real rocketpy motor class exposes nozzle_radius.
        fallback_radius = float(
            getattr(self._motor, "nozzle_radius", 0.0) or 0.0
        )
        return MotorDrawingGeometryView(
            motor=motor_geometry,
            coordinate_system_orientation=str(
                self._motor.coordinate_system_orientation
            ),
            bounds=_compute_motor_bounds(motor_geometry, fallback_radius),
        )

    def build_drawing_geometry(
        self,
        motor_position: float,
        parent_csys: int,
    ) -> tuple[MotorDrawingGeometry | None, float]:
        """Construct motor patches + the absolute nozzle x-position.

        Returned as a tuple so the rocket service can use the nozzle
        position when extending body tubes to meet the motor. Standalone
        motor rendering can discard the second element.
        """
        motor = self._motor
        total_csys = parent_csys * motor._csys
        nozzle_position = motor_position + motor.nozzle_position * total_csys

        if isinstance(motor, EmptyMotor):
            return (
                MotorDrawingGeometry(
                    type="empty",
                    position=float(motor_position),
                    nozzle_position=float(nozzle_position),
                    patches=[],
                ),
                float(nozzle_position),
            )

        patches: list[MotorPatch] = []
        grains_cm_position: float | None = None
        motor_type = "generic"

        if isinstance(motor, SolidMotor):
            motor_type = "solid"
            grains_cm_position = (
                motor_position
                + motor.grains_center_of_mass_position * total_csys
            )
            chamber = motor.plots._generate_combustion_chamber(
                translate=(grains_cm_position, 0), label=None
            )
            patches.append(MotorPatch(role="chamber", **_polygon_xy(chamber)))
            for grain in motor.plots._generate_grains(
                translate=(grains_cm_position, 0)
            ):
                patches.append(MotorPatch(role="grain", **_polygon_xy(grain)))
        elif isinstance(motor, HybridMotor):
            motor_type = "hybrid"
            grains_cm_position = (
                motor_position
                + motor.grains_center_of_mass_position * total_csys
            )
            chamber = motor.plots._generate_combustion_chamber(
                translate=(grains_cm_position, 0), label=None
            )
            patches.append(MotorPatch(role="chamber", **_polygon_xy(chamber)))
            for grain in motor.plots._generate_grains(
                translate=(grains_cm_position, 0)
            ):
                patches.append(MotorPatch(role="grain", **_polygon_xy(grain)))
            for tank, _center in motor.plots._generate_positioned_tanks(
                translate=(motor_position, 0), csys=total_csys
            ):
                patches.append(MotorPatch(role="tank", **_polygon_xy(tank)))
        elif isinstance(motor, LiquidMotor):
            motor_type = "liquid"
            for tank, _center in motor.plots._generate_positioned_tanks(
                translate=(motor_position, 0), csys=total_csys
            ):
                patches.append(MotorPatch(role="tank", **_polygon_xy(tank)))
        elif isinstance(motor, GenericMotor):
            # RocketPy's Rocket.draw() does not render a chamber for
            # GenericMotor — `_generate_combustion_chamber` depends on
            # grain fields GenericMotor lacks. We build an equivalent
            # rectangular chamber from the GenericMotor fields so users
            # see their chamber geometry in the playground.
            motor_type = "generic"
            chamber_center_x = (
                motor_position + motor.chamber_position * total_csys
            )
            chamber_patch = _build_generic_chamber_patch(
                center_x=chamber_center_x,
                chamber_height=motor.chamber_height,
                chamber_radius=motor.chamber_radius,
            )
            patches.append(
                MotorPatch(role="chamber", **_polygon_xy(chamber_patch))
            )

        # Nozzle is always appended after the body so the motor-region
        # outline encompasses it, matching rocketpy.
        nozzle_patch = motor.plots._generate_nozzle(
            translate=(nozzle_position, 0), csys=parent_csys
        )
        patches.append(MotorPatch(role="nozzle", **_polygon_xy(nozzle_patch)))

        # Motor-region outline. `_generate_motor_region` reads patch.xy
        # arrays, so we rebuild matplotlib Polygons once from our
        # coordinate copies. Any failure here is logged and dropped; the
        # outline is advisory, not load-bearing.
        try:
            mpl_patches = [_rebuild_polygon(p.x, p.y) for p in patches]
            outline_patch = motor.plots._generate_motor_region(
                list_of_patches=mpl_patches
            )
            patches.insert(
                0, MotorPatch(role="outline", **_polygon_xy(outline_patch))
            )
        except Exception as exc:  # pragma: no cover - defensive
            logger.warning("Failed to generate motor outline patch: %s", exc)

        return (
            MotorDrawingGeometry(
                type=motor_type,
                position=float(motor_position),
                nozzle_position=float(nozzle_position),
                grains_center_of_mass_position=(
                    float(grains_cm_position)
                    if grains_cm_position is not None
                    else None
                ),
                patches=patches,
            ),
            float(nozzle_position),
        )


def _compute_motor_bounds(
    motor: MotorDrawingGeometry, radius: float
) -> DrawingBounds:
    """Compute a tight bounding box for a motor-only drawing payload.

    Mirrors the rocket-side bounds helper but limited to motor patches —
    callers who want rocket-wide bounds use the rocket service's own
    computation.
    """
    xs: list[float] = []
    ys: list[float] = []
    for patch in motor.patches:
        xs += patch.x
        ys += patch.y
    if not xs:
        xs = [float(motor.position)]
    if not ys:
        ys = [-float(radius), float(radius)]
    return DrawingBounds(
        x_min=float(min(xs)),
        x_max=float(max(xs)),
        y_min=float(min(ys)),
        y_max=float(max(ys)),
    )
