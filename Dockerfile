FROM python:3.12-slim-bookworm

COPY --from=ghcr.io/astral-sh/uv:0.13.15 /uv /uvx /bin/

EXPOSE 3000

WORKDIR /app

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PATH="/app/.venv/bin:$PATH"

COPY pyproject.toml uv.lock .python-version /app/

RUN uv sync --frozen --no-dev --no-install-project

COPY ./src /app/src

CMD ["gunicorn", "-c", "src/settings/gunicorn.py", "-w", "1", "--threads=2", "-k", "src.settings.gunicorn.UvloopUvicornWorker", "src.api:app", "--log-level", "Debug", "-b", "0.0.0.0:3000", "--timeout", "60"]
