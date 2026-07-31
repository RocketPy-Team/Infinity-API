"""End-to-end engine tests: a real 6-DOF flight -> typed summary + curves.

These exercise the full spec -> live-object -> simulate -> typed-result path
against the installed RocketPy (no server, no Mongo). The solve runs once per
module via the ``simulated_flight_service`` fixture.
"""

import pytest

from engine.exceptions import EngineValidationError
from engine.views.summary import (
    AttitudeCurve,
    Curve,
    FlightSummary,
    TrajectoryCurve,
)


def test_flight_summary_scalars(simulated_flight_service):
    summary = simulated_flight_service.get_flight_summary()
    assert isinstance(summary, FlightSummary)
    # A ~6 km apogee for this Cesaroni-class rocket.
    assert summary.apogee is not None and summary.apogee > 1000
    assert summary.max_speed is not None and summary.max_speed > 100
    assert summary.flight_time is not None and summary.flight_time > 0
    assert summary.out_of_rail_velocity is not None
    assert summary.drift is not None and summary.drift >= 0
    # No Any: every populated field is a real number.
    assert isinstance(summary.max_mach_number, float)


def test_flight_summary_event_timeline(simulated_flight_service):
    summary = simulated_flight_service.get_flight_summary()
    kinds = [e.kind for e in summary.events]
    for expected in ("ignition", "out_of_rail", "burnout", "apogee", "impact"):
        assert expected in kinds, f"missing {expected} in {kinds}"
    times = [e.time for e in summary.events]
    assert times == sorted(times), "events must be time-ordered"
    apogee_event = next(e for e in summary.events if e.kind == "apogee")
    assert apogee_event.altitude is not None and apogee_event.altitude > 1000


def test_list_curves_advertises_real_functions(simulated_flight_service):
    listing = simulated_flight_service.list_curves()
    names = {c.name for c in listing.curves}
    assert {"altitude", "speed", "mach_number"} <= names
    assert listing.flight_time is not None


def test_get_curve_is_decimated(simulated_flight_service):
    curve = simulated_flight_service.get_curve("altitude", max_points=100)
    assert isinstance(curve, Curve)
    assert curve.name == "altitude"
    assert curve.n_points <= 100
    assert curve.source_points > 100
    assert curve.decimated is True
    assert len(curve.x) == len(curve.y) == curve.n_points
    # first/last time preserved
    assert curve.x[0] == pytest.approx(0.0, abs=1e-6)


def test_get_curve_unknown_name_raises(simulated_flight_service):
    with pytest.raises(EngineValidationError):
        simulated_flight_service.get_curve("not_a_curve")


def test_trajectory_axes_are_aligned_and_decimated(simulated_flight_service):
    traj = simulated_flight_service.get_trajectory(max_points=150)
    assert isinstance(traj, TrajectoryCurve)
    assert traj.decimated is True
    n = traj.n_points
    assert n <= 150
    assert len(traj.t) == len(traj.x) == len(traj.y) == len(traj.z) == n
    # altitude climbs from ~launch elevation
    assert max(traj.z) > min(traj.z)


def test_attitude_quaternion_is_normalized(simulated_flight_service):
    att = simulated_flight_service.get_attitude(max_points=200)
    assert isinstance(att, AttitudeCurve)
    n = att.n_points
    assert n <= 200
    assert (
        len(att.t)
        == len(att.e0)
        == len(att.e1)
        == len(att.e2)
        == len(att.e3)
        == n
    )
    # a unit quaternion: e0^2 + e1^2 + e2^2 + e3^2 ~= 1 at every frame
    for i in range(n):
        norm = (
            att.e0[i] ** 2 + att.e1[i] ** 2 + att.e2[i] ** 2 + att.e3[i] ** 2
        )
        assert abs(norm - 1.0) < 1e-3
