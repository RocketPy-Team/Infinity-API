"""OpenTelemetry and Uptrace initialization helpers."""

from __future__ import annotations

from importlib import metadata
import logging

import uptrace

from src.secrets import Secrets

logger = logging.getLogger("src")

_DEFAULT_VERSION = "3.1.0"
_TELEMETRY_CONFIGURED = False


def get_app_version() -> str:
    """Return the installed Infinity-API package version."""
    try:
        return metadata.version("Infinity-API")
    except metadata.PackageNotFoundError:
        return _DEFAULT_VERSION


def configure_telemetry(*, force: bool = False) -> bool:
    """Configure Uptrace OpenTelemetry once when UPTRACE_DSN is available."""
    global _TELEMETRY_CONFIGURED  # pylint: disable=global-statement

    if _TELEMETRY_CONFIGURED and not force:
        return True

    dsn = Secrets.get_secret("UPTRACE_DSN")
    if not dsn:
        logger.info("UPTRACE_DSN not set; skipping Uptrace configuration.")
        return False

    service_name = Secrets.get_secret("OTEL_SERVICE_NAME") or "infinity-api"
    environment = Secrets.get_secret("DEPLOYMENT_ENVIRONMENT") or "production"
    uptrace.configure_opentelemetry(
        dsn=dsn,
        service_name=service_name,
        service_version=get_app_version(),
        deployment_environment=environment,
    )
    _TELEMETRY_CONFIGURED = True
    return True
