# src.__init__.py
import logging
import sys

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

# Creates log handlers
file_handler = logging.FileHandler("app.log")
stdout_handler = logging.StreamHandler(sys.stdout)

# Creates log formatter and add it to handlers
formatter = logging.Formatter("%(asctime)s - %(levelname)s - %(message)s")
file_handler.setFormatter(formatter)
stdout_handler.setFormatter(formatter)

if not logger.hasHandlers():
    logger.addHandler(file_handler)
    logger.addHandler(stdout_handler)


def parse_error(error):
    exc_type = type(error).__name__
    exc_obj = f"{error}".replace("\n", " ").replace("   ", " ")
    return f"{exc_type}: {exc_obj}"


def __getattr__(name):
    """Expose ``src.app`` lazily (PEP 562).

    Importing a submodule such as ``src.routes`` (or the engine package)
    must not eagerly build the FastAPI application — that would pull in
    MongoDB, the MCP bridge and OpenTelemetry on every ``import src.*``.
    The app is constructed only when ``src.app`` is actually accessed
    (e.g. ``from src import app`` for uvicorn/gunicorn and the tests).
    """
    if name == "app":
        from src.api import app as _app

        return _app
    raise AttributeError(f"module 'src' has no attribute {name!r}")
