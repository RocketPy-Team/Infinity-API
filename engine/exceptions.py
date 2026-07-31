"""Framework-agnostic engine exceptions.

The builder services (``engine.services.*``) turn declarative specs into
live RocketPy objects. When a spec cannot be built into a valid object they
raise :class:`EngineValidationError` — a plain exception carrying a
human-readable ``detail``. The server layer maps it to an HTTP 422 (see
``src.controllers.interface`` and the app-level handler in ``src.api``), but
the engine itself never imports FastAPI, so it stays reusable outside a web
server (desktop sidecar, notebooks, tests).
"""

from __future__ import annotations


class EngineError(Exception):
    """Base class for all engine-raised errors."""


class EngineValidationError(EngineError):
    """A spec was structurally valid but could not build a RocketPy object.

    Carries a human-facing ``detail`` message. The server maps this to
    HTTP 422 (Unprocessable Entity).
    """

    def __init__(self, detail: str):
        self.detail = detail
        super().__init__(detail)
