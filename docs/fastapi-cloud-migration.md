# Migrating Infinity-API from AWS App Runner to FastAPI Cloud

This runbook documents the code readiness changes and the operator steps to cut `api.rocketpy.org` over from AWS App Runner to FastAPI Cloud (`fastapicloud.com`).

## 1. Prerequisites

- Local tooling: [`uv`](https://docs.astral.sh/uv/getting-started/installation/) and GitHub CLI (`gh`).
- Sync dependencies locally:
  ```bash
  uv sync
  ```
- FastAPI Cloud account/team access for RocketPy.
- Access to:
  - MongoDB Atlas project (to verify Network Access rules).
  - Uptrace (for `UPTRACE_DSN`, if telemetry is enabled).
  - DNS provider / Cloudflare for `rocketpy.org`.
  - AWS Console / CLI (for App Runner rollback & eventual teardown).

## 2. Authenticate & Create the FastAPI Cloud App

1. Log in to FastAPI Cloud:
   ```bash
   uv run fastapi cloud login
   ```
2. Run a preview deployment from a clean checkout of `master` (or your target branch):
   ```bash
   uv run fastapi deploy
   ```
   `pyproject.toml` declares:
   ```toml
   [tool.fastapi]
   entrypoint = "src.api:app"
   ```
   and `.fastapicloudignore` excludes tests, docs, Docker assets, and local caches.
   The CLI prints the generated `https://<app>.fastapicloud.dev` URL and app ID.

## 3. Configure Environment Variables & Secrets

In the FastAPI Cloud dashboard (**App -> Details -> Environment Variables**, or via `uv run fastapi cloud env`), configure:

| Variable | Secret? | Required? | Notes |
| --- | --- | --- | --- |
| `MONGODB_CONNECTION_STRING` | Yes | Yes | MongoDB Atlas SRV URI used by `RepositoryInterface` |
| `UPTRACE_DSN` | Yes | Optional | Enables OpenTelemetry export in app lifespan; safely skipped if unset |
| `DEPLOYMENT_ENVIRONMENT` | No | Optional | Defaults to `production` |
| `OTEL_SERVICE_NAME` | No | Optional | Defaults to `infinity-api` |

> **MongoDB Atlas Network Access**: Confirm your Atlas cluster allows connections from FastAPI Cloud egress (e.g., `0.0.0.0/0` with strong SCRAM/TLS credentials unless FastAPI Cloud static egress IPs are configured on your plan).

## 4. Wire GitHub Actions Secrets for Continuous Deployment

`.github/workflows/deploy.yml` is strictly release-gated: it runs only when a non-draft, non-prerelease GitHub Release is published (`release: types: [published]`), checking out `github.event.release.tag_name`, running Ruff and unit tests, and deploying that release tag to FastAPI Cloud. Cutting a release (e.g., `v3.2.0`) from `master` triggers the production deploy.

Provision `FASTAPI_CLOUD_TOKEN` and `FASTAPI_CLOUD_APP_ID` under **GitHub Settings -> Secrets and variables -> Actions** (or via `uv run fastapi cloud setup-ci` / `gh secret set` without overwriting `deploy.yml`), and verify with `gh secret list -R RocketPy-Team/Infinity-API`.

## 5. Preview Smoke Tests

Before touching DNS, test the `.fastapicloud.dev` URL:

1. Health check:
   ```bash
   curl -fsS https://<app>.fastapicloud.dev/health
   # Expected: {"health":"Everything OK!"}
   ```
2. OpenAPI & docs:
   - `GET https://<app>.fastapicloud.dev/docs` (200)
   - `GET https://<app>.fastapicloud.dev/redoc` (200)
   - `GET https://<app>.fastapicloud.dev/openapi.json` (200)
3. End-to-end simulation round-trip (POST -> GET simulate -> DELETE against MongoDB Atlas) and MCP probe at `https://<app>.fastapicloud.dev/mcp`.
4. Stream live logs:
   ```bash
   uv run fastapi cloud logs
   ```

## 6. DNS Cutover (`api.rocketpy.org`)

1. Lower the DNS TTL on `api.rocketpy.org` to `60` seconds ahead of the cutover window.
2. In FastAPI Cloud (**App -> Domains -> Add Custom Domain**), register `api.rocketpy.org` and inspect the required `CNAME` / `TXT` verification records.
3. Update DNS at your provider:
   - **If using Cloudflare**: set the `api.rocketpy.org` record to **DNS only (gray cloud)** until FastAPI Cloud finishes automated TLS certificate issuance and verification.
4. Confirm HTTPS + healthcheck on the custom domain:
   ```bash
   curl -fsS https://api.rocketpy.org/health
   ```
5. Check Jarvis (`https://app.rocketpy.org` / `https://app-stag.rocketpy.org`), which calls `https://api.rocketpy.org`, and verify a simulation succeeds in Jarvis.

## 7. Rollback Plan

Keep the AWS App Runner service at minimum running capacity for **48–72 hours** post-cutover while monitoring FastAPI Cloud logs, error rates, and Uptrace traces (do not pause it during the rollback window, since pausing reduces compute capacity to zero).

If an issue occurs right after DNS cutover:

1. Ensure the AWS App Runner service is `Running` (if paused, resume it, wait until its status reaches `Running`, and validate `/health` against the App Runner domain before shifting traffic).
2. Repoint `api.rocketpy.org` DNS back to the AWS App Runner service domain (with 60s TTL, propagation takes ~1–2 minutes).

## 8. AWS App Runner Teardown Checklist

Once `api.rocketpy.org` has run cleanly on FastAPI Cloud for 48–72 hours:

- [ ] Confirm zero traffic hitting App Runner metrics in AWS CloudWatch.
- [ ] Export any remaining App Runner configuration/env reference if needed.
- [ ] Pause and then delete the App Runner service.
- [ ] Remove any unused ECR repositories / IAM App Runner access roles if no longer referenced.
