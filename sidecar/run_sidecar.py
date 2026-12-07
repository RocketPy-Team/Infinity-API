"""Desktop-sidecar entrypoint for RocketPy Studio (the PyInstaller target).

The packaged desktop app spawns this process and talks to it on the loopback
interface. It assembles a lean, MCP-free FastAPI app with just the **stateless**
routes the GUI uses (simulations, monte-carlo, rockets/motors drawing-geometry,
flight decompose, the Python console), enables permissive localhost CORS (the
UI calls it cross-origin from a ``tauri://`` origin), and never touches MongoDB.

Run directly for a dev sidecar::

    python -m sidecar.run_sidecar            # or: python sidecar/run_sidecar.py

or freeze it with PyInstaller (see sidecar/rocketpy-sidecar.spec) into the
single binary Tauri bundles as an external sidecar.

SECURITY: this exposes an arbitrary-Python console kernel and permissive CORS.
It is a single-user localhost sidecar ONLY and must never be exposed on a
network or mounted on the hosted, multi-tenant deployment.
"""

from __future__ import annotations

import os


def build_sidecar_app():
    """Assemble the stateless sidecar app (no MCP mount, no Mongo)."""
    from fastapi import FastAPI, Request, status
    from fastapi.middleware.cors import CORSMiddleware
    from fastapi.responses import JSONResponse

    from engine.exceptions import EngineValidationError
    from src.routes import (
        cases,
        console,
        environment,
        environment_tools,
        flight,
        flight_tools,
        health,
        motor,
        motor_tools,
        rocket,
        rocket_tools,
        simulations,
        studies,
    )

    app = FastAPI(
        title="RocketPy Studio sidecar",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )
    for router in (
        flight.router,
        environment.router,
        motor.router,
        rocket.router,
        simulations.router,
        cases.router,
        # Monte Carlo studies of a case: the catalogue's router first, as
        # in src/api.py.
        studies.case_router,
        studies.router,
        environment_tools.router,
        motor_tools.router,
        rocket_tools.router,
        flight_tools.router,
        console.router,
        health.router,
    ):
        app.include_router(router)

    # Same EngineValidationError -> 422 mapping the hosted rest_app has
    # (src/api.py): the stateless routes raise it directly, and on a bare
    # FastAPI it would surface as a 500.
    @app.exception_handler(EngineValidationError)
    async def _engine_validation_handler(
        request: Request, exc: EngineValidationError
    ):
        return JSONResponse(
            content={"detail": exc.detail},
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        )

    return app


def main() -> None:
    # The stateless routes never call Mongo, but importing the controller layer
    # expects the env var to exist; a dummy value keeps construction happy.
    os.environ.setdefault("SIDECAR_MODE", "1")
    os.environ.setdefault(
        "MONGODB_CONNECTION_STRING", "mongodb://localhost:27017/unused"
    )

    import uvicorn

    host = os.getenv("SIDECAR_HOST", "127.0.0.1")
    port = int(os.getenv("SIDECAR_PORT", "3000"))
    uvicorn.run(build_sidecar_app(), host=host, port=port, log_level="warning")


if __name__ == "__main__":
    main()
