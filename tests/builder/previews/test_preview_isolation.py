"""Previews are isolated, end to end through `engine-api`.

The real simulator adapter builds the worlds; the live engine is given a live connector
whose backend records every call. A version preview and a draft preview of
`renew_reservation` are driven by buttons to a mock callback (no model call). Afterwards:
- the live store holds exactly the rows it held before (no traversal, turn, tool_call,
  model_call, graph, graph_active or graph_event row; the active pointer did not move);
- the live connector was never called, although the worlds made calls of their own;
- what the API reported (feeds with the `/v1/chat` shape and the preview `meta`, the
  traversal report with mock tool calls) came from the worlds.
"""

from typing import Any

import httpx

from engine.bootstrap import Container, build_engine_api
from engine.domain.test_chat_transcript import TestChatTranscript, TranscriptEnd
from engine.persistence.memory.store import MemoryStore
from engine.response.composer_types import ButtonPayload
from engine.settings import ModelSettings
from simulator.preview import SimulatorPreviewWorlds
from tests.builder.api.conftest import BASE, CLIENT_HEADERS, PREFIX
from tests.builder.checks.conftest import ScriptedChecker
from tests.builder.previews.transcript_text import replies_of
from tests.reserve.backend import ReserveBackend
from tests.reserve.connector import ReserveConnector

PREVIEWS = f"{PREFIX}/previews"
FIXTURE = "one_account_one_due"


def _option(feed: dict[str, Any], option: str) -> str:
    for message in reversed(feed["messages"]):
        for choice in message["choices"]:
            payload = ButtonPayload.decode(choice["payload"])
            if payload is not None and payload.option_id == option:
                return str(choice["payload"])
    raise AssertionError(f"no {option!r} on offer: {[m['text'] for m in feed['messages']]}")


async def _renew(client: httpx.AsyncClient, target: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """Start a preview of `target`, renew by buttons, send the approver's decision."""
    created = await client.post(
        PREVIEWS,
        json={"target": target, "fixture": FIXTURE, "start": {"intent": "RENEW_RESERVATION"}},
    )
    assert created.status_code == 201, created.text
    feed = created.json()
    preview = f"{PREVIEWS}/{feed['preview_id']}"
    for index, option in enumerate(("yes", "yes", "EMAIL")):
        turn = await client.post(
            f"{preview}/turns", json={"message_id": f"m{index}", "button": _option(feed, option)}
        )
        assert turn.status_code == 200, turn.text
        feed = turn.json()
    decided = await client.post(
        f"{preview}/events", json={"source": "renewal", "status": "APPROVED"}
    )
    assert decided.status_code == 200, decided.text
    return preview, decided.json()


async def test_previews_never_touch_the_live_store_routing_or_connectors(
    live: Container,
) -> None:
    live_backend = ReserveBackend(live.clock)
    worlds = SimulatorPreviewWorlds(models=ModelSettings(google_api_key=None))
    app = build_engine_api(
        live,
        connectors=[ReserveConnector(live_backend)],
        checker=ScriptedChecker(),
        preview_worlds=worlds,
    )
    assert isinstance(live.db, MemoryStore)

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url=BASE, headers=CLIENT_HEADERS
        ) as client,
    ):
        draft = await client.post(
            f"{PREFIX}/drafts",
            json={"graph_id": "renew_reservation", "kind": "ROOT", "from_version": 1},
        )
        assert draft.status_code == 201
        graphs_before = (await client.get(f"{PREFIX}/graphs")).json()
        before = live.db.snapshot()

        version_preview, version_done = await _renew(
            client, {"kind": "version", "graph_id": "renew_reservation", "version": 1}
        )
        _, draft_done = await _renew(
            client, {"kind": "draft", "graph_id": "renew_reservation", "revision": 1}
        )
        traversal = next(
            m["meta"]["traversal_id"]
            for m in reversed(version_done["messages"])
            if m["meta"] and m["meta"]["traversal_id"]
        )
        report = (await client.get(f"{version_preview}/traversals/{traversal}")).json()

        after = live.db.snapshot()
        graphs_after = (await client.get(f"{PREFIX}/graphs")).json()

    assert any("Renewal approved" in (m["text"] or "") for m in version_done["messages"])
    assert any("Renewal approved" in (m["text"] or "") for m in draft_done["messages"])
    assert after == before
    assert graphs_after == graphs_before
    assert live_backend.calls == []
    assert report["traversal"]["graph"] == "renew_reservation@1"
    assert {"renewals.create"} <= {call["tool"] for call in report["tool_calls"]}
    assert all(call["mock"] is True for call in report["tool_calls"])
    assert all(visit["node_title"] is None for visit in report["visits"])  # untitled
    refs = {m["meta"]["target_ref"] for m in draft_done["messages"] if m.get("meta")}
    assert "renew_reservation@draft:1" in refs
    asked = {m["meta"]["node_id"] for m in draft_done["messages"] if m.get("meta")}
    assert "identify_account/confirm_one" in asked or "confirm_one" in asked, asked
    # The only rows the previews leave are their transcripts, saved when engine-api
    # stopped with both chats open, each holding the whole conversation.
    saved = [
        row
        for row in live.db.snapshot()["engine.test_chat_transcript"].values()
        if isinstance(row, TestChatTranscript)
    ]
    assert {row.target_ref for row in saved} == {"renew_reservation@1", "renew_reservation@draft:1"}
    assert {row.end_reason for row in saved} == {TranscriptEnd.SHUTDOWN}
    for row in saved:
        assert any("Renewal approved" in text for text in replies_of(row))
