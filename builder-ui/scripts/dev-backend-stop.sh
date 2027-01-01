#!/usr/bin/env bash
# Stop what dev-backend.sh started (same environment variables).
set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PG_NAME="${BUI_PG_NAME:-builder-ui-pg}"
STATE="${BUI_STATE:-$HERE/../.backend}"

for name in worker api mock; do
  [ -f "$STATE/$name.pid" ] || continue
  pid="$(cat "$STATE/$name.pid")"
  # uv runs the program as a child: stop the children first, then uv itself.
  pkill -TERM -P "$pid" 2>/dev/null || true
  kill -TERM "$pid" 2>/dev/null || true
  rm -f "$STATE/$name.pid"
  echo "$name stopped"
done
if docker ps --format '{{.Names}}' | grep -qx "$PG_NAME"; then
  docker stop "$PG_NAME" >/dev/null && echo "Postgres container $PG_NAME stopped"
fi
