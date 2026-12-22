"""OpenTelemetry and Uptrace initialization helpers."""

from __future__ import annotations

from importlib import metadata
import logging
from pathlib import Path
import tomllib

import uptrace

from src.secrets import Secrets

logger = logging.getLogger("src")

_FALLBACK_VERSION = "0.0.0"
_PYPROJECT_PATH = Path(__file__).resolve().parents[1] / "pyproject.toml"
_TELEMETRY_CONFIGURED = False


def _read_pyproject_version(pyproject_path: Path | None = None) -> str | None:
    """Read `[project].version` from `pyproject.toml` when available."""
    path = _PYPROJECT_PATH if pyproject_path is None else pyproject_path
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        return None
    project = data.get("project")
    if isinstance(project, dict):
        version = project.get("version")
        if isinstance(version, str) and version.strip():
            return version.strip()
    return None


def get_app_version() -> str:
    """Return the Infinity-API version from pyproject.toml or metadata."""
    version = _read_pyproject_version()
    if version is not None:
        return version
    try:
        return metadata.version("Infinity-API")
    except metadata.PackageNotFoundError:
        return _FALLBACK_VERSION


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
