from __future__ import annotations

from contextlib import AsyncExitStack, asynccontextmanager

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.openapi.utils import get_openapi
from fastapi.responses import JSONResponse, RedirectResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.instrumentation.requests import RequestsInstrumentor

from src import logger, parse_error
from src.mcp.server import build_mcp
from src.repositories.interface import RepositoryInterface
from src.routes import environment, flight, motor, rocket
from src.telemetry import configure_telemetry, get_app_version
from src.utils import RocketPyGZipMiddleware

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

RequestsInstrumentor().instrument()

# Compress responses above 1KB
rest_app.add_middleware(RocketPyGZipMiddleware, minimum_size=1000)


def custom_openapi():
    if rest_app.openapi_schema:
        return rest_app.openapi_schema
    openapi_schema = get_openapi(
        title="RocketPy Infinity-API",
        version=get_app_version(),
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


# Additional routes
@rest_app.get(
    "/health", status_code=status.HTTP_200_OK, include_in_schema=False
)
async def __perform_healthcheck():
    return {"health": "Everything OK!"}


# Global exception handler
@rest_app.exception_handler(RequestValidationError)
async def validation_exception_handler(
    request: Request, exc: RequestValidationError
):
    exc_str = parse_error(exc)
    logger.error("%s: %s", request, exc_str)
    # Answer in FastAPI's standard `{"detail": [{loc, msg, type}]}` shape.
    # `input` and `ctx` are dropped: `ctx` can carry raw exception objects
    # that are not JSON serialisable (the reason this handler originally
    # stringified the whole error), and `input` echoes the request body.
    detail = [
        {
            "loc": list(error.get("loc", ())),
            "msg": error.get("msg", ""),
            "type": error.get("type", ""),
        }
        for error in exc.errors()
    ]
    return JSONResponse(
        content={"detail": detail},
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
    )


# --- MCP server mounted under /mcp -------
mcp_app = build_mcp(rest_app).http_app(path="/", stateless_http=True)


class _McpPathNormalizerMiddleware:
    """Rewrite exact /mcp to /mcp/ so clients work with or without /."""

    def __init__(self, asgi_app: ASGIApp) -> None:
        self.app = asgi_app

    async def __call__(
        self, scope: Scope, receive: Receive, send: Send
    ) -> None:
        if scope["type"] == "http" and scope.get("path") == "/mcp":
            scope = {**scope, "path": "/mcp/"}
        await self.app(scope, receive, send)


@asynccontextmanager
async def _lifespan(fastapi_app: FastAPI):
    configure_telemetry()
    async with AsyncExitStack() as stack:
        await stack.enter_async_context(mcp_app.lifespan(fastapi_app))
        try:
            yield
        finally:
            await RepositoryInterface.close_all()


app = FastAPI(
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
    lifespan=_lifespan,
)

app.add_middleware(_McpPathNormalizerMiddleware)
app.mount("/mcp", mcp_app)
app.mount("/", rest_app)

FastAPIInstrumentor.instrument_app(app)
