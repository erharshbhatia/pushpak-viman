# syntax=docker/dockerfile:1.7
# One Python image for the docker compose stack (migrate, engine-api, worker, mock-gpucloud): the
# uv workspace (engine, connectors, simulator, mock GPU cloud API) with its locked runtime
# dependencies, no dev tools, no secrets (they arrive at run time through compose's env_file).

FROM ghcr.io/astral-sh/uv:0.9.27 AS uv

# --- build: resolve the locked environment into /app/.venv ------------------------------------
FROM python:3.12-slim AS build
COPY --from=uv /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/app/.venv
WORKDIR /app

# Dependencies first: this layer changes only with uv.lock or a member's pyproject.
COPY pyproject.toml uv.lock ./
COPY engine/pyproject.toml engine/
COPY connectors/builtin/pyproject.toml connectors/builtin/
COPY connectors/gpucloud/pyproject.toml connectors/gpucloud/
COPY mocks/gpucloud_api/pyproject.toml mocks/gpucloud_api/
COPY simulator/pyproject.toml simulator/
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --no-install-workspace

# Then the workspace members, installed into the same environment, not editable: the runtime
# image needs neither their sources' build backend nor uv.
COPY engine/src engine/src
COPY connectors/builtin/src connectors/builtin/src
COPY connectors/gpucloud/src connectors/gpucloud/src
COPY mocks/gpucloud_api/src mocks/gpucloud_api/src
COPY simulator/src simulator/src
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --no-editable

# --- runtime ---------------------------------------------------------------------------------
FROM python:3.12-slim AS runtime
ENV PATH=/app/.venv/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1
RUN groupadd --system engine && useradd --system --gid engine --home-dir /app engine
WORKDIR /app
COPY --from=build /app/.venv /app/.venv
# What the processes read from the working directory: Alembic's config and migrations
# (alembic.ini points into engine/src), the conversation, safety and event-source config, the
# graphs `migrate` seeds, and the web chat demo page.
COPY alembic.ini ./
COPY engine/src/engine/persistence/migrations engine/src/engine/persistence/migrations
COPY config config
COPY graphs graphs
COPY playground/web playground/web
COPY --chmod=755 docker/migrate.sh /usr/local/bin/re-migrate
USER engine
CMD ["rengine", "--help"]
