"""`/v1/chat/*` over ASGI (the web demo): sessions, turns (buttons and Layer 1 text only, no
model), the feed cursor, duplicates, background replies, and the page + CORS wiring.

Runs the whole orchestrator in memory on P6b's toy graphs, copied with `WEB` added to their
channels (the originals are CLI-only)."""

import shutil
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import UUID

import httpx
import pytest

from engine.bootstrap import (
    ConversationEngine,
    build_chat_history,
    build_container,
    build_conversation_engine,
    build_web_chat,
)
from engine.conversation.reading import Control, Reading
from engine.domain.clock import FrozenClock
from engine.domain.ids import IdGenerator
from engine.domain.signal import Signal, SignalKind
from engine.domain.traversal import TraversalId
from engine.entrypoints.api.app import create_api_app
from engine.entrypoints.api.chat import CHAT_POLICY, create_chat_router
from engine.entrypoints.api.chat_history import create_chat_history_router
from engine.persistence.memory.store import MemoryStore
from tests.conversation.harness import GRAPHS, ConstructedReader, conversation_test_settings
from tests.graph_fixtures import load_registry

USER = "5550000001"


@dataclass
class WebChatApi:
    client: httpx.AsyncClient
    engine: ConversationEngine
    count: int = 0

    async def session(self, *, new: bool = False) -> dict[str, Any]:
        response = await self.client.post("/v1/chat/sessions", json={"user_key": USER, "new": new})
        assert response.status_code == 200, response.text
        return dict(response.json())

    async def turn(self, after: str | None, **body: str) -> dict[str, Any]:
        self.count += 1
        payload = {"user_key": USER, "message_id": f"web-{self.count}", "after": after, **body}
        response = await self.client.post("/v1/chat/turns", json=payload)
        assert response.status_code == 200, response.text
        return dict(response.json())


def _web_graphs(target: Path) -> Path:
    shutil.copytree(GRAPHS, target)
    for spec in target.glob("*/graph.yaml"):
        spec.write_text(spec.read_text().replace("channels: [CLI]", "channels: [CLI, WEB]"))
    return target


@pytest.fixture
async def api(
    tmp_path: Path, frozen_clock: FrozenClock, seeded_ids: IdGenerator
) -> AsyncIterator[WebChatApi]:
    settings = conversation_test_settings()
    container = build_container(
        settings,
        clock=frozen_clock,
        ids=seeded_ids,
        persistence="memory",
        configure_logs=False,
        memory_store=MemoryStore(),
    )
    reader = ConstructedReader()
    reader.readings.append(Reading(control=Control.HELP))  # "menu", typed
    engine = build_conversation_engine(
        container,
        load_registry(_web_graphs(tmp_path / "graphs")),
        connectors=[],
        owner="test-worker",
        reader=reader,
    )
    app = create_api_app(
        [
            create_chat_router(build_web_chat(container, engine)),
            create_chat_history_router(build_chat_history(container), CHAT_POLICY),
        ]
    )
    transport = httpx.ASGITransport(app=app)
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as client:
            yield WebChatApi(client=client, engine=engine)
    finally:
        await engine.aclose()
        await container.aclose()


def _choice(feed: dict[str, Any], label: str) -> str:
    for message in feed["messages"]:
        for choice in message["choices"]:
            if choice["label"] == label:
                return str(choice["payload"])
    raise AssertionError(f"no choice {label!r}")


def _replies(feed: dict[str, Any]) -> list[dict[str, Any]]:
    return [m for m in feed["messages"] if m["direction"] == "out"]


async def test_session_turns_and_buttons_through_the_feed(api: WebChatApi) -> None:
    opened = await api.session()
    assert [m["text"] for m in opened["messages"]] == ["Hello, welcome to Akasha Compute support!"]
    assert opened["messages"][0]["meta"]["source"] == "system"
    assert opened["cursor"] == opened["messages"][-1]["id"]

    menu = await api.turn(opened["cursor"], text="menu")
    assert [m["direction"] for m in menu["messages"]] == ["in", "out"]
    assert menu["messages"][0]["text"] == "menu"
    assert menu["messages"][0]["message_id"] == "web-1"
    meta = menu["messages"][1]["meta"]
    assert (meta["source"], meta["layer"], meta["act"], meta["policy_rule"]) == (
        "turn",
        "model",
        "Help",
        "control.help",
    )

    started = await api.turn(menu["cursor"], button=_choice(menu, "Toy payment"))
    tapped = started["messages"][0]
    assert (tapped["direction"], tapped["text"]) == ("in", "Toy payment")
    reply = _replies(started)[-1]
    assert "How would you like to pay?" in reply["text"]
    assert reply["meta"]["act"] == "Start"
    assert reply["meta"]["target_graph"] == "toy_pay"
    assert reply["meta"]["traversal_id"] is not None
    assert reply["meta"]["target_ref"] == "toy_pay@1"  # the pinned version
    assert meta["target_ref"] is None  # the menu reply is about no traversal

    picked = await api.turn(started["cursor"], button=_choice(started, "UPI"))
    assert [m["text"] for m in _replies(picked)] == ["Pay with UPI?"]


async def test_background_reply_reaches_the_messages_feed(api: WebChatApi) -> None:
    opened = await api.session()
    started = await api.turn(opened["cursor"], button="re1c:intent:TOY_PAY")
    picked = await api.turn(started["cursor"], button=_choice(started, "UPI"))
    confirmed = await api.turn(picked["cursor"], button=_choice(picked, "Yes"))
    traversal_id = _replies(confirmed)[-1]["meta"]["traversal_id"]
    cursor = confirmed["cursor"]

    idle = await api.client.get("/v1/chat/messages", params={"user_key": USER, "after": cursor})
    assert idle.json()["messages"] == []
    assert idle.json()["cursor"] == cursor

    await api.engine.runtime.runtime.signal(
        TraversalId(UUID(traversal_id)),
        Signal(kind=SignalKind.EVENT, dedupe_key="toy-ref", source="toy_payment", payload={}),
    )
    await api.engine.runtime.sweepers.run_once()
    polled = await api.client.get("/v1/chat/messages", params={"user_key": USER, "after": cursor})
    background = _replies(polled.json())
    assert any("Payment received." in m["text"] for m in background)
    assert all(m["meta"]["source"] == "system" for m in background)


async def test_duplicate_message_id_returns_the_stored_reply(api: WebChatApi) -> None:
    opened = await api.session()
    body = {"user_key": USER, "message_id": "same", "text": "menu", "after": opened["cursor"]}
    first = await api.client.post("/v1/chat/turns", json=body)
    again = await api.client.post("/v1/chat/turns", json=body)
    assert first.json()["duplicate"] is False
    assert again.json()["duplicate"] is True
    assert [m["id"] for m in again.json()["messages"]] == [
        m["id"] for m in first.json()["messages"]
    ]


async def test_new_session_starts_a_fresh_conversation(api: WebChatApi) -> None:
    first = await api.session()
    await api.turn(first["cursor"], text="menu")
    fresh = await api.session(new=True)
    assert fresh["conversation_id"] != first["conversation_id"]
    resumed = await api.session()
    assert resumed["conversation_id"] == fresh["conversation_id"]


@pytest.mark.parametrize(
    "user_key",
    [f"{'a' * 64}@{'b' * 63}.{'c' * 63}.{'d' * 56}.test", f"social:facebook:{'1' * 128}"],
    ids=["max-length-email", "long-social-id"],
)
async def test_long_user_keys_work_across_chat_requests(api: WebChatApi, user_key: str) -> None:
    opened = await api.client.post("/v1/chat/sessions", json={"user_key": user_key})
    assert opened.status_code == 200, opened.text
    session = opened.json()

    sent = await api.client.post(
        "/v1/chat/turns",
        json={
            "user_key": user_key,
            "message_id": "long-key-menu",
            "text": "menu",
            "after": session["cursor"],
        },
    )
    assert sent.status_code == 200, sent.text
    assert sent.json()["conversation_id"] == session["conversation_id"]

    history = await api.client.get("/v1/chat/messages", params={"user_key": user_key})
    assert history.status_code == 200, history.text
    assert history.json()["conversation_id"] == session["conversation_id"]
    assert any(message["message_id"] == "long-key-menu" for message in history.json()["messages"])


@pytest.mark.parametrize("user_key", ["", "a" * 255], ids=["empty", "too-long"])
async def test_invalid_user_key_lengths_are_rejected(api: WebChatApi, user_key: str) -> None:
    opened = await api.client.post("/v1/chat/sessions", json={"user_key": user_key})
    sent = await api.client.post(
        "/v1/chat/turns",
        json={"user_key": user_key, "message_id": "bad-key-menu", "text": "menu"},
    )
    for response in (opened, sent):
        assert response.status_code == 422, response.text
        assert response.json()["diagnostics"][0]["yaml_path"] == "body.user_key"


async def test_rejects_bad_requests_and_unknown_users(api: WebChatApi) -> None:
    both = await api.client.post(
        "/v1/chat/turns",
        json={"user_key": USER, "message_id": "x", "text": "hi", "button": "re1c:intent:X"},
    )
    assert both.status_code == 422
    unknown = await api.client.get("/v1/chat/messages", params={"user_key": "0000000000"})
    assert unknown.status_code == 404


async def test_app_serves_the_page_and_allows_listed_origins(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<!doctype html><title>chat</title>")
    app = create_api_app([], static_dir=tmp_path, cors_origins=["http://127.0.0.1:8080"])
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as client:
        root = await client.get("/")
        assert root.status_code == 307
        assert root.headers["location"] == "/chat/"
        page = await client.get("/chat/")
        assert page.status_code == 200
        assert "<title>chat</title>" in page.text
        allowed = await client.get("/healthz", headers={"Origin": "http://127.0.0.1:8080"})
        assert allowed.headers["access-control-allow-origin"] == "http://127.0.0.1:8080"
        other = await client.get("/healthz", headers={"Origin": "http://evil.test"})
        assert "access-control-allow-origin" not in other.headers


async def test_app_without_page_or_origins_has_neither() -> None:
    app = create_api_app([])
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as client:
        assert (await client.get("/")).status_code == 404
        health = await client.get("/healthz", headers={"Origin": "http://127.0.0.1:8080"})
        assert "access-control-allow-origin" not in health.headers


@pytest.mark.parametrize(
    "headers",
    [
        pytest.param({"Host": "evil.example"}, id="rebound-host"),
        pytest.param({"Origin": "https://evil.example"}, id="foreign-origin"),
        pytest.param({"Sec-Fetch-Site": "cross-site"}, id="cross-site"),
    ],
)
async def test_another_site_can_neither_read_nor_write_a_chat(
    api: WebChatApi, headers: dict[str, str]
) -> None:
    read = await api.client.get(
        "/v1/chat/messages", params={"user_key": "5550100001"}, headers=headers
    )
    write = await api.client.post(
        "/v1/chat/sessions", json={"user_key": "5550100001", "new": True}, headers=headers
    )
    assert (read.status_code, write.status_code) == (403, 403)


async def _paying_chat(api: WebChatApi) -> dict[str, Any]:
    """A chat in the middle of the toy payment; returns its latest feed."""
    opened = await api.session()
    return await api.turn(opened["cursor"], button="re1c:intent:TOY_PAY")


async def test_a_chat_is_found_and_read_back(api: WebChatApi) -> None:
    feed = await _paying_chat(api)
    chat_id = feed["conversation_id"]
    await api.session(new=True)

    everything = (await api.client.get("/v1/chat/conversations")).json()
    assert everything["total"] == 2
    found = await api.client.get(
        "/v1/chat/conversations", params={"graph_id": "toy_pay", "q": "how would you like"}
    )
    [row] = found.json()["items"]
    assert row["conversation_id"] == chat_id
    assert row["contact"] == "••••0001"
    assert USER not in found.text
    assert [run["graph_id"] for run in row["workflows"]] == ["toy_pay"]

    read = (await api.client.get(f"/v1/chat/conversations/{chat_id}")).json()
    assert read["conversation"] == row
    assert len(read["messages"]) == row["messages"]
    assert read["messages"][-1]["meta"]["target_ref"] == "toy_pay@1"
    assert (read["truncated"], read["saved"]) == (False, None)


async def test_the_list_pages_with_a_cursor(api: WebChatApi) -> None:
    for _ in range(3):
        await api.session(new=True)
    seen: list[str] = []
    params: dict[str, str | int] = {"limit": 2}
    while True:
        page = (await api.client.get("/v1/chat/conversations", params=params)).json()
        assert page["total"] == 3
        seen += [row["conversation_id"] for row in page["items"]]
        if page["next_cursor"] is None:
            break
        params["cursor"] = page["next_cursor"]
    assert len(seen) == len(set(seen)) == 3
    bad = await api.client.get("/v1/chat/conversations", params={"cursor": "made-up"})
    assert bad.status_code == 422


async def test_a_saved_chat_keeps_its_link_until_it_is_deleted(api: WebChatApi) -> None:
    feed = await _paying_chat(api)
    body = {"conversation_id": feed["conversation_id"], "name": "  Paying  "}
    first = (await api.client.post("/v1/chat/saved", json=body)).json()
    assert first["name"] == "Paying"
    link = f"/v1/chat/shared/{first['share_token']}"
    shown = (await api.client.get(link)).json()
    assert len(shown["messages"]) == first["messages"]

    picked = await api.turn(feed["cursor"], button=_choice(feed, "UPI"))
    assert (await api.client.get(link)).json() == shown  # later messages stay out
    saved_url = f"/v1/chat/saved/{first['id']}"
    assert len((await api.client.get(saved_url)).json()["messages"]) == first["messages"]

    again = (
        await api.client.post("/v1/chat/saved", json={"conversation_id": feed["conversation_id"]})
    ).json()
    assert (again["id"], again["share_token"], again["name"]) == (
        first["id"],
        first["share_token"],
        "Paying",
    )
    last = (await api.client.get(link)).json()["messages"][-1]
    assert last["text"] == _replies(picked)[-1]["text"]

    renamed = await api.client.patch(saved_url, json={"name": "Card"})
    assert renamed.json()["name"] == "Card"
    assert [c["name"] for c in (await api.client.get("/v1/chat/saved")).json()["items"]] == ["Card"]
    assert (await api.client.delete(saved_url)).status_code == 204
    assert (await api.client.get(link)).status_code == 404
    assert (await api.client.delete(saved_url)).status_code == 404
    chat = await api.client.get(f"/v1/chat/conversations/{feed['conversation_id']}")
    assert chat.status_code == 200


async def test_a_link_shows_the_words_only_with_identifiers_hidden(api: WebChatApi) -> None:
    opened = await api.session()
    await api.turn(opened["cursor"], text="menu")
    started = await api.turn(None, button="re1c:intent:TOY_PAY")
    await api.turn(started["cursor"], text="call me on 5550104321 or mail a.b@mail.test")
    saved = await api.client.post(
        "/v1/chat/saved", json={"conversation_id": opened["conversation_id"]}
    )
    assert "5550104321" not in saved.json()["name"]
    shared = await api.client.get(f"/v1/chat/shared/{saved.json()['share_token']}")
    assert "call me on [PHONE] or mail [EMAIL]" in shared.text
    for hidden in ("5550104321", "a.b@mail.test", USER, "toy_pay", "re1c:", "policy_rule"):
        assert hidden not in shared.text, hidden
    assert set(shared.json()["messages"][0]) == {"direction", "at", "text", "choices"}


UNKNOWN = "00000000-0000-7000-8000-000000000000"


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("GET", f"conversations/{UNKNOWN}", None),
        ("POST", "saved", {"conversation_id": UNKNOWN}),
        ("GET", f"saved/{UNKNOWN}", None),
        ("PATCH", f"saved/{UNKNOWN}", {"name": "x"}),
        ("DELETE", f"saved/{UNKNOWN}", None),
        ("GET", "shared/made-up", None),
    ],
)
async def test_history_answers_404_for_what_is_not_there_and_403_to_another_site(
    api: WebChatApi, method: str, path: str, body: dict[str, str] | None
) -> None:
    missing = await api.client.request(method, f"/v1/chat/{path}", json=body)
    assert missing.status_code == 404, missing.text
    foreign = await api.client.request(
        method, f"/v1/chat/{path}", json=body, headers={"Origin": "https://evil.example"}
    )
    assert foreign.status_code == 403


@pytest.mark.parametrize("name", ["", "   ", "x" * 121])
async def test_a_saved_chat_needs_a_readable_name(api: WebChatApi, name: str) -> None:
    feed = await api.session()
    body = {"conversation_id": feed["conversation_id"], "name": name}
    assert (await api.client.post("/v1/chat/saved", json=body)).status_code == 422
