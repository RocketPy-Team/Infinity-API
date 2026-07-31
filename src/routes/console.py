"""Interactive Python console — a WebSocket "kernel" for the desktop sidecar.

OVERHAUL_PLAN §5.6: the sidecar already *is* a Python process with RocketPy, so
we expose an IPython-style REPL bound to the live simulation objects. On ``init``
the client sends the current flight spec; we build ``env``/``motor``/``rocket``/
``flight`` (plus ``np``) into a per-connection namespace. Each ``exec`` message
is ``eval``'d (for an expression → ``Out[n]``) or ``exec``'d (for statements),
with stdout captured, and the result streamed back.

This is a **localhost, single-user** surface (like Spyder/MATLAB on your own
machine). It runs arbitrary Python by design and MUST NOT be mounted on the
hosted, multi-tenant deployment — only in the desktop sidecar.
"""

import asyncio
import contextlib
import io
import traceback
from typing import Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from opentelemetry import trace

router = APIRouter(tags=["CONSOLE"])
tracer = trace.get_tracer(__name__)


def _build_namespace(spec: dict) -> dict:
    """Build the live RocketPy objects for a flight spec (blocking — runs the
    solve, so call from a worker thread)."""
    import numpy as np

    from engine.models.flight import FlightModel
    from engine.services.flight import FlightService

    model = FlightModel(**spec)
    service = FlightService.from_flight_model(model)
    flight = service.flight
    return {
        "flight": flight,
        "rocket": flight.rocket,
        "motor": flight.rocket.motor,
        "env": flight.env,
        "np": np,
    }


def _run_code(ns: dict, code: str) -> dict[str, Any]:
    """Eval an expression (→ repr) or exec statements; capture stdout/errors."""
    buf = io.StringIO()
    result_repr: str | None = None
    error: str | None = None
    try:
        with contextlib.redirect_stdout(buf):
            try:
                compiled = compile(code, "<console>", "eval")
            except SyntaxError:
                exec(compile(code, "<console>", "exec"), ns)  # noqa: S102
            else:
                value = eval(compiled, ns)  # noqa: S307
                if value is not None:
                    result_repr = repr(value)
    except BaseException:  # noqa: BLE001 - surfaced to the console
        error = traceback.format_exc(limit=4).rstrip()
    return {"stdout": buf.getvalue(), "repr": result_repr, "error": error}


@router.websocket("/console/ws")
async def console_ws(websocket: WebSocket):
    """A per-connection Python REPL bound to the posted flight's live objects."""
    await websocket.accept()
    ns: dict = {}
    count = 0
    try:
        while True:
            msg = await websocket.receive_json()
            kind = msg.get("type")
            if kind == "init":
                await websocket.send_json(
                    {"type": "status", "message": "building live objects…"}
                )
                try:
                    ns = await asyncio.to_thread(
                        _build_namespace, msg["flight"]
                    )
                    await websocket.send_json(
                        {
                            "type": "ready",
                            "message": "env, motor, rocket, flight ready",
                        }
                    )
                except BaseException as exc:  # noqa: BLE001
                    await websocket.send_json(
                        {
                            "type": "error",
                            "error": f"{type(exc).__name__}: {exc}",
                        }
                    )
            elif kind == "exec":
                count += 1
                out = await asyncio.to_thread(_run_code, ns, msg["code"])
                await websocket.send_json(
                    {"type": "result", "count": count, **out}
                )
    except WebSocketDisconnect:
        return
    except Exception:  # pragma: no cover - defensive
        with contextlib.suppress(Exception):
            await websocket.close()
