#!/usr/bin/env bash
# Bring everything that is written from the engine up to date with it: the test fixtures
# (graphs, catalogs, codes), then the builder and chat API types. No server or key is needed.
#
#   npm run regenerate
#
#   ENGINE_DIR    engine checkout         (default the repo root, one level up from this folder)
set -euo pipefail

UI="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export ENGINE_DIR="$(cd "${ENGINE_DIR:-$UI/..}" && pwd)"
OPENAPI_FILE="$(mktemp)"
export OPENAPI_FILE
trap 'rm -f "$OPENAPI_FILE"' EXIT

cd "$ENGINE_DIR"
uv run python "$UI/scripts/build-fixtures.py"
RE_BUILDER__ENABLED=true GOOGLE_API_KEY="${GOOGLE_API_KEY:-no-key-set}" uv run python - > "$OPENAPI_FILE" <<'PY'
import json

from engine.bootstrap import create_engine_api

print(json.dumps(create_engine_api().openapi()))
PY

cd "$UI"
npm run -s gen:api
npm run -s gen:chat-api
npm run -s format:check
