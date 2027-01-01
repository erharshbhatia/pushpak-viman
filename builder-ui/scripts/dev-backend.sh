#!/usr/bin/env bash
# Start a throwaway backend for the builder UI: a disposable Postgres container, migrations,
# graphs imported (root graphs activated), the mock support API, engine-api with the builder
# enabled on a loopback port, and the worker that runs scenario checks. Never touches the dev
# database (5432 / 55433).
#
#   scripts/dev-backend.sh          # start (idempotent: reuses a running one)
#   scripts/dev-backend-stop.sh     # stop and remove both
#
# The builder API has no sign-in, so engine-api listens on 127.0.0.1 only.
#
# Configure with environment variables:
#   BUI_GRAPHS    demo | fixtures         (default demo: the repo's graphs/; fixtures: the test
#                                          graphs under tests/fixtures/engine, for `npm run e2e`)
#   BUI_PG_NAME   container name          (default builder-ui-pg)
#   BUI_PG_PORT   Postgres host port      (default 55510)
#   BUI_API_PORT  engine-api port         (default 18110)
#   BUI_MOCK_PORT mock support API port   (default 18111)
#   GOOGLE_API_KEY  a real Gemini key     (optional: without one a placeholder is set, so test
#                                          chats and checks start, and only the steps that ask
#                                          the model fail)
#   BUI_STATE     pid / log directory     (default .backend)
#   ENGINE_DIR    engine checkout         (default the repo root, one level up from this folder)
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
UI="$(cd "$HERE/.." && pwd)"
REPO="$(cd "${ENGINE_DIR:-$UI/..}" && pwd)"
PG_NAME="${BUI_PG_NAME:-builder-ui-pg}"
PG_PORT="${BUI_PG_PORT:-55510}"
API_PORT="${BUI_API_PORT:-18110}"
MOCK_PORT="${BUI_MOCK_PORT:-18111}"
STATE="${BUI_STATE:-$UI/.backend}"
mkdir -p "$STATE"

case "$PG_PORT" in 5432|55433) echo "refusing to use the dev database port $PG_PORT" >&2; exit 2 ;; esac

export RE_DB__URL="postgresql+psycopg://bui:bui@127.0.0.1:${PG_PORT}/bui"
export RE_BUILDER__ENABLED=true
if [ -z "${GOOGLE_API_KEY:-}" ]; then
  export GOOGLE_API_KEY=no-key-set GOOGLE_GEMINI_BASE_URL=http://127.0.0.1:9 # nothing listens: no call leaves
fi
export GPUCLOUD_BASE_URL="http://127.0.0.1:${MOCK_PORT}"
export MOCK_GPUCLOUD_PUBLIC_URL="$GPUCLOUD_BASE_URL"
export MOCK_GPUCLOUD_ENGINE_URL="http://127.0.0.1:${API_PORT}"
export RE_SECRET_INSTANCE_OPERATION="${RE_SECRET_INSTANCE_OPERATION:-dev-instance-operation-secret}"
export RE_BUILDER__SCENARIO_CHECKER="${RE_BUILDER__SCENARIO_CHECKER:-simulator.checker:create}"
export RE_BUILDER__PREVIEW_WORLDS="${RE_BUILDER__PREVIEW_WORLDS:-simulator.preview:create}"
export RE_TOOLS__CONNECTORS="${RE_TOOLS__CONNECTORS:-[\"connectors_gpucloud.connector:from_settings\"]}"

case "${BUI_GRAPHS:-demo}" in
  demo)
    GRAPHS="graphs/"
    export RE_TOOLS__EXTENSION_HOOKS="${RE_TOOLS__EXTENSION_HOOKS:-[\"connectors_gpucloud.extension:install\"]}" ;;
  fixtures)
    FIXTURES="$UI/tests/fixtures/engine"
    GRAPHS="$FIXTURES/graphs"
    export PYTHONPATH="$FIXTURES${PYTHONPATH:+:$PYTHONPATH}"
    export RE_TOOLS__EXTENSION_HOOKS='["connectors_gpucloud.extension:install","fixture_connector:install"]'
    export RE_EVENTS__SOURCES_FILE="$FIXTURES/event_sources.yaml"
    export RE_BUILDER__TEAMS_FILE="$FIXTURES/teams.yaml" ;;
  *) echo "BUI_GRAPHS must be demo or fixtures" >&2; exit 2 ;;
esac

if ! docker ps --format '{{.Names}}' | grep -qx "$PG_NAME"; then
  echo "starting Postgres container $PG_NAME on 127.0.0.1:$PG_PORT"
  docker run -d --rm --name "$PG_NAME" -e POSTGRES_PASSWORD=bui -e POSTGRES_USER=bui -e POSTGRES_DB=bui \
    -p "127.0.0.1:${PG_PORT}:5432" postgres:16-alpine >/dev/null
fi

# Over TCP: while the image sets itself up, its temporary server answers on the socket only.
for _ in $(seq 1 60); do
  docker exec "$PG_NAME" pg_isready -h 127.0.0.1 -U bui -d bui >/dev/null 2>&1 && break
  sleep 1
done
docker exec "$PG_NAME" pg_isready -h 127.0.0.1 -U bui -d bui >/dev/null

cd "$REPO"
uv run alembic upgrade head
uv run rengine graph import "$GRAPHS" --activate

if ! { [ -f "$STATE/mock.pid" ] && kill -0 "$(cat "$STATE/mock.pid")" 2>/dev/null; }; then
  nohup uv run uvicorn mock_gpucloud.app:create_app --factory \
    --host 127.0.0.1 --port "$MOCK_PORT" > "$STATE/mock.log" 2>&1 &
  echo $! > "$STATE/mock.pid"
fi

if [ -f "$STATE/api.pid" ] && kill -0 "$(cat "$STATE/api.pid")" 2>/dev/null; then
  echo "engine-api already running (pid $(cat "$STATE/api.pid"))"
else
  nohup uv run uvicorn engine.bootstrap:create_engine_api --factory \
    --host 127.0.0.1 --port "$API_PORT" --no-proxy-headers > "$STATE/api.log" 2>&1 &
  echo $! > "$STATE/api.pid"
fi

if ! { [ -f "$STATE/worker.pid" ] && kill -0 "$(cat "$STATE/worker.pid")" 2>/dev/null; }; then
  nohup uv run rengine worker > "$STATE/worker.log" 2>&1 &
  echo $! > "$STATE/worker.pid"
fi

for _ in $(seq 1 60); do
  curl -fsS "http://127.0.0.1:${API_PORT}/v1/builder/graphs" >/dev/null 2>&1 && break
  sleep 1
done
curl -fsS "http://127.0.0.1:${API_PORT}/v1/builder/graphs" >/dev/null || {
  echo "engine-api did not come up; see $STATE/api.log" >&2; exit 1; }

echo "builder API ready: http://127.0.0.1:${API_PORT}/v1/builder"
echo "run the UI with: VITE_ENGINE_API=http://127.0.0.1:${API_PORT} npm run dev"
