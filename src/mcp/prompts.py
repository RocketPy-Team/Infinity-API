"""Reusable MCP prompt templates for RocketPy engineering workflows."""

from __future__ import annotations

from fastmcp import FastMCP


def register_prompts(mcp: FastMCP) -> None:
    """Register workflow prompts on the FastMCP server."""

    @mcp.prompt(
        name="design_rocket_mission",
        description=(
            "Guide an agent through sizing and validating a rocket design "
            "toward a target apogee."
        ),
    )
    def design_rocket_mission(
        target_apogee_m: float,
        payload_mass_kg: float = 1.0,
        motor_kind: str = "SOLID",
    ) -> str:
        return (
            f"Design a RocketPy flight targeting {target_apogee_m:.1f} m "
            f"apogee AGL with a {payload_mass_kg:.2f} kg payload and a "
            f"{motor_kind} motor.\n\n"
            "Follow these steps:\n"
            "1. Read `rocketpy://guide/conventions` to confirm SI units and "
            "coordinate-frame conventions.\n"
            "2. Call `list_presets` and `get_preset` to load the closest "
            "baseline FlightModel.\n"
            "3. Adjust mass, motor, and aerodynamic dimensions for the target "
            "payload.\n"
            "4. Run `validate_flight_design` and resolve any `error` or "
            "`warning` findings (target average TWR >= 5.0 and static margin "
            "between 1.5 and 3.0 calibers).\n"
            "5. Run `simulate_flight_inline` and iterate via "
            "`compare_flight_variants` until apogee AGL is within 5% of "
            f"{target_apogee_m:.1f} m.\n"
            "6. Report final KPIs, margins, and parachute events clearly."
        )

    @mcp.prompt(
        name="analyze_flight_safety",
        description=(
            "Audit stability margins, rail-exit velocity, TWR, and recovery "
            "safety for a saved flight."
        ),
    )
    def analyze_flight_safety(flight_id: str) -> str:
        return (
            f"Perform a flight readiness and safety review for saved flight "
            f"`{flight_id}`:\n\n"
            "1. Call `validate_flight_design(flight_id=...)` to inspect "
            "static margins, TWR, rail length, and parachute triggers.\n"
            "2. Call `simulate_saved_flight(flight_id=..., "
            "include_timeseries=['altitude', 'speed', 'stability_margin', "
            "'dynamic_pressure'])`.\n"
            "3. Check out-of-rail velocity (>= 15 m/s), min/out-of-rail "
            "stability margin (>= 1.0 cal), max dynamic pressure, parachute "
            "deployment timing, impact speed, and landing drift.\n"
            "4. Summarize pass/fail findings with concrete geometry or motor "
            "adjustments for any marginal metrics."
        )

    @mcp.prompt(
        name="optimize_parameter_sweep",
        description=(
            "Run a bounded parametric trade study on a saved flight using "
            "compare_flight_variants."
        ),
    )
    def optimize_parameter_sweep(
        flight_id: str,
        parameter: str,
        goal: str,
    ) -> str:
        return (
            f"Run a trade study on saved flight `{flight_id}` varying "
            f"`{parameter}` to optimize `{goal}`:\n\n"
            "1. Choose up to 5 physically plausible values of "
            f"`{parameter}` around the baseline.\n"
            "2. Call `compare_flight_variants(base_flight_id=..., "
            "variants=...)` with clear variant names.\n"
            "3. Compare `delta_apogee_m`, `delta_max_speed_ms`, "
            "`delta_out_of_rail_velocity_ms`, `delta_drift_distance_m`, and "
            "any stability warnings.\n"
            "4. Present a concise markdown trade table and recommend the best "
            "configuration."
        )
