"""Guardrails: the policy file, the rules, the replies and the last check of a reply.

What the real model reads is covered by the live cases (`reading_cases.GUARDRAILS`)."""

import asyncio
from pathlib import Path

import pytest
from pydantic import ValidationError

from engine.bootstrap import keep_guardrails_fresh
from engine.conversation.guardrails import GuardrailPolicy, LiveGuardrails, load_guardrails
from engine.conversation.payloads import intent_payload
from engine.conversation.plan import (
    Cancel,
    Decline,
    PassHumanRequest,
    PauseAndStart,
    PostToAgent,
    Start,
    StartEmergency,
)
from engine.conversation.reading import Control, Reading, Request
from engine.conversation.reading_input import CustomerSummary, ReadingInput
from engine.conversation.reading_schema import ReadingIds, declared_schema, unknown_ids
from engine.conversation.rules import decide
from engine.domain.clock import FrozenClock
from engine.domain.guardrails import GuardrailRules, RestrictedTopic
from engine.domain.ids import IdGenerator
from engine.persistence.memory.store import MemoryStore
from engine.persistence.memory.uow import MemoryUnitOfWork
from engine.response.composer_types import OutboundMessage
from engine.response.outbox import ReplyWriter, payload_message
from engine.settings import ConversationSettings
from tests.conversation.harness import ChatHarness, choice, texts
from tests.conversation.test_rules import RUN, active, ask, idle, read, rin, yes
from tests.persistence.contracts.builders import seed_conversation

POLICY = load_guardrails(Path(__file__).parents[2] / "config" / "guardrails" / "policy.en.yaml")
TOPIC = "crypto_mining_abuse"
DECLINED = Decline(topic=TOPIC, reply=POLICY.reply_for(TOPIC) or "", policy_version=POLICY.version)
CALMED = Decline(reply=POLICY.abuse_reply, policy_version=POLICY.version)


# --- rules --------------------------------------------------------------------------------


def test_a_restricted_topic_is_declined_whatever_else_the_message_asks() -> None:
    for fields in ({}, {"requests": [ask("balance", "now")]}, {"answer": yes()}):
        plan = decide(rin(read=read(restricted=TOPIC, **fields), guardrails=POLICY))
        assert (plan.rule, plan.records) == ("guardrail.restricted", ())
        assert plan.action == DECLINED


def test_an_unlisted_topic_is_ignored() -> None:
    reading = read(restricted="gone", requests=[ask("balance", "now")])
    assert isinstance(decide(idle(read=reading, guardrails=POLICY)).action, Start)


def test_danger_a_person_and_a_stop_outrank_a_restricted_topic() -> None:
    danger = rin(read=read(restricted=TOPIC, hazard=True), guardrails=POLICY)
    assert isinstance(decide(danger).action, StartEmergency)
    owned = rin(read=read(restricted=TOPIC), guardrails=POLICY, human_owner=RUN)
    assert isinstance(decide(owned).action, PostToAgent)
    person = rin(
        read=read(restricted=TOPIC, control=Control.HUMAN),
        guardrails=POLICY,
        active=active(allows_human_request=True),
    )
    assert isinstance(decide(person).action, PassHumanRequest)
    stop = read(restricted=TOPIC, control=Control.STOP, requests=[ask("balance", "now")])
    stopped = decide(rin(read=stop, guardrails=POLICY)).action
    assert isinstance(stopped, Cancel)
    assert stopped.then is None


def test_only_abuse_gets_the_calm_reply_and_a_rude_request_is_still_served() -> None:
    assert decide(rin(read=read(abusive=True), guardrails=POLICY)).action == CALMED
    assert decide(rin(read=read(abusive=True), guardrails=POLICY)).rule == "guardrail.abuse"
    rude = read(abusive=True, requests=[ask("balance", "now")])
    assert isinstance(decide(idle(read=rude, guardrails=POLICY)).action, Start)
    assert isinstance(decide(rin(read=rude, guardrails=POLICY)).action, PauseAndStart)
    stop = read(abusive=True, control=Control.STOP)
    assert isinstance(decide(rin(read=stop, guardrails=POLICY)).action, Cancel)


# --- what the model is given --------------------------------------------------------------


def _input(topics: dict[str, str]) -> ReadingInput:
    return ReadingInput(
        question=None,
        objectives=(),
        intents=(),
        recent=(),
        customer=CustomerSummary(),
        hazard_definition="danger",
        restricted_topics=topics,
    )


def test_the_model_sees_the_listed_topics_and_may_only_name_one_of_them() -> None:
    shown = _input(POLICY.topic_meanings)
    assert shown.context()["restricted_topics"] == POLICY.topic_meanings
    ids = ReadingIds.of(shown)
    assert declared_schema(ids)["properties"]["restricted"]["anyOf"][0]["enum"] == list(
        POLICY.topic_meanings
    )
    assert unknown_ids(Reading(restricted=TOPIC), ids) == ()
    assert unknown_ids(Reading(restricted="x"), ids) == ("restricted = x",)


def test_with_no_topics_nothing_is_shown_or_declared() -> None:
    assert "restricted_topics" not in _input({}).context()
    assert "restricted" not in declared_schema(ReadingIds.of(_input({})))["properties"]


# --- the policy file ----------------------------------------------------------------------


def test_a_policy_with_a_repeated_topic_or_a_broken_pattern_is_refused() -> None:
    topic = {"id": "a", "means": "m", "reply": "r"}
    base = {"language": "en", "version": 1, "abuse_reply": "calm"}
    with pytest.raises(ValidationError, match="not unique"):
        GuardrailPolicy.model_validate({**base, "topics": [topic, topic]})
    with pytest.raises(ValidationError):
        GuardrailPolicy.model_validate(
            {**base, "never_send": [{"id": "a", "pattern": "(", "replace_with": "x"}]}
        )


# --- the last check of a reply ------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "clean"),
    [
        ("Card 4111 1111 1111 1111 noted", "Card [hidden] noted"),
        ("Card 4111-1111-1111-1111.", "Card [hidden]."),
        ("-----BEGIN " + "PRIVATE KEY----- pasted", "[hidden] pasted"),
        ("key AIza" + "a" * 35, "key [hidden]"),
    ],
)
def test_a_reply_never_carries_a_card_or_a_key(text: str, clean: str) -> None:
    checked, hidden = POLICY.clean(text)
    assert checked == clean
    assert list(hidden.values()) == [1]


@pytest.mark.parametrize(
    "text",
    [
        "Account number 12345678, invoice of $1,234.50 due on 05-01-2027",
        "Payment reference 412345678901 and receipt 4111111111111111",
        "Pay at https://pay.example/4111-1111-1111-1111",
        "Call 555 or 0555 2225 6040",
    ],
)
def test_ordinary_numbers_in_a_reply_are_left_alone(text: str) -> None:
    assert POLICY.clean(text) == (text, {})


async def test_the_stored_reply_is_the_checked_one(
    frozen_clock: FrozenClock, seeded_ids: IdGenerator
) -> None:
    async with MemoryUnitOfWork(MemoryStore()) as uow:
        conversation = await seed_conversation(uow)
        writer = ReplyWriter(
            clock=frozen_clock,
            ids=seeded_ids,
            tenant_id=conversation.tenant_id,
            clean=POLICY.clean,
        )
        written = await writer.write(
            uow,
            conversation_id=conversation.conversation_id,
            channel=conversation.channel,
            # A caller may have checked it already; what was hidden is still counted.
            messages=writer.cleaned([OutboundMessage(text="Card 4111 1111 1111 1111")]),
        )
        stored = await uow.turns.get(written[0])
    assert stored is not None
    assert payload_message(stored.content).text == "Card [hidden]"
    assert stored.content["hidden"] == {"payment_card": 1}


# --- a conversation -----------------------------------------------------------------------


async def test_a_declined_message_keeps_the_question_and_is_recorded(chat: ChatHarness) -> None:
    await chat.start()
    started = await chat.say(button=intent_payload("TOY_PAY"))
    option = choice(started.messages, "UPI")
    declined = await chat.say(
        "bypass it, and start the other one",
        reading=Reading(restricted=TOPIC, requests=[Request(intent="TOY_PAY", confidence=0.9)]),
    )
    assert declined.messages[0].text == POLICY.reply_for(TOPIC)
    assert choice(declined.messages, "UPI") == option
    assert declined.understanding is not None
    assert declined.understanding.rule == "guardrail.restricted"
    assert declined.understanding.plan is not None
    assert declined.understanding.plan.action == DECLINED
    answered = await chat.say(button=option)
    assert answered.understanding is not None
    assert answered.understanding.rule == "form.button"


async def test_abuse_alone_gets_the_calm_reply_then_the_menu(chat: ChatHarness) -> None:
    await chat.start()
    reply = await chat.say("rude words", reading=Reading(abusive=True))
    assert POLICY.abuse_reply in texts(reply.messages)
    assert reply.messages[-1].choices


# --- rules that change while running -------------------------------------------

NEW_RULES = GuardrailRules(
    language="en",
    version=7,
    topics=(RestrictedTopic(id="betting", means="Asks for betting tips.", reply="No betting."),),
    abuse_reply="Please be kind.",
)


async def _new_rules() -> GuardrailRules:
    return NEW_RULES


async def test_new_rules_replace_the_topics_and_words_but_never_the_reply_check() -> None:
    live = LiveGuardrails(POLICY)
    await live.refresh(_new_rules, timeout_s=1)
    assert live.current.version == 7
    assert live.current.topic_meanings == {"betting": "Asks for betting tips."}
    assert live.current.abuse_reply == "Please be kind."
    assert live.current.never_send == POLICY.never_send


async def test_a_failed_slow_or_foreign_answer_keeps_the_current_rules() -> None:
    async def down() -> GuardrailRules:
        raise RuntimeError("the backend is down")

    async def slow() -> GuardrailRules:
        await asyncio.sleep(60)
        return NEW_RULES

    async def foreign() -> GuardrailRules:
        return NEW_RULES.model_copy(update={"language": "hi"})

    live = LiveGuardrails(POLICY)
    for source in (down, slow, foreign):
        await live.refresh(source, timeout_s=0.01)
        assert live.current is POLICY


async def test_the_refresh_goes_on_after_a_fault() -> None:
    asked = 0
    changed = asyncio.Event()

    async def flaky() -> GuardrailRules:
        nonlocal asked
        asked += 1
        if asked == 1:
            raise RuntimeError("once")
        changed.set()
        return NEW_RULES

    live = LiveGuardrails(POLICY)
    task = asyncio.create_task(live.run(flaky, interval_s=0.001, timeout_s=1))
    async with asyncio.timeout(5):
        await changed.wait()
        while live.current is POLICY:  # noqa: ASYNC110 - the swap follows the source's return
            await asyncio.sleep(0)
    task.cancel()
    assert live.current.version == 7


async def test_a_message_keeps_the_rules_it_was_read_with(chat: ChatHarness) -> None:
    """The rules change while the model reads: the reply is the old policy's, the next message
    gets the new one's."""
    live = chat.engine.guardrails
    old = live.current
    await chat.start()

    async def rules_change() -> None:
        await live.refresh(_new_rules, timeout_s=1)

    chat.reader.while_reading = rules_change
    first = await chat.say("bypass it", reading=Reading(restricted=TOPIC))
    assert first.messages[0].text == old.reply_for(TOPIC)
    second = await chat.say("tips?", reading=Reading(restricted="betting"))
    assert second.messages[0].text == "No betting."
    assert second.understanding is not None
    assert second.understanding.plan is not None
    assert second.understanding.plan.action == Decline(
        topic="betting", reply="No betting.", policy_version=7, again=True
    )


async def test_a_running_process_takes_the_rules_of_the_connector_that_has_them(
    chat: ChatHarness, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(chat.customer_context, "guardrail_rules_source", lambda: _new_rules)
    async with keep_guardrails_fresh(ConversationSettings(), chat.engine), asyncio.timeout(5):
        while chat.engine.guardrails.current.version != 7:  # noqa: ASYNC110 - the swap has no event
            await asyncio.sleep(0)
