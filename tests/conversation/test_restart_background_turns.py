"""A background run that has said, written
and asked nothing but its held question is ended quietly when it comes to the front and its
objective started again in the same turn, so the start fill uses what the
conversation knows now: here the reference the front request confirmed, which the new run's
question offers keep-or-change. A background run that already said something keeps today's
hand-over (its held question asked again). End to end through `HandleTurn`; readings are
constructed; graphs are test-only."""

import shutil
from collections.abc import AsyncIterator, Sequence
from pathlib import Path
from uuid import UUID

import pytest

from engine.conversation.given_values import SINCE
from engine.conversation.quiet_run import is_quiet
from engine.conversation.reading import Answer, AnswerKind, Reading, Request, When
from engine.domain.case import CaseId
from engine.domain.clock import FrozenClock
from engine.domain.conversation import ConversationId
from engine.domain.ids import IdGenerator
from engine.domain.traversal import TraversalStatus
from engine.domain.turn import TurnId
from engine.response.composer_types import OutboundMessage
from tests.conversation.carry_vocabulary import HOOK
from tests.conversation.harness import GRAPHS, ChatHarness, chat_harness, choice

FIXTURES = Path(__file__).parent / "fixtures"
ASK_LINK = "Which 4-digit reference?"
ASK_CHARGE = "Which 4-digit reference is the charge for?"
KEEP_CHARGE = "Shall I charge the reference ending ••••34?"


@pytest.fixture
async def chat(
    tmp_path: Path, frozen_clock: FrozenClock, seeded_ids: IdGenerator
) -> AsyncIterator[ChatHarness]:
    graphs = tmp_path / "graphs"
    shutil.copytree(GRAPHS, graphs)
    shutil.copytree(FIXTURES / "carry_graphs" / "toy_link", graphs / "toy_link")
    shutil.copytree(FIXTURES / "restart_graphs", graphs, dirs_exist_ok=True)
    shutil.copytree(FIXTURES / "lane_graphs", graphs, dirs_exist_ok=True)
    async with chat_harness(
        frozen_clock, seeded_ids, graphs_dir=graphs, extension_hooks=[HOOK]
    ) as harness:
        yield harness


def several(*intents: str) -> Reading:
    return Reading(
        requests=[
            Request(intent=intent, when=When.AFTER, when_quote="and then", confidence=0.9)
            for intent in intents
        ]
    )


def value(text: str) -> Reading:
    return Reading(
        answer=Answer(kind=AnswerKind.VALUE, value=text, whole_message=True, confidence=0.95)
    )


async def runs_of(chat: ChatHarness, conversation: UUID, intent: str) -> list[TraversalStatus]:
    async with chat.uow_factory() as uow:
        cases = await uow.cases.list_for_conversation(
            ConversationId(conversation), opened_since=SINCE, limit=10
        )
        case = next(c for c in cases if c.intent == intent)
        runs = await uow.traversals.list_for_cases([CaseId(case.case_id)], limit=10)
    return sorted(r.status for r in runs)


def said(messages: Sequence[OutboundMessage]) -> list[str]:
    return [m.text for m in messages]


async def test_a_quiet_background_run_restarts_and_offers_the_reference_confirmed_meanwhile(
    chat: ChatHarness,
) -> None:
    await chat.start()
    first = await chat.say(
        "link my reference and then charge it", reading=several("TOY_LINK", "TOY_CHARGE")
    )
    shown = said(first.messages)
    assert ASK_LINK in shown
    assert ASK_CHARGE not in shown  # held
    handed = await chat.say("1234", reading=value("1234"))
    shown = said(handed.messages)
    # The new run's question confirms the reference the front request just confirmed,
    # instead of the stale held question asking for it again.
    assert shown[-1].startswith(KEEP_CHARGE), shown
    assert ASK_CHARGE not in shown
    assert await runs_of(chat, handed.conversation_id, "TOY_CHARGE") == sorted(
        [TraversalStatus.CANCELLED, TraversalStatus.AWAITING_INPUT]
    )
    # A replay of the hand-over turn finds the new run started by that turn: never quiet.
    async with chat.uow_factory() as uow:
        cases = await uow.cases.list_for_conversation(
            ConversationId(handed.conversation_id), opened_since=SINCE, limit=10
        )
        case = next(c for c in cases if c.intent == "TOY_CHARGE")
        runs = await uow.traversals.list_for_cases([CaseId(case.case_id)], limit=10)
    live = next(r for r in runs if r.status is TraversalStatus.AWAITING_INPUT)
    assert not await is_quiet(chat.uow_factory, live.id, TurnId(handed.turn_id))
    done = await chat.say(button="Yes")
    assert "Charged." in said(done.messages)


async def test_a_background_run_that_said_something_keeps_its_held_question(
    chat: ChatHarness,
) -> None:
    await chat.start()
    started = await chat.say("pay and explain it", reading=several("TOY_PAY", "TOY_EXPLAIN"))
    await chat.say(button=choice(started.messages, "UPI"))
    ended = await chat.say("no")
    assert said(ended.messages)[-1] == "Is that clear?"
    assert await runs_of(chat, ended.conversation_id, "TOY_EXPLAIN") == [
        TraversalStatus.AWAITING_INPUT
    ]
