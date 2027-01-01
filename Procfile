# Local processes (honcho start). The builder UI runs from builder-ui/ (npm run dev).
mock-gpucloud: uv run uvicorn mock_gpucloud.app:create_app --factory --host 127.0.0.1 --port 8081
# engine-api runs RE_API_WORKERS uvicorn processes (default 2); each builds its own container,
# pool (RE_DB__POOL_SIZE + RE_DB__MAX_OVERFLOW connections) and graph reloader. Sizing: .env.example.
engine-api: uv run uvicorn engine.bootstrap:create_engine_api --factory --host 127.0.0.1 --port 8080 --no-proxy-headers --workers ${RE_API_WORKERS:-2}
engine-worker: uv run rengine worker
