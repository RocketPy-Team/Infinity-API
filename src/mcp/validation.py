"""Static and physics design-rule validation without running ODE solve."""

from __future__ import annotations

import math
import numbers

from fastapi import HTTPException
from rocketpy.motors.empty_motor import EmptyMotor

from src.mcp.schemas import (
    DesignStaticSummary,
    ValidationFinding,
    ValidationReport,
)
from src.models.flight import FlightModel
from src.services.environment import EnvironmentService
from src.services.rocket import RocketService

_GRAVITY_MS2 = 9.80665


def validate_flight_model(flight_model: FlightModel) -> ValidationReport:
    """Validate schema, RocketPy construction, and static flight margins."""
    findings: list[ValidationFinding] = []

    resolved_elevation: float | None = None
    try:
        env_service = EnvironmentService.from_env_model(
            flight_model.environment
        )
        raw_elev = getattr(env_service.environment, "elevation", None)
        if isinstance(raw_elev, numbers.Real) and not isinstance(
            raw_elev, bool
        ):
            elev_val = float(raw_elev)
            if math.isfinite(elev_val):
                resolved_elevation = elev_val
        if resolved_elevation is None:
            findings.append(
                ValidationFinding(
                    severity="error",
                    code="ENVIRONMENT_INVALID",
                    message=(
                        "Environment elevation must be a finite number "
                        f"(got {raw_elev!r})."
                    ),
                )
            )
    except (HTTPException, ValueError, TypeError) as exc:
        detail = exc.detail if isinstance(exc, HTTPException) else str(exc)
        findings.append(
            ValidationFinding(
                severity="error",
                code="ENVIRONMENT_INVALID",
                message=f"Environment construction failed: {detail}",
            )
        )

    try:
        rocket_service = RocketService.from_rocket_model(flight_model.rocket)
    except (HTTPException, ValueError, TypeError) as exc:
        detail = exc.detail if isinstance(exc, HTTPException) else str(exc)
        findings.append(
            ValidationFinding(
                severity="error",
                code="ROCKET_OR_MOTOR_INVALID",
                message=f"Rocket/motor construction failed: {detail}",
            )
        )
        return ValidationReport(valid=False, findings=findings)

    rocket = rocket_service.rocket
    motor = rocket.motor
    motor_missing = flight_model.rocket.motor is None or isinstance(
        motor, EmptyMotor
    )

    liftoff_mass = float(rocket.total_mass(0))
    motor_dry_mass = float(getattr(motor, "dry_mass", 0.0))
    propellant_mass = float(getattr(motor, "propellant_initial_mass", 0.0))
    rocket_dry_mass = float(rocket.mass)
    avg_thrust = float(getattr(motor, "average_thrust", 0.0))
    avg_twr = (
        avg_thrust / (liftoff_mass * _GRAVITY_MS2) if liftoff_mass > 0 else 0.0
    )

    raw_static_margin = None
    static_margin = None
    com = None
    cp = None
    t0 = (
        float(flight_model.initial_solution[0])
        if flight_model.initial_solution is not None
        else 0.0
    )
    try:
        sm_val = float(rocket.static_margin(t0))
        if math.isfinite(sm_val):
            raw_static_margin = sm_val
            static_margin = round(sm_val, 3)
        com_val = float(rocket.center_of_mass(t0))
        if math.isfinite(com_val):
            com = round(com_val, 4)
        cp_val = float(rocket.cp_position(0))
        if math.isfinite(cp_val):
            cp = round(cp_val, 4)
    except Exception:
        pass

    static_summary = DesignStaticSummary(
        rocket_dry_mass_kg=round(rocket_dry_mass, 4),
        motor_dry_mass_kg=round(motor_dry_mass, 4),
        propellant_mass_kg=round(propellant_mass, 4),
        liftoff_mass_kg=round(liftoff_mass, 4),
        average_thrust_n=round(avg_thrust, 3),
        average_twr=round(avg_twr, 3),
        initial_static_margin_cal=static_margin,
        center_of_mass_m=com,
        center_of_pressure_m=cp,
    )

    if motor_missing:
        findings.append(
            ValidationFinding(
                severity="error",
                code="MOTOR_MISSING",
                message=(
                    "Rocket has no motor attached. Attach a motor before "
                    "simulating."
                ),
            )
        )
    elif flight_model.initial_solution is None and avg_twr <= 1.0:
        findings.append(
            ValidationFinding(
                severity="error",
                code="TWR_TOO_LOW",
                message=(
                    f"Average thrust-to-weight ratio ({avg_twr:.2f}) <= 1.0; "
                    "rocket cannot lift off."
                ),
                value=round(avg_twr, 3),
                threshold=1.0,
            )
        )
    elif flight_model.initial_solution is None and avg_twr < 5.0:
        findings.append(
            ValidationFinding(
                severity="warning",
                code="TWR_TOO_LOW",
                message=(
                    f"Average thrust-to-weight ratio ({avg_twr:.2f}) is below "
                    "typical 5.0 safe rail-departure guideline."
                ),
                value=round(avg_twr, 3),
                threshold=5.0,
            )
        )

    if raw_static_margin is not None:
        if raw_static_margin < 0.5:
            findings.append(
                ValidationFinding(
                    severity="error",
                    code="STABILITY_MARGIN_LOW",
                    message=(
                        f"Initial static margin ({static_margin:.2f} cal) "
                        "is critically low (< 0.5 cal)."
                    ),
                    value=static_margin,
                    threshold=0.5,
                )
            )
        elif raw_static_margin < 1.0:
            findings.append(
                ValidationFinding(
                    severity="warning",
                    code="STABILITY_MARGIN_LOW",
                    message=(
                        f"Initial static margin ({static_margin:.2f} cal) "
                        "is below recommended 1.0 cal."
                    ),
                    value=static_margin,
                    threshold=1.0,
                )
            )
        elif raw_static_margin > 6.0:
            findings.append(
                ValidationFinding(
                    severity="warning",
                    code="STABILITY_MARGIN_HIGH",
                    message=(
                        f"Initial static margin ({static_margin:.2f} cal) "
                        "is > 6.0 cal (may weathercock strongly in wind)."
                    ),
                    value=static_margin,
                    threshold=6.0,
                )
            )

    if flight_model.rail_length <= 0:
        findings.append(
            ValidationFinding(
                severity="error",
                code="RAIL_LENGTH_INVALID",
                message=(
                    f"Launch rail length ({flight_model.rail_length:.2f} m) "
                    "must be positive (> 0 m)."
                ),
                value=float(flight_model.rail_length),
                threshold=0.0,
            )
        )
    elif (
        flight_model.initial_solution is None
        and flight_model.rail_length < 1.0
    ):
        findings.append(
            ValidationFinding(
                severity="warning",
                code="RAIL_LENGTH_SHORT",
                message=(
                    f"Launch rail length ({flight_model.rail_length:.2f} m) "
                    "is shorter than 1.0 m."
                ),
                value=float(flight_model.rail_length),
                threshold=1.0,
            )
        )

    if (
        flight_model.initial_solution is not None
        and resolved_elevation is not None
    ):
        initial_z = flight_model.initial_solution[3]
        if initial_z < resolved_elevation:
            findings.append(
                ValidationFinding(
                    severity="error",
                    code="INITIAL_ALTITUDE_BELOW_GROUND",
                    message=(
                        f"Initial altitude ({initial_z:.2f} m ASL) is below "
                        "launch site elevation "
                        f"({resolved_elevation:.2f} m ASL)."
                    ),
                    value=float(initial_z),
                    threshold=float(resolved_elevation),
                )
            )

    parachutes = flight_model.rocket.parachutes or []
    if not parachutes and not flight_model.terminate_on_apogee:
        findings.append(
            ValidationFinding(
                severity="warning",
                code="NO_PARACHUTE",
                message=(
                    "No parachutes configured and terminate_on_apogee is "
                    "False; rocket will impact ballistically."
                ),
            )
        )

    for chute in parachutes:
        trig = chute.trigger
        if isinstance(trig, (int, float)) and float(trig) < 0:
            findings.append(
                ValidationFinding(
                    severity="error",
                    code="PARACHUTE_TRIGGER_INVALID",
                    message=(
                        f"Parachute '{chute.name}' has negative trigger "
                        f"altitude ({trig} m)."
                    ),
                    value=float(trig),
                    threshold=0.0,
                )
            )
        elif isinstance(trig, str) and trig != "apogee":
            findings.append(
                ValidationFinding(
                    severity="error",
                    code="PARACHUTE_TRIGGER_INVALID",
                    message=(
                        f"Parachute '{chute.name}' has unsupported trigger "
                        f"'{trig}'."
                    ),
                )
            )

    valid = not any(item.severity == "error" for item in findings)
    return ValidationReport(
        valid=valid,
        findings=findings,
        static_summary=static_summary,
    )
