"""Two of a customer's requests run at
once, end to end through `HandleTurn`. The first runs in front; the next new request starts in
the background in the same turn and walks until it needs the customer: what it says before its
first question goes out above the front question (the open question is always the last
message), its question is held, and when the front request ends it comes forward with the
model-worded hand-over line and no "shall we?". A background run that ends at once leaves the
lane; one handed to the team is paused; a failure is said when the front request ends. An
emergency and "now" act on the front; a replayed turn starts nothing twice."""

import shutil
from collections.abc import AsyncIterator
from pathlib import Path
from uuid import UUID

import pytest

from engine.conversation.reading import Control, Reading, Request, When
from engine.conversation.turn_gateway import InboundMessage
from engine.domain.case import CaseId
from engine.domain.clock import FrozenClock
from engine.domain.conversation import ConversationId, ObjectiveAgenda
from engine.domain.ids import IdGenerator
from engine.domain.traversal import TraversalId, TraversalStatus
from engine.domain.values import JsonValue
from tests.conversation.harness import GRAPHS, ChatHarness, chat_harness, choice, texts

LANE_GRAPHS = Path(__file__).parent / "fixtures" / "lane_graphs"
PAY_QUESTION = "How would you like to pay?"
EXPLANATION = "Here is the explanation."
IS_CLEAR = "Is that clear?"
HOURS = "We are open 9 to 5."
RATES = "The rate is 5 per GPU hour."
HAND_OVER = "Let's move on to your other request."
FAILED = "Sorry, I wasn't able to complete that."


@pytest.fixture
async def chat(
    tmp_path: Path, frozen_clock: FrozenClock, seeded_ids: IdGenerator
) -> AsyncIterator[ChatHarness]:
    graphs = tmp_path / "graphs"
    shutil.copytree(GRAPHS, graphs)
    shutil.copytree(LANE_GRAPHS, graphs, dirs_exist_ok=True)
    async with chat_harness(frozen_clock, seeded_ids, graphs_dir=graphs) as harness:
        yield harness


def several(*intents: str, when: When = When.AFTER) -> Reading:
    return Reading(
        requests=[
            Request(intent=intent, when=when, when_quote="and then", confidence=0.9)
            for intent in intents
        ]
    )


async def agenda_of(chat: ChatHarness, conversation: UUID) -> ObjectiveAgenda:
    async with chat.uow_factory() as uow:
        record = await uow.conversation_states.load(ConversationId(conversation))
    assert record is not None
    return record.state.objectives


async def runs_of(chat: ChatHarness, objective: UUID | None) -> list[TraversalStatus]:
    assert objective is not None
    async with chat.uow_factory() as uow:
        runs = await uow.traversals.list_for_cases([CaseId(objective)], limit=10)
    return [r.status for r in runs]


async def test_the_second_request_starts_in_the_background_and_its_question_is_held(
    chat: ChatHarness,
) -> None:
    await chat.start()
    reply = await chat.say("pay and explain it", reading=several("TOY_PAY", "TOY_EXPLAIN"))
    said = [m.text for m in reply.messages]
    # Its answer before the front question, its question never shown.
    assert said[-2:] == [EXPLANATION, PAY_QUESTION]
    assert IS_CLEAR not in said
    printed = [m.text for m in await chat.delivered()]
    assert printed[-len(said) :] == said  # delivered in this order, the open question last
    agenda = await agenda_of(chat, reply.conversation_id)
    assert agenda.background is not None
    assert agenda.queued == ()
    assert await runs_of(chat, agenda.background) == [TraversalStatus.AWAITING_INPUT]


async def test_a_third_request_is_queued_with_no_run(chat: ChatHarness) -> None:
    await chat.start()
    reply = await chat.say(
        "pay, explain it and the hours", reading=several("TOY_PAY", "TOY_EXPLAIN", "TOY_WATCH")
    )
    agenda = await agenda_of(chat, reply.conversation_id)
    assert agenda.background is not None
    (queued,) = agenda.queued
    assert await runs_of(chat, queued) == []


async def test_a_background_request_that_asks_nothing_is_answered_above_the_front_question(
    chat: ChatHarness,
) -> None:
    await chat.start()
    reply = await chat.say("pay, and your hours?", reading=several("TOY_PAY", "TOY_HOURS"))
    said = [m.text for m in reply.messages]
    assert said[-2:] == [HOURS, PAY_QUESTION]
    agenda = await agenda_of(chat, reply.conversation_id)
    assert agenda.background is None
    assert agenda.active is not None


async def test_two_requests_that_ask_nothing_go_out_in_one_reply(chat: ChatHarness) -> None:
    await chat.start()
    reply = await chat.say("hours and rates?", reading=several("TOY_HOURS", "TOY_RATES"))
    said = [m.text for m in reply.messages]
    assert said[-2:] == [HOURS, RATES]
    assert len(said) == 3  # one start line leads both answers
    assert not any(m.choices for m in reply.messages)  # nothing offered after
    agenda = await agenda_of(chat, reply.conversation_id)
    assert agenda.is_empty
    assert reply.understanding is not None
    assert [r.kind for r in reply.understanding.lines] == ["start"]


async def test_when_the_front_ends_the_background_comes_forward_with_no_offer(
    chat: ChatHarness,
) -> None:
    await chat.start()
    started = await chat.say("pay and explain it", reading=several("TOY_PAY", "TOY_EXPLAIN"))
    background = (await agenda_of(chat, started.conversation_id)).background
    await chat.say(button=choice(started.messages, "UPI"))
    ended = await chat.say("no")
    said = [m.text for m in ended.messages]
    assert said[-2:] == [HAND_OVER, IS_CLEAR]
    assert EXPLANATION not in said  # already sent; held messages are sent once
    labels = [c.label for m in ended.messages for c in m.choices]
    assert labels == ["Yes", "No"]  # the held question's own buttons, no "shall we?"
    assert ended.understanding is not None
    assert "handover" in [r.kind for r in ended.understanding.lines]
    agenda = await agenda_of(chat, ended.conversation_id)
    assert (agenda.active, agenda.background) == (background, None)
    done = await chat.say("yes", reading=Reading())
    assert "Glad to help." in texts(done.messages)


async def test_a_front_that_ends_at_once_starts_the_background_one_in_front(
    chat: ChatHarness,
) -> None:
    """The front request answers and ends in the same turn: the request kept beside it runs
    in front at once, under the one start line (no hand-over line), its question last."""
    await chat.start()
    reply = await chat.say("hours, then explain", reading=several("TOY_HOURS", "TOY_EXPLAIN"))
    said = [m.text for m in reply.messages]
    assert said[-3:] == [HOURS, EXPLANATION, IS_CLEAR]
    assert HAND_OVER not in said
    agenda = await agenda_of(chat, reply.conversation_id)
    assert agenda.background is None
    assert agenda.active is not None


async def test_a_cancelled_front_hands_over_to_the_background(chat: ChatHarness) -> None:
    await chat.start()
    await chat.say("pay and explain it", reading=several("TOY_PAY", "TOY_EXPLAIN"))
    stopped = await chat.say("stop", reading=Reading(control=Control.STOP))
    assert texts(stopped.messages).endswith(f"{HAND_OVER}\n{IS_CLEAR}")


async def test_a_background_run_at_a_wait_is_woken_and_never_sends_its_question(
    chat: ChatHarness,
) -> None:
    await chat.start()
    started = await chat.say("pay and watch", reading=several("TOY_PAY", "TOY_WATCH"))
    background = (await agenda_of(chat, started.conversation_id)).background
    assert background is not None
    async with chat.uow_factory() as uow:
        (run,) = await uow.traversals.list_for_cases([CaseId(background)], limit=1)
    assert run.status is TraversalStatus.WAITING_EVENT
    await chat.delivered()
    await chat.signal(TraversalId(run.id), source="toy_watch", key="watch-ref")
    printed = [m.text for m in await chat.delivered()]
    assert printed == ["Your check is done."]  # the question is held
    # The front question is still the one open; the background comes forward when it ends.
    await chat.say(button=choice(started.messages, "UPI"))
    ended = await chat.say("no")
    assert texts(ended.messages).endswith(f"{HAND_OVER}\nWas that useful?")


async def test_a_background_handoff_leaves_the_lane_and_is_paused(chat: ChatHarness) -> None:
    await chat.start()
    reply = await chat.say("pay and escalate", reading=several("TOY_PAY", "TOY_ESCALATE"))
    said = [m.text for m in reply.messages]
    assert said[-2:] == ["I've passed this to our team.", PAY_QUESTION]
    agenda = await agenda_of(chat, reply.conversation_id)
    assert agenda.background is None
    assert len(agenda.paused) == 1


async def test_a_background_failure_is_said_when_the_front_ends(chat: ChatHarness) -> None:
    await chat.start()
    started = await chat.say("pay and check it", reading=several("TOY_PAY", "TOY_BROKEN"))
    assert FAILED not in texts(started.messages)  # never mid front flow
    agenda = await agenda_of(chat, started.conversation_id)
    assert agenda.background is None
    await chat.say(button=choice(started.messages, "UPI"))
    ended = await chat.say("no")
    assert FAILED in texts(ended.messages)
    again = await chat.say("hello", reading=Reading(greets=True))
    assert FAILED not in texts(again.messages)  # said once


async def test_an_emergency_preempts_and_the_background_stays(chat: ChatHarness) -> None:
    await chat.start()
    started = await chat.say("pay and explain it", reading=several("TOY_PAY", "TOY_EXPLAIN"))
    before = await agenda_of(chat, started.conversation_id)
    danger = await chat.say("there is smoke", reading=Reading(hazard=True))
    assert danger.understanding is not None
    assert danger.understanding.act == "StartEmergency"
    after = await agenda_of(chat, started.conversation_id)
    assert after.background == before.background
    assert after.paused == (before.active,)


async def test_now_pauses_the_front_and_the_background_stays(chat: ChatHarness) -> None:
    await chat.start()
    started = await chat.say("pay and explain it", reading=several("TOY_PAY", "TOY_EXPLAIN"))
    before = await agenda_of(chat, started.conversation_id)
    switched = await chat.say("hours now", reading=several("TOY_WATCH", when=When.NOW))
    assert switched.understanding is not None
    assert switched.understanding.rule == "request.now"
    after = await agenda_of(chat, started.conversation_id)
    assert after.background == before.background
    assert after.paused == (before.active,)


async def test_a_replayed_turn_starts_the_background_run_once(chat: ChatHarness) -> None:
    """A stored plan is replayed after a crash; the background start is keyed on
    the turn, and a duplicate delivery gets the same replies."""
    opened = await chat.start()
    accepted = await chat.accept_only(
        InboundMessage(channel="cli", user_key="5550000001", channel_msg_id="crash-2", text="x")
    )
    plan_record: dict[str, JsonValue] = {
        "version": 2,
        "source": "model",
        "model_calls": 1,
        "plan": {
            "rule": "request.start",
            "action": {"kind": "Start", "intent": "TOY_PAY"},
            "records": [{"kind": "RecordObjective", "intent": "TOY_EXPLAIN", "background": True}],
        },
        "act": "Start",
    }
    async with chat.uow_factory() as uow:
        await uow.turns.record_plan(accepted.turn.turn_id, understanding=plan_record)
        await uow.commit()
    first = await chat.say("x", msg_id="crash-2")
    again = await chat.say("x", msg_id="crash-2")
    assert again.duplicate
    assert [m.text for m in again.messages] == [m.text for m in first.messages]
    assert texts(first.messages).endswith(f"{EXPLANATION}\n{PAY_QUESTION}")
    agenda = await agenda_of(chat, opened.conversation_id)
    assert await runs_of(chat, agenda.background) == [TraversalStatus.AWAITING_INPUT]
