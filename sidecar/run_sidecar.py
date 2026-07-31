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
    from fastapi import FastAPI
    from fastapi.middleware.cors import CORSMiddleware

    from src.routes import (
        console,
        environment,
        flight,
        motor,
        rocket,
        simulations,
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
        console.router,
    ):
        app.include_router(router)

    @app.get("/health", include_in_schema=False)
    async def health():
        return {"health": "ok"}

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
