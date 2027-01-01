"""The builder API's local-only rule in `engine-api` (security-sensitive):
off by default (404), refused at startup on a non-loopback bind host, a warning when on, no
CORS unless configured for it, and documented in the OpenAPI schema."""

import re
from collections.abc import AsyncIterator

import httpx
import pytest
from fastapi import FastAPI
from structlog.testing import capture_logs

from engine.application.builder.importing import plan_import
from engine.bootstrap import (
    BuilderNotLocal,
    Container,
    build_container,
    build_engine_api,
    build_graph_importer,
    build_graph_validation_env,
    create_engine_api,
    require_local_builder,
)
from engine.domain.clock import FrozenClock
from engine.domain.ids import UuidV7Generator
from engine.entrypoints.api.local_only import is_loopback
from engine.settings import BuilderSettings, Settings, ToolSettings, WebSettings
from tests.builder.api.conftest import BASE, CLIENT_HEADERS, PREFIX
from tests.builder.checks.conftest import ScriptedChecker
from tests.conftest import DEMO_GRAPHS, make_settings
from tests.reserve.extension import HOOK, install

PAGE_ORIGIN = "http://127.0.0.1:8080"
CANVAS_ORIGIN = "http://127.0.0.1:5173"


def _settings(**builder: object) -> Settings:
    base = make_settings()
    return base.model_copy(
        update={
            "builder": BuilderSettings.model_validate(builder),
            "tools": ToolSettings(extension_hooks=[HOOK]),
            "web": WebSettings(static_dir=None, cors_origins=[PAGE_ORIGIN]),
        }
    )


def _container(settings: Settings, clock: FrozenClock, ids: UuidV7Generator) -> Container:
    return build_container(
        settings, clock=clock, ids=ids, persistence="memory", configure_logs=False
    )


@pytest.fixture
async def seeded(
    frozen_clock: FrozenClock, seeded_ids: UuidV7Generator
) -> AsyncIterator[Container]:
    """`graphs/` imported and activated (engine-api needs the special graphs to start)."""
    container = _container(_settings(enabled=True), frozen_clock, seeded_ids)
    plan = plan_import(DEMO_GRAPHS, build_graph_validation_env(extension_hooks=[install]))
    result = await build_graph_importer(container).apply(plan, actor="test", activate=True)
    assert result.ok
    try:
        yield container
    finally:
        await container.aclose()


def test_loopback_hosts() -> None:
    assert all(
        is_loopback(host)
        for host in (
            "127.0.0.1",
            "127.9.9.9",
            "::1",
            "[::1]",
            "localhost",
            "LOCALHOST",
            "::ffff:127.0.0.1",
        )
    )
    assert not any(
        is_loopback(host)
        for host in (
            "0.0.0.0",
            "::",
            "10.0.0.5",
            "192.168.1.2",
            "example.com",
            "",
            None,
            "::ffff:10.0.0.1",
            "testclient",
        )
    )


async def test_the_builder_api_is_absent_by_default(
    frozen_clock: FrozenClock, seeded_ids: UuidV7Generator
) -> None:
    container = _container(_settings(), frozen_clock, seeded_ids)
    app = build_engine_api(container)
    try:
        async with _client(app) as client:
            catalog = await client.get(f"{PREFIX}/catalog/node-types")
            draft = await client.post(f"{PREFIX}/drafts", json={"graph_id": "x", "kind": "ROOT"})
            schema = (await client.get("/openapi.json")).json()
    finally:
        await container.aclose()

    assert catalog.status_code == 404
    assert draft.status_code == 404
    assert not [path for path in schema["paths"] if path.startswith(PREFIX)]


@pytest.mark.parametrize("host", ["0.0.0.0", "::", "10.0.0.5", "engine.example.com"])
def test_startup_refuses_the_builder_on_a_non_loopback_host(
    host: str, frozen_clock: FrozenClock, seeded_ids: UuidV7Generator
) -> None:
    settings = _settings(enabled=True, bind_host=host)
    container = _container(settings, frozen_clock, seeded_ids)

    with pytest.raises(BuilderNotLocal, match="not a loopback address"):
        build_engine_api(container)
    with pytest.raises(BuilderNotLocal):
        require_local_builder(settings)
    require_local_builder(_settings(enabled=False, bind_host=host))  # off: any host is fine


def test_the_uvicorn_factory_refuses_before_building_anything(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("RE_BUILDER__ENABLED", "true")
    monkeypatch.setenv("RE_BUILDER__BIND_HOST", "0.0.0.0")
    monkeypatch.setenv("RE_DB__URL", "postgresql+psycopg://nobody:x@127.0.0.1:1/none")

    with pytest.raises(BuilderNotLocal, match=re.escape("RE_BUILDER__BIND_HOST='0.0.0.0'")):
        create_engine_api()


async def test_enabled_on_loopback_it_serves_warns_and_documents_itself(
    seeded: Container,
) -> None:
    with capture_logs() as logs:
        app = build_engine_api(seeded, checker=ScriptedChecker())

    async with app.router.lifespan_context(app), _client(app) as client:
        catalog = await client.get(f"{PREFIX}/catalog/node-types")
        graphs = await client.get(f"{PREFIX}/graphs")
        connections = await client.get(f"{PREFIX}/connections")
        schema = (await client.get("/openapi.json")).json()

    [enabled] = [entry for entry in logs if entry["event"] == "builder.api.enabled"]
    assert enabled["log_level"] == "warning"
    assert (enabled["bind_host"], enabled["auth"]) == ("127.0.0.1", "none")
    assert enabled["scenario_checks"] is True
    assert catalog.status_code == 200
    assert len(catalog.json()) == 18
    assert "renew_reservation" in {g["graph_id"] for g in graphs.json()}
    # The tool gateway's own connectors (the built-in one is always there).
    assert "engine" in {c["id"] for c in connections.json()["connectors"]}
    builder_paths = {p: ops for p, ops in schema["paths"].items() if p.startswith(PREFIX)}
    assert len(builder_paths) == 55
    assert sum(len(ops) for ops in builder_paths.values()) == 64
    assert enabled["previews"] is False
    for operations in builder_paths.values():
        for operation in operations.values():
            assert operation["tags"] == ["builder"]
            assert operation["summary"]


async def test_no_cors_for_the_builder_unless_configured(
    frozen_clock: FrozenClock, seeded_ids: UuidV7Generator
) -> None:
    closed = _container(_settings(enabled=True), frozen_clock, seeded_ids)
    opened = _container(
        _settings(enabled=True, cors_origins=[CANVAS_ORIGIN]), frozen_clock, seeded_ids
    )
    try:
        async with _client(build_engine_api(closed)) as client:
            page_to_chat = await _preflight(client, "/v1/chat/turns", PAGE_ORIGIN, "POST")
            page_to_builder = await _preflight(client, f"{PREFIX}/drafts", PAGE_ORIGIN, "POST")
        async with _client(build_engine_api(opened)) as client:
            canvas = await _preflight(client, f"{PREFIX}/drafts/x", CANVAS_ORIGIN, "PUT")
            page = await _preflight(client, f"{PREFIX}/drafts/x", PAGE_ORIGIN, "PUT")
    finally:
        await closed.aclose()
        await opened.aclose()

    assert page_to_chat.headers.get("access-control-allow-origin") == PAGE_ORIGIN
    assert "access-control-allow-origin" not in page_to_builder.headers
    assert canvas.headers.get("access-control-allow-origin") == CANVAS_ORIGIN
    assert "PUT" in canvas.headers["access-control-allow-methods"]
    assert "if-match" in canvas.headers["access-control-allow-headers"].lower()
    assert "x-builder-client" in canvas.headers["access-control-allow-headers"].lower()
    assert "access-control-allow-origin" not in page.headers


async def test_settings_shape_the_local_only_rule(
    frozen_clock: FrozenClock, seeded_ids: UuidV7Generator
) -> None:
    settings = _settings(
        enabled=True,
        allowed_hosts=["builder.localhost"],
        cors_origins=[CANVAS_ORIGIN],
        max_body_bytes=4096,
    )
    container = _container(settings, frozen_clock, seeded_ids)
    try:
        async with _client(build_engine_api(container)) as client:
            extra_host = await client.get(
                f"{PREFIX}/catalog/enums", headers={"Host": "builder.localhost:8080"}
            )
            rebound = await client.get(f"{PREFIX}/catalog/enums", headers={"Host": "evil.example"})
            canvas = await client.post(
                f"{PREFIX}/validate/scenarios",
                json={"scenarios": []},
                headers={"Origin": CANVAS_ORIGIN, "Sec-Fetch-Site": "cross-site"},
            )
            page = await client.post(
                f"{PREFIX}/validate/scenarios",
                json={"scenarios": []},
                headers={"Origin": "http://localhost:3000", "Sec-Fetch-Site": "same-site"},
            )
            too_big = await client.post(
                f"{PREFIX}/validate", json={"document": {"junk": "x" * 5000}}
            )
    finally:
        await container.aclose()

    assert extra_host.status_code == 200
    assert (rebound.status_code, rebound.json()["code"]) == (403, "NOT_LOCAL")
    assert canvas.status_code == 422  # past the guard: no checker configured, REFUSED
    assert (page.status_code, page.json()["code"]) == (403, "CROSS_SITE")
    assert (too_big.status_code, too_big.json()["code"]) == (413, "TOO_LARGE")


async def test_the_trusted_proxy_setting_reaches_the_rule(
    frozen_clock: FrozenClock, seeded_ids: UuidV7Generator
) -> None:
    """Trusted-proxy sign-in wired end to end: `RE_BUILDER__TRUSTED_PROXY*` from settings to the guard."""
    settings = _settings(
        enabled=True,
        bind_host="10.237.41.20",
        trusted_proxy="10.237.41.10",
        trusted_proxy_clients=["10.237.41.1"],
    )
    container = _container(settings, frozen_clock, seeded_ids)
    browser = {"Host": "127.0.0.1:8088", "X-Builder-Peer": "10.237.41.1"}
    try:
        with capture_logs() as logs:
            app = build_engine_api(container)
        responses = []
        for peer in ("10.237.41.10", "10.237.41.11"):
            transport = httpx.ASGITransport(app=app, client=(peer, 40000))
            async with httpx.AsyncClient(
                transport=transport, base_url="http://10.237.41.20:8080"
            ) as client:
                responses.append(await client.get(f"{PREFIX}/catalog/enums", headers=browser))
    finally:
        await container.aclose()

    proxied, spoofed = responses
    assert proxied.status_code == 200
    assert (spoofed.status_code, spoofed.json()["code"]) == (403, "NOT_LOCAL")
    enabled = next(e for e in logs if e["event"] == "builder.api.enabled")
    assert enabled["trusted_proxy"] == "10.237.41.10/32"
    assert enabled["trusted_proxy_clients"] == ["10.237.41.1"]


def _client(app: FastAPI) -> httpx.AsyncClient:
    transport = httpx.ASGITransport(app=app)
    return httpx.AsyncClient(transport=transport, base_url=BASE, headers=CLIENT_HEADERS)


async def _preflight(
    client: httpx.AsyncClient, path: str, origin: str, method: str
) -> httpx.Response:
    return await client.options(
        path,
        headers={
            "Origin": origin,
            "Access-Control-Request-Method": method,
            "Access-Control-Request-Headers": "content-type,if-match,x-builder-client",
        },
    )
