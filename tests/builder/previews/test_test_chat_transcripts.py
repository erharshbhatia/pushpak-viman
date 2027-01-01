"""Test chat transcripts: `PreviewService` records every feed a test chat
returns and saves it once when the chat ends (closed, expired, or at shutdown); the builder
API reads an open chat's transcript and the saved history. Memory repositories and the
scripted world double (it never stands in for a model)."""

import asyncio
from collections.abc import AsyncIterator
from dataclasses import replace
from datetime import timedelta
from itertools import count
from pathlib import Path
from typing import cast
from uuid import UUID

import httpx
import pytest

from engine.application.builder.preview_targets import PreviewRequest
from engine.application.builder.previews import PreviewService, PreviewStarted
from engine.application.builder.results import Missing
from engine.application.conversation_feed import FeedEntry
from engine.bootstrap import Container, keep_previews_swept
from engine.domain.clock import FrozenClock
from engine.domain.conversation import TurnDirection
from engine.domain.preview import PreviewId, VersionTarget
from engine.domain.test_chat_transcript import TestChatTranscript, TranscriptEnd
from engine.domain.values import JsonValue
from engine.entrypoints.api.app import create_api_app
from engine.entrypoints.api.builder import create_builder_router
from engine.graph.linter.context import ValidationEnv
from engine.response.composer_types import Choice, OutboundMessage
from tests.builder.api.conftest import BASE, CLIENT_HEADERS, PREFIX, assert_problem
from tests.builder.previews.conftest import (
    ACTOR,
    PreviewHarness,
    ScriptedWorld,
    ScriptedWorlds,
    preview_harness,
)
from tests.builder.previews.transcript_text import said_in

PREVIEWS = f"{PREFIX}/previews"
VERSION = PreviewRequest(target=VersionTarget(graph_id="toy_survey", version=1))
SECOND_CONVERSATION = UUID(int=8)
TURN_IDS = count(1000)


def _said(world: ScriptedWorld, text: str, *, direction: TurnDirection = TurnDirection.OUT) -> None:
    clock = world.clock_at + timedelta(seconds=len(world.said))
    world.said.append(
        FeedEntry(
            turn_id=UUID(int=next(TURN_IDS)),
            direction=direction,
            at=clock,
            text=text if direction is TurnDirection.IN else None,
            message=OutboundMessage(text=text, choices=(Choice(label="Yes", payload="yes"),))
            if direction is TurnDirection.OUT
            else None,
        )
    )


async def _open(harness: PreviewHarness) -> tuple[PreviewId, ScriptedWorld]:
    started = await harness.previews.create(VERSION, actor=ACTOR)
    assert isinstance(started, PreviewStarted), started
    return started.view.session.preview_id, harness.worlds.worlds[-1]


async def _saved(harness: PreviewHarness, preview_id: PreviewId) -> TestChatTranscript:
    found = await harness.previews.saved(preview_id)
    assert isinstance(found, TestChatTranscript), found
    return found


def _texts(transcript: TestChatTranscript) -> list[str]:
    return said_in(transcript)


async def test_closing_a_test_chat_saves_everything_it_said_once(
    harness: PreviewHarness, frozen_clock: FrozenClock
) -> None:
    preview_id, world = await _open(harness)
    _said(world, "Hello!")
    await harness.previews.messages(preview_id, after=None)
    _said(world, "hi", direction=TurnDirection.IN)
    _said(world, "Pick one")
    await harness.previews.send(preview_id, message_id="m1", text="hi", button=None, after=None)
    _said(world, "A late reply")  # arrived after the last action: the final read keeps it
    frozen_clock.advance(timedelta(minutes=3))

    await harness.previews.end(preview_id, actor=ACTOR)

    saved = await _saved(harness, preview_id)
    assert world.closed
    assert _texts(saved) == ["Hello!", "hi", "Pick one", "A late reply"]
    assert saved.end_reason is TranscriptEnd.CLOSED
    assert saved.ended_at == frozen_clock.now()
    assert (saved.graph_id, saved.target_ref, saved.turns) == ("toy_survey", "toy_survey@1", 1)
    assert saved.created_by == ACTOR
    assert [row.preview_id for row in (await harness.previews.history(limit=5)).items] == [
        preview_id
    ]


async def test_a_new_conversation_in_the_same_chat_is_kept_with_the_first(
    harness: PreviewHarness,
) -> None:
    preview_id, world = await _open(harness)
    _said(world, "First conversation")
    await harness.previews.messages(preview_id, after=None)
    world.said.clear()
    world.conversation = SECOND_CONVERSATION
    _said(world, "Second conversation")
    await harness.previews.open_conversation(preview_id, new=True)

    await harness.previews.end(preview_id, actor=ACTOR)

    saved = await _saved(harness, preview_id)
    assert _texts(saved) == ["First conversation", "Second conversation"]
    assert [entry["conversation_id"] for entry in saved.entries] == [
        "00000000-0000-0000-0000-000000000007",
        str(SECOND_CONVERSATION),
    ]


async def test_expired_and_shutdown_chats_are_saved_with_how_they_ended(
    harness: PreviewHarness, frozen_clock: FrozenClock
) -> None:
    idle, _ = await _open(harness)
    swept, _ = await _open(harness)
    also_swept, _ = await _open(harness)
    frozen_clock.advance(timedelta(minutes=31))

    assert isinstance(await harness.previews.get(idle), Missing)  # a read ends it
    assert await harness.previews.sweep() == 2
    reopened, _ = await _open(harness)
    await harness.previews.aclose()

    assert (await _saved(harness, idle)).end_reason is TranscriptEnd.EXPIRED
    assert (await _saved(harness, swept)).end_reason is TranscriptEnd.EXPIRED
    assert (await _saved(harness, also_swept)).end_reason is TranscriptEnd.EXPIRED
    assert (await _saved(harness, reopened)).end_reason is TranscriptEnd.SHUTDOWN


async def test_a_world_that_cannot_be_read_still_closes_and_saves_what_was_seen(
    harness: PreviewHarness,
) -> None:
    preview_id, world = await _open(harness)
    _said(world, "Seen before the failure")
    await harness.previews.messages(preview_id, after=None)

    world.fail_reads = True
    await harness.previews.end(preview_id, actor=ACTOR)

    assert world.closed
    assert _texts(await _saved(harness, preview_id)) == ["Seen before the failure"]


async def test_an_open_chat_has_a_transcript_and_nothing_is_saved_until_it_ends(
    harness: PreviewHarness,
) -> None:
    preview_id, world = await _open(harness)
    _said(world, "Hello!")

    live = await harness.previews.transcript(preview_id)

    assert isinstance(live, TestChatTranscript)
    assert (live.ended_at, live.end_reason) == (None, None)
    assert _texts(live) == ["Hello!"]
    assert isinstance(await harness.previews.saved(preview_id), Missing)
    assert (await harness.previews.history(limit=5)).items == ()


async def test_transcripts_are_forgotten_after_the_retention(
    harness: PreviewHarness, frozen_clock: FrozenClock
) -> None:
    old, _ = await _open(harness)
    await harness.previews.end(old, actor=ACTOR)
    frozen_clock.advance(timedelta(days=20))
    recent, _ = await _open(harness)
    await harness.previews.end(recent, actor=ACTOR)
    frozen_clock.advance(timedelta(days=11))

    assert await harness.previews.forget_old_transcripts() == 1

    assert isinstance(await harness.previews.saved(old), Missing)
    assert isinstance(await harness.previews.saved(recent), TestChatTranscript)


# --- builder API ----------------------------------------------------------------------------


@pytest.fixture
async def api(
    keyed_container: Container, toy_dir: Path, env: ValidationEnv
) -> AsyncIterator[tuple[httpx.AsyncClient, PreviewHarness]]:
    harness = await preview_harness(keyed_container, toy_dir, env, ScriptedWorlds())
    app = create_api_app([create_builder_router(harness.services)])
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url=BASE, headers=CLIENT_HEADERS
    ) as client:
        yield client, harness
    await harness.previews.aclose()


async def _create(client: httpx.AsyncClient) -> str:
    created = await client.post(
        PREVIEWS, json={"target": {"kind": "version", "graph_id": "toy_survey", "version": 1}}
    )
    assert created.status_code == 201, created.text
    preview_id: str = created.json()["preview_id"]
    return preview_id


async def test_the_api_reads_an_open_transcript_then_the_saved_history(
    api: tuple[httpx.AsyncClient, PreviewHarness],
) -> None:
    client, harness = api
    preview_id = await _create(client)
    world = harness.worlds.worlds[0]
    _said(world, "hi", direction=TurnDirection.IN)
    _said(world, "Pick one")

    live = await client.get(f"{PREVIEWS}/{preview_id}/transcript")
    await client.delete(f"{PREVIEWS}/{preview_id}")
    history = await client.get(f"{PREVIEWS}/history")
    saved = await client.get(f"{PREVIEWS}/history/{preview_id}")

    assert live.status_code == 200, live.text
    assert live.json()["ended_at"] is None
    assert [m["direction"] for m in live.json()["messages"]] == ["in", "out"]
    assert history.status_code == 200, history.text
    assert [item["preview_id"] for item in history.json()["items"]] == [preview_id]
    assert history.json()["items"][0]["end_reason"] == "closed"
    assert history.json()["items"][0]["customer_messages"] == 1
    assert "messages" not in history.json()["items"][0]
    body = saved.json()
    assert saved.status_code == 200, saved.text
    assert body["target_ref"] == "toy_survey@1"
    assert body["messages"][1]["text"] == "Pick one"
    assert [(c["label"], c["payload"]) for c in body["messages"][1]["choices"]] == [("Yes", "yes")]
    assert {m["conversation_id"] for m in body["messages"]} == {
        "00000000-0000-0000-0000-000000000007"
    }
    assert body["messages"] == live.json()["messages"]  # shown as it was shown live


async def test_the_history_pages_and_refuses_unknown_ids_and_cursors(
    api: tuple[httpx.AsyncClient, PreviewHarness],
) -> None:
    client, _ = api
    first, second = await _create(client), await _create(client)
    await client.delete(f"{PREVIEWS}/{first}")
    await client.delete(f"{PREVIEWS}/{second}")

    page = await client.get(f"{PREVIEWS}/history", params={"limit": 1})
    rest = await client.get(
        f"{PREVIEWS}/history", params={"limit": 1, "cursor": page.json()["next_cursor"]}
    )

    assert [item["preview_id"] for item in page.json()["items"]] == [second]
    assert [item["preview_id"] for item in rest.json()["items"]] == [first]
    assert rest.json()["next_cursor"] is None
    assert_problem(
        await client.get(f"{PREVIEWS}/history", params={"cursor": "nope"}), 422, "BAD_REQUEST"
    )
    assert_problem(
        await client.get(f"{PREVIEWS}/history/0192f000-0000-7000-8000-00000000dead"),
        404,
        "NOT_FOUND",
    )
    assert_problem(await client.get(f"{PREVIEWS}/{first}/transcript"), 404, "NOT_FOUND")


async def test_a_saved_entry_that_no_longer_parses_leaves_the_rest_of_the_chat(
    api: tuple[httpx.AsyncClient, PreviewHarness],
) -> None:
    client, harness = api
    preview_id = await _create(client)
    world = harness.worlds.worlds[0]
    _said(world, "Pick one")
    await client.delete(f"{PREVIEWS}/{preview_id}")
    saved = await harness.previews.saved(PreviewId(UUID(preview_id)))
    assert isinstance(saved, TestChatTranscript)
    bad_message: JsonValue = {"text": "x", "unknown_field": True}
    broken: dict[str, JsonValue] = {**saved.entries[0], "message": bad_message}
    async with harness.container.uow_factory() as uow:
        await uow.test_chat_transcripts.save(
            replace(saved, preview_id=UUID(int=99), entries=(broken, *saved.entries))
        )
        await uow.commit()

    shown = await client.get(f"{PREVIEWS}/history/{UUID(int=99)}")

    assert shown.status_code == 200, shown.text
    assert shown.json()["unreadable_messages"] == 1
    assert [m["text"] for m in shown.json()["messages"]] == ["Pick one"]


class SlowSweep:
    """Stands in for `PreviewService` in the sweeper loop: its sweep waits for `release`."""

    def __init__(self) -> None:
        self.sweeping = asyncio.Event()
        self.release = asyncio.Event()
        self.calls: list[str] = []

    async def sweep(self) -> int:
        self.sweeping.set()
        await self.release.wait()
        self.calls.append("sweep done")
        return 1

    async def forget_old_transcripts(self) -> int:
        self.calls.append("forget")
        return 0

    async def aclose(self) -> None:
        self.calls.append("aclose")


async def test_shutdown_lets_a_running_sweep_finish_saving_before_closing() -> None:
    """An expired chat the sweep is saving is no longer open for `aclose`, so the
    sweeper stops between sweeps, never inside one."""
    previews = SlowSweep()
    swept = keep_previews_swept(cast(PreviewService, previews), every_s=0.01)
    await swept.__aenter__()
    await previews.sweeping.wait()
    closing = asyncio.create_task(swept.__aexit__(None, None, None))
    await asyncio.sleep(0.05)
    assert previews.calls == []  # still waiting for the sweep
    previews.release.set()
    await closing

    assert previews.calls == ["sweep done", "forget", "aclose"]
