"""`/v1/builder/previews*`: each route's 2xx and problem-JSON shapes over
ASGI, wired by bootstrap on memory repositories with the scripted world double, and the
local-only rules on every new route (security-sensitive)."""

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import pytest

from engine.bootstrap import Container
from engine.entrypoints.api.app import create_api_app
from engine.entrypoints.api.builder import create_builder_router
from engine.entrypoints.api.local_only import LocalOnlyPolicy
from engine.graph.linter.context import ValidationEnv
from tests.builder.api.conftest import BASE, CLIENT_HEADERS, PREFIX, assert_problem
from tests.builder.previews.conftest import PreviewHarness, ScriptedWorlds, preview_harness

PREVIEWS = f"{PREFIX}/previews"
VERSION = {"target": {"kind": "version", "graph_id": "toy_survey", "version": 1}}
UNKNOWN = "0192f000-0000-7000-8000-00000000dead"


@pytest.fixture
async def previews(
    keyed_container: Container, toy_dir: Path, env: ValidationEnv
) -> AsyncIterator[tuple[httpx.AsyncClient, PreviewHarness]]:
    harness = await preview_harness(keyed_container, toy_dir, env, ScriptedWorlds())
    app = create_api_app([create_builder_router(harness.services)])
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url=BASE, headers=CLIENT_HEADERS
    ) as client:
        yield client, harness
    await harness.previews.aclose()


async def _create(client: httpx.AsyncClient, body: dict[str, Any] = VERSION) -> dict[str, Any]:
    created = await client.post(PREVIEWS, json=body)
    assert created.status_code == 201, created.text
    data: dict[str, Any] = created.json()
    assert created.headers["Location"] == f"{PREVIEWS}/{data['preview_id']}"
    return data


async def test_options_describe_the_adapter_and_limits(
    previews: tuple[httpx.AsyncClient, PreviewHarness],
) -> None:
    client, _ = previews

    options = (await client.get(f"{PREVIEWS}/options")).json()

    assert options["configured"] is True
    assert options["model_configured"] is True
    assert options["channels"] == ["web", "cli"]
    assert options["limits"] == {"ttl_s": 1800.0, "max_sessions": 4, "max_turns": 200}


async def test_create_returns_the_chat_feed_with_the_session(
    previews: tuple[httpx.AsyncClient, PreviewHarness],
) -> None:
    client, _ = previews

    created = await _create(client, {**VERSION, "start": {"intent": "toy_survey"}})

    assert {"conversation_id", "cursor", "messages"} <= set(created)
    assert created["stale"] is False
    assert created["target"] == {
        "kind": "version",
        "graph_id": "toy_survey",
        "graph_kind": "ROOT",
        "version": 1,
        "revision": None,
        "checksum": created["target"]["checksum"],
        "installed_as": "toy_survey@1",
        "target_ref": "toy_survey@1",
        "retired": False,
    }
    session = created["session"]
    assert session["preview_id"] == created["preview_id"]
    assert session["world"]["active"] == ["toy_survey@1"]
    assert session["world"]["channel"] == "web"
    assert (session["turns"], session["turns_left"]) == (0, 200)


async def test_a_draft_preview_reports_its_revision_and_goes_stale(
    previews: tuple[httpx.AsyncClient, PreviewHarness],
) -> None:
    client, _ = previews
    draft = await client.post(
        f"{PREFIX}/drafts", json={"graph_id": "toy_survey", "kind": "ROOT", "from_version": 1}
    )
    assert draft.status_code == 201

    created = await _create(
        client, {"target": {"kind": "draft", "graph_id": "toy_survey", "revision": 1}}
    )
    preview = f"{PREVIEWS}/{created['preview_id']}"
    current = (await client.get(f"{PREFIX}/drafts/toy_survey")).json()
    await client.put(
        f"{PREFIX}/drafts/toy_survey",
        json={"spec": {**current["spec"], "entry": "greet"}, "scenarios": [{"x": 1}]},
        headers={"If-Match": '"1"'},
    )
    session = (await client.get(preview)).json()

    assert created["target"]["target_ref"] == "toy_survey@draft:1"
    assert created["target"]["installed_as"] == "toy_survey@2"
    assert (session["stale"], session["current_revision"]) == (True, 2)


async def test_turns_messages_events_clock_and_end(
    previews: tuple[httpx.AsyncClient, PreviewHarness],
) -> None:
    client, harness = previews
    preview = f"{PREVIEWS}/{(await _create(client))['preview_id']}"

    turn = await client.post(f"{preview}/turns", json={"message_id": "m1", "text": "hi"})
    again = await client.post(f"{preview}/turns", json={"message_id": "m1", "text": "hi"})
    messages = await client.get(f"{preview}/messages", params={"after": UNKNOWN})
    conversation = await client.post(f"{preview}/conversation", json={"new": True})
    event = await client.post(f"{preview}/events", json={"source": "payment", "status": "PAID"})
    clock = await client.post(f"{preview}/clock", json={"advance": "15m"})
    listed = await client.get(PREVIEWS)
    ended = await client.delete(preview)
    gone = await client.get(preview)

    assert turn.status_code == 200
    assert (turn.json()["duplicate"], again.json()["duplicate"]) == (False, True)
    assert again.json()["session"]["turns"] == 1
    assert {"conversation_id", "cursor", "messages", "queued"} <= set(turn.json())
    assert messages.status_code == 200
    assert conversation.status_code == 200
    assert event.status_code == 200
    assert clock.status_code == 200
    assert clock.json()["clock_at"].startswith("2026-09-27T09:45")
    assert [item["preview_id"] for item in listed.json()["items"]] == [preview.rsplit("/")[-1]]
    assert ended.json() == {"preview_id": preview.rsplit("/")[-1], "ended": True}
    assert harness.worlds.worlds[0].closed
    assert_problem(gone, 404, "NOT_FOUND")


async def test_refusals_are_problems(
    previews: tuple[httpx.AsyncClient, PreviewHarness],
) -> None:
    client, _ = previews
    preview = f"{PREVIEWS}/{(await _create(client))['preview_id']}"

    no_version = await client.post(
        PREVIEWS, json={"target": {"kind": "version", "graph_id": "toy_survey", "version": 9}}
    )
    no_draft = await client.post(
        PREVIEWS, json={"target": {"kind": "draft", "graph_id": "toy_survey"}}
    )
    bad_intent = await client.post(PREVIEWS, json={**VERSION, "start": {"intent": "NOPE"}})
    bad_kind = await client.post(PREVIEWS, json={"target": {"kind": "branch", "graph_id": "x"}})
    bad_turn = await client.post(
        f"{preview}/turns", json={"message_id": "m", "text": "a", "button": "b"}
    )
    reserved = await client.post(
        f"{preview}/turns", json={"message_id": "preview:start-1", "text": "hi"}
    )
    bad_event = await client.post(f"{preview}/events", json={"source": "nope", "status": "PAID"})
    backwards = await client.post(f"{preview}/clock", json={"advance": "0s"})
    too_far = await client.post(f"{preview}/clock", json={"advance": "31d"})
    not_duration = await client.post(f"{preview}/clock", json={"advance": "soon"})
    unknown = await client.get(f"{PREVIEWS}/{UNKNOWN}/messages")
    no_traversal = await client.get(f"{preview}/traversals/{UNKNOWN}")

    assert_problem(no_version, 404, "NOT_FOUND")
    assert_problem(no_draft, 404, "NOT_FOUND")
    assert_problem(bad_intent, 422, "NOT_PREVIEWABLE")
    assert_problem(bad_kind, 422, "BAD_REQUEST")
    assert_problem(bad_turn, 422, "BAD_REQUEST")
    assert_problem(reserved, 422, "BAD_REQUEST")
    assert_problem(bad_event, 422, "REFUSED")
    for response in (backwards, too_far, not_duration):
        assert_problem(response, 422, "BAD_REQUEST")
    assert_problem(unknown, 404, "NOT_FOUND")
    assert_problem(no_traversal, 404, "NOT_FOUND")


async def test_a_stale_revision_is_a_conflict_and_the_cap_a_limit(
    previews: tuple[httpx.AsyncClient, PreviewHarness],
) -> None:
    client, _ = previews
    await client.post(
        f"{PREFIX}/drafts", json={"graph_id": "toy_survey", "kind": "ROOT", "from_version": 1}
    )

    stale = await client.post(
        PREVIEWS, json={"target": {"kind": "draft", "graph_id": "toy_survey", "revision": 5}}
    )
    for _ in range(4):
        await _create(client)
    over = await client.post(PREVIEWS, json=VERSION)

    assert_problem(stale, 409, "CONFLICT")
    assert_problem(over, 422, "PREVIEW_LIMIT")


async def test_previews_are_refused_when_not_configured(
    keyed_container: Container, toy_dir: Path, env: ValidationEnv
) -> None:
    harness = await preview_harness(
        keyed_container, toy_dir, env, ScriptedWorlds(), configured=False
    )
    app = create_api_app([create_builder_router(harness.services)])
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url=BASE, headers=CLIENT_HEADERS
    ) as client:
        created = await client.post(PREVIEWS, json=VERSION)
        options = (await client.get(f"{PREVIEWS}/options")).json()

    body = assert_problem(created, 422, "REFUSED")
    assert "RE_BUILDER__PREVIEW_WORLDS" in body["detail"]
    assert options["configured"] is False
    assert options["fixtures"] == []


# --- local only (every new route) ----------------------------------------------------------

ROUTES: list[tuple[str, str, dict[str, Any] | None]] = [
    ("GET", "/previews/options", None),
    ("GET", "/previews", None),
    ("POST", "/previews", VERSION),
    ("GET", f"/previews/{UNKNOWN}", None),
    ("DELETE", f"/previews/{UNKNOWN}", None),
    ("POST", f"/previews/{UNKNOWN}/conversation", {"new": False}),
    ("POST", f"/previews/{UNKNOWN}/turns", {"message_id": "m", "text": "hi"}),
    ("GET", f"/previews/{UNKNOWN}/messages", None),
    ("POST", f"/previews/{UNKNOWN}/events", {"source": "payment", "status": "PAID"}),
    ("POST", f"/previews/{UNKNOWN}/clock", {"advance": "1m"}),
    ("GET", f"/previews/{UNKNOWN}/traversals/{UNKNOWN}", None),
]
WRITES = [route for route in ROUTES if route[0] != "GET"]


def _guarded(
    harness: PreviewHarness,
    *,
    policy: LocalOnlyPolicy | None = None,
    client: tuple[str, int] = ("127.0.0.1", 5000),
    base_url: str = BASE,
) -> httpx.AsyncClient:
    app = create_api_app([create_builder_router(harness.services, policy)])
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app, client=client), base_url=base_url
    )


@pytest.mark.parametrize(("method", "path", "body"), ROUTES, ids=[f"{m} {p}" for m, p, _ in ROUTES])
async def test_every_preview_route_answers_only_this_machine(
    previews: tuple[httpx.AsyncClient, PreviewHarness],
    method: str,
    path: str,
    body: dict[str, Any] | None,
) -> None:
    _, harness = previews
    async with _guarded(harness, client=("10.0.0.5", 5000)) as remote:
        from_lan = await remote.request(method, PREFIX + path, json=body, headers=CLIENT_HEADERS)
    async with _guarded(harness) as local:
        forwarded = await local.request(
            method,
            PREFIX + path,
            json=body,
            headers={**CLIENT_HEADERS, "X-Forwarded-For": "203.0.113.9"},
        )
        rebound = await local.request(
            method, PREFIX + path, json=body, headers={**CLIENT_HEADERS, "Host": "evil.example"}
        )

    assert_problem(from_lan, 403, "NOT_LOCAL")
    assert_problem(forwarded, 403, "NOT_LOCAL")
    assert_problem(rebound, 403, "NOT_LOCAL")
    assert harness.worlds.worlds == []


@pytest.mark.parametrize(("method", "path", "body"), WRITES, ids=[f"{m} {p}" for m, p, _ in WRITES])
async def test_every_preview_write_needs_the_client_header_json_and_a_local_origin(
    previews: tuple[httpx.AsyncClient, PreviewHarness],
    method: str,
    path: str,
    body: dict[str, Any] | None,
) -> None:
    _, harness = previews
    small = LocalOnlyPolicy.of(max_body_bytes=1024)
    async with _guarded(harness) as local, _guarded(harness, policy=small) as limited:
        no_header = await local.request(method, PREFIX + path, json=body)
        cross_site = await local.request(
            method,
            PREFIX + path,
            json=body,
            headers={**CLIENT_HEADERS, "Origin": "https://evil.example"},
        )
        form = await local.request(
            method,
            PREFIX + path,
            content=b"a=b",
            headers={**CLIENT_HEADERS, "Content-Type": "application/x-www-form-urlencoded"},
        )
        big = await limited.request(
            method,
            PREFIX + path,
            json={"junk": "x" * 4096},
            headers=CLIENT_HEADERS,
        )

    assert_problem(no_header, 403, "CROSS_SITE")
    assert_problem(cross_site, 403, "CROSS_SITE")
    if method != "DELETE":
        assert_problem(form, 415, "UNSUPPORTED_MEDIA_TYPE")
        assert_problem(big, 413, "TOO_LARGE")
    assert harness.worlds.worlds == []
