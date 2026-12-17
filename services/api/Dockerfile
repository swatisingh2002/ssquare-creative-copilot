# syntax=docker/dockerfile:1.7
# Backend image: FastAPI + LangGraph API. Build from the repository root:
#   docker build -f services/api/Dockerfile -t ssquare-copilot-api .
FROM python:3.13-slim AS build
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
# Optional: behind a TLS-intercepting proxy, pass its CA with `--secret id=extra_ca,src=<file>`.
# Nothing is copied into the image; the secret exists only during these RUN steps.
RUN --mount=type=secret,id=extra_ca,required=false,target=/run/secrets/extra_ca \
    if [ -s /run/secrets/extra_ca ]; then export PIP_CERT=/run/secrets/extra_ca; fi; \
    pip install --no-cache-dir uv==0.9.*
WORKDIR /app
COPY pyproject.toml uv.lock ./
COPY services/api/pyproject.toml services/api/pyproject.toml
COPY integrations/ssquare-adapter/pyproject.toml integrations/ssquare-adapter/pyproject.toml
COPY integrations/mcp-server/pyproject.toml integrations/mcp-server/pyproject.toml
# Dependencies first (cached layer), then the source.
RUN --mount=type=secret,id=extra_ca,required=false,target=/run/secrets/extra_ca \
    if [ -s /run/secrets/extra_ca ]; then export SSL_CERT_FILE=/run/secrets/extra_ca; fi; \
    uv sync --frozen --no-dev --package copilot-api --no-install-workspace
COPY services/api services/api
COPY integrations/ssquare-adapter integrations/ssquare-adapter
COPY integrations/mcp-server integrations/mcp-server
RUN --mount=type=secret,id=extra_ca,required=false,target=/run/secrets/extra_ca \
    if [ -s /run/secrets/extra_ca ]; then export SSL_CERT_FILE=/run/secrets/extra_ca; fi; \
    uv sync --frozen --no-dev --package copilot-api

FROM python:3.13-slim
RUN useradd --create-home --uid 10001 app
WORKDIR /app
COPY --from=build --chown=app:app /app /app
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1 APP_ENV=production PORT=8000
USER app
WORKDIR /app/services/api
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=3s --start-period=20s --retries=5 \
  CMD python -c "import os,urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\",\"8000\")}/health', timeout=2)"
# Migrations run before the server starts; they are idempotent and take an advisory lock in Postgres.
CMD ["sh", "-c", "alembic upgrade head && exec copilot-api serve --host 0.0.0.0 --port ${PORT}"]
