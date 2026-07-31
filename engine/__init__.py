# engine.__init__
"""Shared RocketPy engine package.

This package is the spec -> build -> result core that both the hosted
Infinity-API deployment and the RocketPy GUI desktop sidecar consume
(see ARCHITECTURE.md sec.5). It is deliberately free of any server
concerns: importing ``engine`` (or anything under it) must NOT pull in
FastAPI's application, MongoDB, the MCP bridge, OpenTelemetry, or the
network. It depends only on ``rocketpy`` + ``pydantic`` + the scientific
stack.

Layers:
    engine.models         pydantic specs mirroring RocketPy resources
    engine.services       builders replaying specs into live RocketPy objects
    engine.views          typed result/response models
    engine.serialization  RocketPy encoder + attribute-collection helpers
    engine.exceptions     framework-agnostic engine errors
"""

import logging

logger = logging.getLogger("engine")
if not logger.hasHandlers():
    logger.addHandler(logging.NullHandler())


def parse_error(error):
    """Render an exception as a compact ``"Type: message"`` string."""
    exc_type = type(error).__name__
    exc_obj = f"{error}".replace("\n", " ").replace("   ", " ")
    return f"{exc_type}: {exc_obj}"
