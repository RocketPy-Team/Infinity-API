"""Tests for FastAPI Cloud readiness, logging, telemetry, and lifespan."""

import importlib
from importlib import metadata
import os
import shlex
import subprocess
import sys
import tomllib
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

from httpx import ASGITransport, AsyncClient
import pytest
import yaml

from src.api import app
from src.mcp.server import build_mcp
from src.repositories.interface import RepositoryInterface
from src.telemetry import configure_telemetry, get_app_version


def test_import_src_does_not_create_app_log(tmp_path):
    repo_root = Path(__file__).resolve().parents[2]
    env = os.environ.copy()
    env.pop("LOG_FILE", None)
    env["PYTHONPATH"] = str(repo_root)
    result = subprocess.run(
        [sys.executable, "-c", "import src"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert not (tmp_path / "app.log").exists()


def test_import_src_honors_log_file_with_root_logging_configured(tmp_path):
    repo_root = Path(__file__).resolve().parents[2]
    log_path = tmp_path / "custom.log"
    env = os.environ.copy()
    env["LOG_FILE"] = str(log_path)
    env["PYTHONPATH"] = str(repo_root)
    script = (
        "import importlib, logging; "
        "logging.basicConfig(level=logging.INFO, force=True); "
        "import src; "
        "importlib.reload(src); "
        "src.logger.info('root-configured-log-check'); "
        "file_handlers = [h for h in src.logger.handlers "
        "if isinstance(h, logging.FileHandler)]; "
        "assert len(file_handlers) == 1, file_handlers"
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert log_path.exists()
    assert "root-configured-log-check" in log_path.read_text(encoding="utf-8")


def test_configure_telemetry_skips_when_dsn_missing(monkeypatch):
    monkeypatch.setattr("src.telemetry._TELEMETRY_CONFIGURED", False)
    with patch("src.telemetry.Secrets.get_secret", return_value=None):
        with patch(
            "src.telemetry.uptrace.configure_opentelemetry"
        ) as mock_cfg:
            assert configure_telemetry(force=True) is False
            mock_cfg.assert_not_called()


def test_configure_telemetry_runs_when_dsn_present(monkeypatch):
    monkeypatch.setattr("src.telemetry._TELEMETRY_CONFIGURED", False)
    values = {
        "UPTRACE_DSN": "https://key@api.uptrace.dev/1",
        "OTEL_SERVICE_NAME": "infinity-api-test",
        "DEPLOYMENT_ENVIRONMENT": "staging",
    }
    with patch(
        "src.telemetry.Secrets.get_secret",
        side_effect=values.get,
    ):
        with patch(
            "src.telemetry.uptrace.configure_opentelemetry"
        ) as mock_cfg:
            assert configure_telemetry(force=True) is True
            mock_cfg.assert_called_once_with(
                dsn="https://key@api.uptrace.dev/1",
                service_name="infinity-api-test",
                service_version=get_app_version(),
                deployment_environment="staging",
            )


@pytest.mark.asyncio
async def test_app_lifespan_closes_repositories_and_serves_routes():
    with patch(
        "src.api.configure_telemetry", return_value=False
    ) as mock_telem:
        with patch.object(
            RepositoryInterface,
            "close_all",
            new_callable=AsyncMock,
        ) as mock_close:
            async with app.router.lifespan_context(app):
                transport = ASGITransport(app=app)
                async with AsyncClient(
                    transport=transport, base_url="http://test"
                ) as client:
                    health = await client.get("/health")
                    assert health.status_code == 200
                    assert health.json() == {"health": "Everything OK!"}

                    root = await client.get("/", follow_redirects=False)
                    assert root.status_code == 307
                    assert root.headers["location"] == "/redoc"

                    docs = await client.get("/docs")
                    assert docs.status_code == 200

                    schema = await client.get("/openapi.json")
                    assert schema.status_code == 200
                    assert schema.json()["info"]["version"] == (
                        get_app_version()
                    )
            mock_telem.assert_called_once()
            mock_close.assert_awaited_once()


@pytest.mark.asyncio
async def test_repository_close_all_closes_async_and_sync_clients():
    mock_instance = MagicMock()
    mock_instance._client = MagicMock()
    mock_instance._client.close = AsyncMock()
    mock_instance._initialized = True
    mock_instance._initialized_event = MagicMock()

    with patch.dict(
        RepositoryInterface._global_instances,
        {RepositoryInterface: mock_instance},
        clear=True,
    ):
        await RepositoryInterface.close_all()

    mock_instance._client.close.assert_awaited_once()
    mock_instance._initialized_event.clear.assert_called_once()
    assert mock_instance._initialized is False


def _assert_release_tag_step(repo_root: Path, step: dict) -> None:
    assert step["env"]["RELEASE_TAG"] == "${{ github.event.release.tag_name }}"
    cmd = shlex.split(step["run"].strip())
    assert cmd[:3] == ["uv", "run", "python"]
    python_cmd = [sys.executable, *cmd[3:]]

    expected_version = tomllib.loads(
        (repo_root / "pyproject.toml").read_text(encoding="utf-8")
    )["project"]["version"]

    for tag, should_pass in (
        (f"v{expected_version}", True),
        (expected_version, True),
        ("v0.0.0", False),
    ):
        env = os.environ.copy()
        env["RELEASE_TAG"] = tag
        result = subprocess.run(
            python_cmd,
            cwd=repo_root,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert (result.returncode == 0) is should_pass, (
            tag,
            result.stdout,
            result.stderr,
        )


def test_deploy_workflow_is_release_gated():
    repo_root = Path(__file__).resolve().parents[2]
    deploy_path = repo_root / ".github" / "workflows" / "deploy.yml"
    workflow = yaml.safe_load(deploy_path.read_text(encoding="utf-8"))

    triggers = workflow.get("on") or workflow.get(True)
    assert isinstance(triggers, dict)
    assert "push" not in triggers
    assert "workflow_dispatch" not in triggers
    assert triggers["release"]["types"] == ["published"]

    expected_gate = (
        "${{ !github.event.release.draft && "
        "!github.event.release.prerelease }}"
    )
    for job_name in ("verify", "deploy"):
        job = workflow["jobs"][job_name]
        assert job["if"] == expected_gate
        checkout = job["steps"][0]
        assert (
            checkout["with"]["ref"] == "${{ github.event.release.tag_name }}"
        )

    verify_steps = workflow["jobs"]["verify"]["steps"]
    tag_steps = [
        step
        for step in verify_steps
        if "RELEASE_TAG" in step.get("env", {})
        and "pyproject.toml" in step.get("run", "")
    ]
    assert len(tag_steps) == 1
    _assert_release_tag_step(repo_root, tag_steps[0])


def test_runtime_dependencies_include_fastapi_cli():
    repo_root = Path(__file__).resolve().parents[2]
    pyproject = tomllib.loads(
        (repo_root / "pyproject.toml").read_text(encoding="utf-8")
    )
    runtime_deps = pyproject["project"]["dependencies"]
    assert any(
        dep.startswith(("fastapi[standard]", "fastapi-cli"))
        for dep in runtime_deps
    ), runtime_deps
    cli_mod = importlib.import_module("fastapi_cli.cli")
    assert hasattr(cli_mod, "main")


def test_get_app_version_reads_pyproject_toml(monkeypatch):
    repo_root = Path(__file__).resolve().parents[2]
    expected = tomllib.loads(
        (repo_root / "pyproject.toml").read_text(encoding="utf-8")
    )["project"]["version"]
    monkeypatch.setattr(
        "src.telemetry.metadata.version",
        MagicMock(return_value="0.0.1-stale"),
    )
    assert get_app_version() == expected
    monkeypatch.setattr(
        "src.telemetry.metadata.version",
        MagicMock(side_effect=metadata.PackageNotFoundError("Infinity-API")),
    )
    assert get_app_version() == expected
    assert build_mcp().version == expected


def test_get_app_version_falls_back_to_metadata_and_default(
    monkeypatch, tmp_path
):
    monkeypatch.setattr(
        "src.telemetry._PYPROJECT_PATH", tmp_path / "missing.toml"
    )
    monkeypatch.setattr(
        "src.telemetry.metadata.version",
        MagicMock(return_value="9.9.9"),
    )
    assert get_app_version() == "9.9.9"
    monkeypatch.setattr(
        "src.telemetry.metadata.version",
        MagicMock(side_effect=metadata.PackageNotFoundError("Infinity-API")),
    )
    assert get_app_version() == "0.0.0"

    bad_utf8 = tmp_path / "invalid.toml"
    bad_utf8.write_bytes(b"\xff\xfe")
    monkeypatch.setattr("src.telemetry._PYPROJECT_PATH", bad_utf8)
    monkeypatch.setattr(
        "src.telemetry.metadata.version",
        MagicMock(return_value="8.8.8"),
    )
    assert get_app_version() == "8.8.8"
    monkeypatch.setattr(
        "src.telemetry.metadata.version",
        MagicMock(side_effect=metadata.PackageNotFoundError("Infinity-API")),
    )
    assert get_app_version() == "0.0.0"
