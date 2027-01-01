"""The builder API's local-only rule against a hostile browser page and a hostile request
(security-sensitive): DNS rebinding (`Host`), cross-site request forgery
(`Origin`, `Sec-Fetch-Site`, `X-Builder-Client`, JSON bodies), forwarding headers and tunnels,
parser blowups (deep expressions and templates), body size, and problem-JSON for unknown
paths, methods and failures. One test runs a real uvicorn server on a loopback port."""

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
import uvicorn
from pydantic import ValidationError

from engine.entrypoints.api.app import create_api_app
from engine.entrypoints.api.builder import LocalOnlyPolicy, create_builder_router
from engine.entrypoints.api.local_only import (
    host_header_name,
    is_loopback_ip,
    is_loopback_origin,
)
from engine.settings import BuilderSettings
from tests.builder.api.conftest import (
    BASE,
    CLIENT_HEADERS,
    PREFIX,
    SCENARIOS,
    BuilderApi,
    assert_problem,
)
from tests.builder.conftest import until

EVIL = "https://evil.example"
CANVAS = "http://localhost:5173"
RETIRE = f"{PREFIX}/graphs/toy_rating/versions/1/retire"
FORM = {"Content-Type": "application/x-www-form-urlencoded"}
TEXT = {"Content-Type": "text/plain"}


def _client(api: BuilderApi, policy: LocalOnlyPolicy | None = None, **transport: Any) -> Any:
    app = create_api_app([create_builder_router(api.services, policy)])
    base_url = transport.pop("base_url", BASE)
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app, **transport), base_url=base_url)


async def _rating_status(api: BuilderApi) -> str:
    version = await api.client.get(f"{PREFIX}/graphs/toy_rating/versions/1")
    return str(version.json()["status"])


# --- helpers of the rule -------------------------------------------------------------------------


def test_host_headers_origins_and_peer_addresses() -> None:
    assert [
        host_header_name(v)
        for v in ("127.0.0.1:8080", "LOCALHOST", "[::1]:8080", "[::1]", "a.example:1")
    ] == ["127.0.0.1", "localhost", "::1", "::1", "a.example"]
    assert all(
        is_loopback_origin(o)
        for o in ("http://127.0.0.1:5173", "https://localhost", "http://[::1]:8080")
    )
    assert not any(
        is_loopback_origin(o)
        for o in ("null", "*", EVIL, "http://localhost.evil.example", "http://127.0.0.1/x", "")
    )
    assert all(is_loopback_ip(h) for h in ("127.0.0.1", "::1", "[::1]"))
    assert not any(is_loopback_ip(h) for h in ("localhost", "10.0.0.1", "testclient", None))


def test_settings_refuse_wildcard_null_and_foreign_origins_and_hosts() -> None:
    for origin in ("*", "null", EVIL, "http://127.0.0.1:5173/", "http://192.168.1.2:5173"):
        with pytest.raises(ValidationError, match="not a loopback origin"):
            BuilderSettings(cors_origins=[origin])
    for host in ("evil.example", "0.0.0.0", "10.0.0.1"):
        with pytest.raises(ValidationError, match="not a loopback name"):
            BuilderSettings(allowed_hosts=[host])
    settings = BuilderSettings(
        cors_origins=["http://127.0.0.1:5173", CANVAS, "https://[::1]:8443"],
        allowed_hosts=["localhost.localdomain", "127.0.0.2", "builder.localhost"],
    )
    assert settings.max_body_bytes == 2 * 1024 * 1024


# --- DNS rebinding -------------------------------------------------------------------------------


async def test_a_foreign_host_header_is_refused(api: BuilderApi) -> None:
    await api.draft()
    rebound = {"Host": "attacker.example:8080"}

    read = await api.client.get(f"{PREFIX}/drafts/toy_survey", headers=rebound)
    delete = await api.client.delete(f"{PREFIX}/drafts/toy_survey", headers=rebound)
    unknown = await api.client.get(f"{PREFIX}/nope", headers=rebound)
    callers = await api.client.get(
        f"{PREFIX}/graphs/toy_rating/versions/1/callers", headers=rebound
    )
    local = [
        await api.client.get(f"{PREFIX}/drafts/toy_survey", headers={"Host": host})
        for host in ("localhost:8080", "127.0.0.1", "[::1]:8080")
    ]

    for refused in (read, delete, unknown, callers):
        assert_problem(refused, 403, "NOT_LOCAL")
    assert [r.status_code for r in local] == [200, 200, 200]
    assert (await api.client.get(f"{PREFIX}/drafts/toy_survey")).status_code == 200


async def test_configured_extra_host_names_are_accepted(api: BuilderApi) -> None:
    policy = LocalOnlyPolicy.of(allowed_hosts=["builder.localhost"])
    async with _client(api, policy) as client:
        extra = await client.get(f"{PREFIX}/graphs", headers={"Host": "builder.localhost:8080"})
        other = await client.get(f"{PREFIX}/graphs", headers={"Host": "other.localhost"})

    assert extra.status_code == 200
    assert_problem(other, 403, "NOT_LOCAL")


# --- cross-site request forgery ------------------------------------------------------------------


async def test_html_form_style_posts_change_nothing(api: BuilderApi) -> None:
    """What a page can send without a preflight: no custom header, a form or text body."""
    await api.draft()
    await api.save("toy_survey", 1, scenarios=SCENARIOS)
    async with _client(api) as page:
        attempts = [
            await page.post(RETIRE),
            await page.post(RETIRE, content="confirm=true", headers=FORM),
            await page.post(RETIRE, content='{"confirm": true}', headers=TEXT),
            await page.post(f"{PREFIX}/drafts/toy_survey/checks", headers=TEXT),
            await page.post(f"{PREFIX}/drafts/toy_survey/validate", content="x=1", headers=FORM),
            await page.post(
                f"{PREFIX}/drafts/toy_survey/publish", content='{"revision": 2}', headers=TEXT
            ),
            await page.post(f"{PREFIX}/drafts", content=json.dumps({"graph_id": "x"})),
        ]

    for attempt in attempts:
        assert_problem(attempt, 403, "CROSS_SITE")
    assert await _rating_status(api) == "PUBLISHED"
    assert (await api.client.get(f"{PREFIX}/drafts/toy_survey")).json()["revision"] == 2


async def test_a_change_needs_a_json_body(api: BuilderApi) -> None:
    form = await api.client.post(RETIRE, content="confirm=true", headers=FORM)
    text = await api.client.post(RETIRE, content='{"confirm": true}', headers=TEXT)
    empty = await api.client.post(f"{PREFIX}/drafts/toy_survey/checks")
    unconfirmed = await api.client.post(RETIRE, json={})

    for refused in (form, text, empty):
        assert_problem(refused, 415, "UNSUPPORTED_MEDIA_TYPE")
    assert_problem(unconfirmed, 422, "BAD_REQUEST")
    assert await _rating_status(api) == "PUBLISHED"


async def test_foreign_origins_and_cross_site_fetches_are_refused(api: BuilderApi) -> None:
    policy = LocalOnlyPolicy.of(allowed_origins=[CANVAS])
    confirm = {"confirm": True}
    async with _client(api, policy) as client:
        evil = await client.post(RETIRE, json=confirm, headers={**CLIENT_HEADERS, "Origin": EVIL})
        null = await client.post(RETIRE, json=confirm, headers={**CLIENT_HEADERS, "Origin": "null"})
        other_port = await client.post(
            RETIRE,
            json=confirm,
            headers={
                **CLIENT_HEADERS,
                "Origin": "http://localhost:3000",
                "Sec-Fetch-Site": "same-site",
            },
        )
        no_origin = await client.post(
            RETIRE, json=confirm, headers={**CLIENT_HEADERS, "Sec-Fetch-Site": "cross-site"}
        )
        read = await client.get(f"{PREFIX}/graphs", headers={"Origin": EVIL})
        assert await _rating_status(api) == "PUBLISHED"
        canvas = await client.post(
            RETIRE,
            json=confirm,
            headers={**CLIENT_HEADERS, "Origin": CANVAS, "Sec-Fetch-Site": "cross-site"},
        )

    for refused in (evil, null, other_port, no_origin):
        assert_problem(refused, 403, "CROSS_SITE")
    assert read.status_code == 200  # reads are safe; CORS keeps a foreign page from seeing them
    assert canvas.status_code == 200, canvas.text
    assert await _rating_status(api) == "RETIRED"


async def test_same_origin_changes_with_the_client_header_are_allowed(api: BuilderApi) -> None:
    same_origin = {"Origin": BASE, "Sec-Fetch-Site": "same-origin"}

    created = await api.client.post(
        f"{PREFIX}/drafts",
        json={"graph_id": "toy_survey", "kind": "ROOT", "from_version": 1},
        headers=same_origin,
    )
    validated = await api.client.post(
        f"{PREFIX}/drafts/toy_survey/validate", json={}, headers=same_origin
    )
    retired = await api.client.post(RETIRE, json={"confirm": True}, headers=same_origin)

    assert created.status_code == 201
    assert validated.status_code == 200
    assert retired.status_code == 200


# --- forwarding headers and tunnels --------------------------------------------------------------


@pytest.mark.parametrize(
    "header",
    [
        {"X-Forwarded-For": "203.0.113.5"},
        {"X-Forwarded-For": "127.0.0.1"},
        {"Forwarded": "for=127.0.0.1"},
        {"X-Real-IP": "127.0.0.1"},
        {"X-Forwarded-Host": "localhost"},
    ],
)
async def test_forwarded_requests_are_refused(api: BuilderApi, header: dict[str, str]) -> None:
    assert_problem(await api.client.get(f"{PREFIX}/graphs", headers=header), 403, "NOT_LOCAL")


async def test_peers_must_be_loopback_ips_on_a_loopback_socket(api: BuilderApi) -> None:
    async with _client(api, client=("localhost", 5000)) as named_peer:
        named = await named_peer.get(f"{PREFIX}/graphs")
    async with _client(api, base_url="http://192.168.1.5:8080") as lan_socket:
        lan = await lan_socket.get(f"{PREFIX}/graphs", headers={"Host": "127.0.0.1:8080"})

    assert_problem(named, 403, "NOT_LOCAL")
    assert_problem(lan, 403, "NOT_LOCAL")


@pytest.fixture
async def served(api: BuilderApi) -> AsyncIterator[str]:
    """The builder router on a real uvicorn server, 127.0.0.1, an ephemeral port, uvicorn's
    default proxy-header handling left on (what `uvicorn` does without `--no-proxy-headers`)."""
    app = create_api_app([create_builder_router(api.services)])
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning", lifespan="off")
    )
    task = asyncio.create_task(server.serve())
    await until(lambda: server.started)
    port = server.servers[0].sockets[0].getsockname()[1]
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        await task


async def test_real_server_refuses_rebinding_forwarding_and_forgery(
    served: str, api: BuilderApi
) -> None:
    async with httpx.AsyncClient(base_url=served) as client:
        local = await client.get(f"{PREFIX}/graphs")
        rebound = await client.get(f"{PREFIX}/graphs", headers={"Host": "attacker.example"})
        spoofed = await client.get(f"{PREFIX}/graphs", headers={"X-Forwarded-For": "localhost"})
        forged = await client.post(RETIRE, headers={"Origin": EVIL})
        chunked = await client.post(
            f"{PREFIX}/validate",
            content=_chunks(3 * 1024 * 1024),
            headers={**CLIENT_HEADERS, "Content-Type": "application/json"},
        )

    assert local.status_code == 200
    assert_problem(rebound, 403, "NOT_LOCAL")
    assert_problem(spoofed, 403, "NOT_LOCAL")
    assert_problem(forged, 403, "CROSS_SITE")
    assert_problem(chunked, 413, "TOO_LARGE")
    assert await _rating_status(api) == "PUBLISHED"


# --- parser blowups ------------------------------------------------------------------------------

DEEP_PARENS = "(" * 200 + "1" + ")" * 200
LONG_GUARD = "+".join(["1"] * 1200) + " > 0"


async def test_deep_expressions_and_templates_are_diagnostics(api: BuilderApi) -> None:
    checks = [
        await api.client.post(f"{PREFIX}/validate/expression", json={"source": DEEP_PARENS}),
        await api.client.post(f"{PREFIX}/validate/expression", json={"source": LONG_GUARD}),
        await api.client.post(
            f"{PREFIX}/validate/template",
            json={"text": "{{" + "(" * 6000 + "1" + ")" * 6000 + "}}"},
        ),
        await api.client.post(
            f"{PREFIX}/validate/template", json={"text": "{% if a %}" * 900 + "{% endif %}" * 900}
        ),
    ]

    for check in checks:
        assert check.status_code == 200, check.text
        assert check.json()["valid"] is False
        assert "too deeply nested" in check.json()["diagnostics"][0]["message"]


async def test_a_draft_with_a_deep_guard_validates_as_invalid_and_is_not_checked(
    api: BuilderApi,
) -> None:
    await api.draft()
    spec = (await api.client.get(f"{PREFIX}/drafts/toy_survey")).json()["spec"]
    spec["nodes"]["greet"]["guard"] = LONG_GUARD

    document = await api.client.post(f"{PREFIX}/validate", json={"document": spec})
    await api.save("toy_survey", 1, spec=spec, scenarios=SCENARIOS)
    draft = await api.client.post(f"{PREFIX}/drafts/toy_survey/validate", json={})
    check = await api.client.post(f"{PREFIX}/drafts/toy_survey/checks", json={})
    publish = await api.client.post(f"{PREFIX}/drafts/toy_survey/publish", json={"revision": 2})

    for report in (document, draft):
        assert report.status_code == 200
        assert report.json()["valid"] is False
        assert any("too deeply nested" in d["message"] for d in report.json()["diagnostics"])
    body = assert_problem(check, 422, "INVALID")
    assert any("too deeply nested" in d["message"] for d in body["diagnostics"])
    assert publish.status_code == 422


async def test_oversized_fields_are_bad_requests(api: BuilderApi) -> None:
    long_source = await api.client.post(
        f"{PREFIX}/validate/expression", json={"source": "1+" * 5000 + "1"}
    )
    long_name = await api.client.post(
        f"{PREFIX}/validate/expression", json={"source": "x", "local_names": ["a" * 1_000_000]}
    )

    assert_problem(long_source, 422, "BAD_REQUEST")
    assert_problem(long_name, 422, "BAD_REQUEST")


async def test_an_unexpected_failure_is_a_logged_problem_without_internals(
    api: BuilderApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def fail() -> None:
        raise RuntimeError("secret internals")

    monkeypatch.setattr(api.services.usage, "list_graphs", fail)

    failed = await api.client.get(f"{PREFIX}/graphs")

    body = assert_problem(failed, 500, "INTERNAL")
    assert "secret" not in failed.text
    assert "log" in body["detail"]


# --- body size -----------------------------------------------------------------------------------


async def test_bodies_over_the_limit_are_413(api: BuilderApi) -> None:
    await api.draft()
    big = {"spec": {"junk": "x" * 20_000_000}}
    small = LocalOnlyPolicy.of(max_body_bytes=1024)

    declared = await api.client.put(
        f"{PREFIX}/drafts/toy_survey", json=big, headers={"If-Match": '"1"'}
    )
    async with _client(api, small) as client:
        streamed = await client.post(
            f"{PREFIX}/validate",
            content=_chunks(4096),
            headers={**CLIENT_HEADERS, "Content-Type": "application/json"},
        )

    assert_problem(declared, 413, "TOO_LARGE")
    assert_problem(streamed, 413, "TOO_LARGE")
    assert (await api.client.get(f"{PREFIX}/drafts/toy_survey")).json()["revision"] == 1


async def _chunks(size: int) -> AsyncIterator[bytes]:
    """A body without `Content-Length` (chunked), `size` bytes of a JSON document."""
    yield b'{"document": {"junk": "'
    for _ in range(size // 1024):
        yield b"x" * 1024
    yield b'"}}'


# --- unknown paths and methods -------------------------------------------------------------------


async def test_unknown_paths_and_methods_are_problems_under_the_prefix(api: BuilderApi) -> None:
    unknown = await api.client.get(f"{PREFIX}/nope")
    wrong_method = await api.client.get(f"{PREFIX}/drafts/toy_survey/publish")
    elsewhere = await api.client.get("/nope")

    assert_problem(unknown, 404, "NOT_FOUND")
    assert_problem(wrong_method, 405, "METHOD_NOT_ALLOWED")
    assert wrong_method.headers["Allow"] == "POST"
    assert elsewhere.status_code == 404
    assert elsewhere.json() == {"detail": "Not Found"}
