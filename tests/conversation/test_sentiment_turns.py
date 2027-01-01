"""Sentiment through whole turns: a signal changes how our own lines sound, is recorded and
counted, and shows to the person who takes over; it never changes what the turn does."""

from collections.abc import AsyncIterator
from pathlib import Path
from typing import cast
from uuid import UUID

import pytest

from engine.conversation.manager import TurnReply
from engine.conversation.message_phraser import ConversationMessagePhraser
from engine.conversation.reading import (
    Answer,
    AnswerKind,
    Control,
    Reading,
    Request,
    SentimentSignal,
)
from engine.conversation.session import ConversationSession
from engine.conversation.turn_gateway import InboundMessage
from engine.domain.clock import FrozenClock
from engine.domain.conversation import ConversationId
from engine.domain.guardrails import GuardrailRules
from engine.domain.ids import IdGenerator
from engine.domain.outcome import RenderedMessage
from engine.domain.traversal import TraversalId
from engine.domain.turn import TurnId
from engine.humans.views import TaskView
from engine.response.composer import Phraser, PhrasingScope
from tests.conversation.harness import CONTACT, ChatHarness, chat_harness, texts
from tests.conversation.test_acknowledgement_turns import ScriptedLines
from tests.conversation.test_guardrails import NEW_RULES
from tests.conversation.test_handed_off import _catalog, _handed_off
from tests.conversation.test_sentiment import CONFIG

FRUSTRATION, DISPUTE = CONFIG.signals["frustration"], CONFIG.signals["dispute"]


@pytest.fixture
def lines() -> ScriptedLines:
    return ScriptedLines()


@pytest.fixture
async def chat(
    frozen_clock: FrozenClock, seeded_ids: IdGenerator, lines: ScriptedLines
) -> AsyncIterator[ChatHarness]:
    async with chat_harness(frozen_clock, seeded_ids, line_phraser=lines) as harness:
        yield harness


def feeling(reading: Reading, **signals: float) -> Reading:
    shown = [SentimentSignal(signal=s, confidence=c) for s, c in signals.items()]
    return reading.model_copy(update={"sentiment": shown})


def wants(intent: str) -> Reading:
    return Reading(requests=[Request(intent=intent, confidence=0.9)])


async def stored_plan(chat: ChatHarness, reply: TurnReply) -> object:
    async with chat.uow_factory() as uow:
        turn = await uow.turns.get(TurnId(reply.turn_id))
    assert turn is not None
    assert turn.understanding is not None
    return turn.understanding["plan"]


async def signal_turns(chat: ChatHarness, reply: TurnReply) -> dict[str, int]:
    async with chat.uow_factory() as uow:
        record = await uow.conversation_states.load(ConversationId(reply.conversation_id))
    assert record is not None
    return record.state.signal_turns


NEUTRAL_READINGS = {
    "request": wants("TOY_PAY"),
    "stop": Reading(control=Control.STOP),
    "person": Reading(control=Control.HUMAN),
    "unclear": Reading(),
    "other": wants("other"),
    "danger": Reading(hazard=True),
}


@pytest.mark.parametrize("name", NEUTRAL_READINGS)
async def test_a_signal_never_changes_what_the_turn_does(chat: ChatHarness, name: str) -> None:
    """The same message in two chats, once with every signal at full confidence: the same
    rule, action, workflow, stored plan and reply."""
    replies = []
    for contact, mood in (("5550000011", {}), ("5550000012", dict.fromkeys(CONFIG.names, 1.0))):
        await chat.start(contact=contact)
        reading = feeling(NEUTRAL_READINGS[name], **mood)
        replies.append(await chat.say("a message", reading=reading, contact=contact))
    calm, upset = (r.understanding for r in replies)
    assert calm is not None
    assert upset is not None
    assert calm.sentiment is None
    assert upset.sentiment is not None
    assert (upset.rule, upset.action_kind, upset.target_graph) == (
        calm.rule,
        calm.action_kind,
        calm.target_graph,
    )
    assert await stored_plan(chat, replies[0]) == await stored_plan(chat, replies[1])
    assert texts(replies[0].messages) == texts(replies[1].messages)
    assert await signal_turns(chat, replies[0]) == {}


async def test_an_upset_answer_is_delivered_like_a_calm_one(chat: ChatHarness) -> None:
    await chat.start()
    await chat.say("pay", reading=wants("TOY_PAY"))
    answer = Answer(kind=AnswerKind.CHOICE, value="UPI", whole_message=True, confidence=0.95)
    reply = await chat.say("UPI!!", reading=feeling(Reading(answer=answer), frustration=0.95))
    assert reply.understanding is not None
    assert reply.understanding.action_kind == "Deliver"


async def test_the_tone_hint_reaches_the_wording_and_turns_stronger_when_repeated(
    chat: ChatHarness, lines: ScriptedLines
) -> None:
    await chat.start()
    await chat.say("please explain", reading=wants("TOY_EXPLAIN"))
    tones = [lines.requests[-1].tone]
    await chat.say("pay, and it is wrong", reading=feeling(wants("TOY_PAY"), frustration=0.9))
    tones.append(lines.requests[-1].tone)
    again = await chat.say(
        "explain it, I already did this",
        reading=feeling(wants("TOY_EXPLAIN"), frustration=0.9, dispute=0.8),
    )
    tones.append(lines.requests[-1].tone)
    assert tones == [
        (),
        (FRUSTRATION.tone,),
        (FRUSTRATION.repeated_tone, DISPUTE.tone),
    ]
    assert await signal_turns(chat, again) == {"frustration": 2, "dispute": 1}


async def test_a_weak_signal_is_only_kept_in_the_reading(
    chat: ChatHarness, lines: ScriptedLines
) -> None:
    await chat.start()
    reply = await chat.say("pay", reading=feeling(wants("TOY_PAY"), frustration=0.5))
    assert lines.requests[-1].tone == ()
    assert reply.understanding is not None
    assert reply.understanding.sentiment is None
    assert reply.understanding.reading is not None
    assert reply.understanding.reading.sentiment[0].confidence == 0.5
    assert await signal_turns(chat, reply) == {}


async def test_a_tapped_option_is_not_the_customers_mood(chat: ChatHarness) -> None:
    """The label of an option that leads to a reply is read too, but we wrote it."""
    await chat.start()
    await chat.say("explain", reading=wants("TOY_EXPLAIN"))
    before = len(chat.reader.requests)
    reply = await chat.say("yes", reading=feeling(Reading(), dispute=0.95))
    assert len(chat.reader.requests) == before + 1
    assert reply.understanding is not None
    assert reply.understanding.sentiment is None
    assert await signal_turns(chat, reply) == {}


@pytest.mark.parametrize(
    ("guarded", "rule"),
    [
        (Reading(restricted="crypto_mining_abuse"), "guardrail.restricted"),
        (Reading(abusive=True), "guardrail.abuse"),
    ],
)
async def test_an_upset_message_is_declined_all_the_same_and_its_mood_is_kept(
    chat: ChatHarness, guarded: Reading, rule: str
) -> None:
    await chat.start()
    reply = await chat.say("a message", reading=feeling(guarded, frustration=0.9))
    assert reply.understanding is not None
    assert (reply.understanding.rule, reply.understanding.action_kind) == (rule, "Decline")
    assert await signal_turns(chat, reply) == {"frustration": 1}


async def test_a_topic_added_while_running_is_declined_and_the_mood_is_still_kept(
    chat: ChatHarness,
) -> None:
    async def new_rules() -> GuardrailRules:
        return NEW_RULES

    await chat.start()
    await chat.engine.guardrails.refresh(new_rules, timeout_s=1)
    reply = await chat.say("tips?", reading=feeling(Reading(restricted="betting"), frustration=0.9))
    assert reply.messages[0].text == NEW_RULES.topics[0].reply
    assert await signal_turns(chat, reply) == {"frustration": 1}


async def test_the_record_is_stored_with_the_turn_without_the_customers_words(
    chat: ChatHarness,
) -> None:
    await chat.start()
    reply = await chat.say("zebra nonsense", reading=feeling(wants("TOY_PAY"), frustration=0.9))
    async with chat.uow_factory() as uow:
        turns = await uow.turns.recent(ConversationId(reply.conversation_id), limit=10)
    stored = next(t.understanding for t in turns if t.turn_id == reply.turn_id)
    assert stored is not None
    assert stored["sentiment"] == {
        "config_version": CONFIG.version,
        "signals": [{"signal": "frustration", "confidence": 0.9, "repeated": False}],
    }


async def test_a_new_conversation_starts_with_no_count(chat: ChatHarness) -> None:
    await chat.start()
    await chat.say("pay", reading=feeling(wants("TOY_PAY"), frustration=0.9))
    await chat.start(new=True)
    reply = await chat.say("pay", reading=feeling(wants("TOY_PAY"), frustration=0.9))
    assert await signal_turns(chat, reply) == {"frustration": 1}


async def test_a_replayed_turn_counts_once(
    chat: ChatHarness, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A crash after the plan was stored: the redelivered turn runs the stored plan."""
    await chat.start()
    message = InboundMessage(channel="cli", user_key=CONTACT, channel_msg_id="once", text="pay")
    chat.reader.readings.append(feeling(wants("TOY_PAY"), frustration=0.9))

    class Crash(BaseException):
        pass

    async def crash(*_: object, **__: object) -> None:
        raise Crash

    with monkeypatch.context() as patched:
        patched.setattr(ConversationSession, "save", crash)
        with pytest.raises(Crash):
            await chat.engine.handle_turn(message)
    reply = await chat.engine.handle_turn(message)
    assert len(chat.reader.requests) == 1
    assert await signal_turns(chat, reply) == {"frustration": 1}


async def test_the_person_taking_over_sees_the_mood_line(
    frozen_clock: FrozenClock, seeded_ids: IdGenerator, tmp_path: Path
) -> None:
    graphs = _catalog(tmp_path / "graphs")
    async with chat_harness(frozen_clock, seeded_ids, graphs_dir=graphs) as chat:
        _, task = await _handed_off(chat)
        calm = await chat.tasks.show(task.task_id)
        assert isinstance(calm, TaskView)
        assert calm.mood is None
        for _ in range(2):
            await chat.say("any news?", reading=feeling(wants("TOY_LOOKUP"), frustration=0.9))
        upset = await chat.tasks.show(task.task_id)
        assert isinstance(upset, TaskView)
        assert upset.mood == "frustration (repeated)"


async def test_a_phrased_workflow_message_gets_the_hint_of_the_message_it_answers(
    chat: ChatHarness,
) -> None:
    class Recording:
        def __init__(self) -> None:
            self.scopes: list[PhrasingScope] = []

        async def phrase(self, message: RenderedMessage, scope: PhrasingScope) -> str:
            self.scopes.append(scope)
            return message.text

    recording = Recording()
    phraser = ConversationMessagePhraser(
        phraser=cast(Phraser, recording),
        uow_factory=chat.uow_factory,
        tenant_id="default",
        sentiment=CONFIG,
    )
    await chat.start()
    message = RenderedMessage(response_id="r", text="Text.")
    for reading in (feeling(wants("TOY_PAY"), dispute=0.9), wants("TOY_EXPLAIN")):
        reply = await chat.say("a message", reading=reading)
        assert reply.understanding is not None
        run = TraversalId(UUID(str(reply.understanding.target_traversal_id)))
        assert await phraser.phrase(run, message, TurnId(reply.turn_id)) == "Text."
    assert [s.tone for s in recording.scopes] == [(DISPUTE.tone,), ()]
