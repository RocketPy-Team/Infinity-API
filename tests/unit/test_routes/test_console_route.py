"""The interactive Python console WebSocket kernel."""

from fastapi.testclient import TestClient

from src import app
from tests.unit.flight_spec import MINIMAL_FLIGHT_SPEC

client = TestClient(app)


def test_console_evaluates_against_live_objects():
    with client.websocket_connect("/console/ws") as ws:
        ws.send_json({"type": "init", "flight": MINIMAL_FLIGHT_SPEC})
        assert ws.receive_json()["type"] == "status"
        assert ws.receive_json()["type"] == "ready"

        # expression -> Out[n] repr, no error
        ws.send_json({"type": "exec", "code": "round(flight.apogee)"})
        r = ws.receive_json()
        assert r["type"] == "result" and r["error"] is None
        assert int(r["repr"]) > 1000  # ~6169 m

        # stdout capture + statement (no expression value)
        ws.send_json({"type": "exec", "code": "print('hi'); x = 2 + 2"})
        r2 = ws.receive_json()
        assert "hi" in r2["stdout"]
        assert r2["repr"] is None

        # namespace persists across execs
        ws.send_json({"type": "exec", "code": "x"})
        assert ws.receive_json()["repr"] == "4"

        # the live objects are all in scope
        ws.send_json({"type": "exec", "code": "type(rocket).__name__"})
        assert ws.receive_json()["repr"] == "'Rocket'"


def test_console_reports_errors():
    with client.websocket_connect("/console/ws") as ws:
        ws.send_json({"type": "init", "flight": MINIMAL_FLIGHT_SPEC})
        ws.receive_json()
        ws.receive_json()
        ws.send_json({"type": "exec", "code": "1 / 0"})
        r = ws.receive_json()
        assert r["error"] and "ZeroDivisionError" in r["error"]
