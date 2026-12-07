from __future__ import annotations

import os

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.openapi.utils import get_openapi
from fastapi.responses import JSONResponse, RedirectResponse

from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.instrumentation.requests import RequestsInstrumentor

from src import logger, parse_error
from src.mcp.server import build_mcp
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
from src.middleware import RocketPyGZipMiddleware
from engine.exceptions import EngineValidationError

rest_app = FastAPI(
    title="Infinity API",
    swagger_ui_parameters={
        "defaultModelsExpandDepth": 0,
        "syntaxHighlight.theme": "obsidian",
    },
)

rest_app.include_router(flight.router)
rest_app.include_router(environment.router)
rest_app.include_router(motor.router)
rest_app.include_router(rocket.router)
rest_app.include_router(simulations.router)
rest_app.include_router(cases.router)
rest_app.include_router(studies.case_router)
rest_app.include_router(studies.router)
rest_app.include_router(environment_tools.router)
rest_app.include_router(motor_tools.router)
rest_app.include_router(rocket_tools.router)
rest_app.include_router(flight_tools.router)
rest_app.include_router(console.router)
rest_app.include_router(health.router)

RequestsInstrumentor().instrument()

# Compress responses above 1KB
rest_app.add_middleware(RocketPyGZipMiddleware, minimum_size=1000)

# Desktop-sidecar CORS: the packaged Tauri app serves its UI from a `tauri://`
# origin and calls this API cross-origin on the loopback port, so it needs CORS.
# Gated on SIDECAR_MODE and OFF by default — the hosted, multi-tenant deployment
# must NOT enable permissive CORS (same single-user localhost caveat as the
# Python console kernel). The Tauri shell sets SIDECAR_MODE=1 when it spawns the
# bundled sidecar.
if os.getenv("SIDECAR_MODE") == "1":
    from fastapi.middleware.cors import CORSMiddleware

    rest_app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )


def custom_openapi():
    if rest_app.openapi_schema:
        return rest_app.openapi_schema
    openapi_schema = get_openapi(
        title="RocketPy Infinity-API",
        version=health.API_VERSION,
        description=(
            "<p style='font-size: 18px;'>RocketPy Infinity-API is a RESTful Open API for RocketPy, a rocket flight simulator.</p>"
            "<br/>"
            "<button style='background-color: #4CAF50; color: white; border: none; padding: 10px 20px; text-align: center; text-decoration: none; display: inline-block; font-size: 16px; margin: 4px 2px; cursor: pointer;'>"
            "<a href='https://api.rocketpy.org/docs' style='color: white; text-decoration: none;'>Swagger UI</a>"
            "</button>"
            "<br/>"
            "<button style='background-color: #008CBA; color: white; border: none; padding: 10px 20px; text-align: center; text-decoration: none; display: inline-block; font-size: 16px; margin: 4px 2px; cursor: pointer;'>"
            "<a href='https://api.rocketpy.org/redoc' style='color: white; text-decoration: none;'>ReDoc</a>"
            "</button>"
            "<p>Create, manage, and simulate rocket flights, environments, rockets, and motors.</p>"
            "<p>Please report any bugs at <a href='https://github.com/RocketPy-Team/infinity-api/issues/new/choose' style='text-decoration: none; color: #008CBA;'>GitHub Issues</a></p>"
        ),
        routes=rest_app.routes,
    )
    openapi_schema["info"]["x-logo"] = {
        "url": "https://raw.githubusercontent.com/RocketPy-Team/RocketPy/master/docs/static/RocketPy_Logo_black.png"
    }
    rest_app.openapi_schema = openapi_schema
    return rest_app.openapi_schema


rest_app.openapi = custom_openapi


# Main
@rest_app.get("/", include_in_schema=False)
async def main_page():
    """Redirect to API docs."""
    return RedirectResponse(url="/redoc")


# Global exception handler
@rest_app.exception_handler(RequestValidationError)
async def validation_exception_handler(
    request: Request, exc: RequestValidationError
):
    exc_str = parse_error(exc)
    logger.error("%s: %s", request, exc_str)
    return JSONResponse(
        content=exc_str, status_code=status.HTTP_422_UNPROCESSABLE_ENTITY
    )


# Engine builders raise EngineValidationError (framework-agnostic) when a spec
# cannot be turned into a valid RocketPy object. Controllers already remap it to
# HTTP 422; this app-level handler is a safety net for any path that reaches the
# engine outside a controller (e.g. direct service calls).
@rest_app.exception_handler(EngineValidationError)
async def engine_validation_exception_handler(
    request: Request, exc: EngineValidationError
):
    logger.info("%s: EngineValidationError: %s", request, exc.detail)
    return JSONResponse(
        content={"detail": exc.detail},
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
    )


# --- MCP server mounted under /mcp -------
mcp_app = build_mcp(rest_app).http_app(path="/")

app = FastAPI(
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
    lifespan=mcp_app.lifespan,
)

app.mount("/mcp", mcp_app)
app.mount("/", rest_app)

FastAPIInstrumentor.instrument_app(app)
