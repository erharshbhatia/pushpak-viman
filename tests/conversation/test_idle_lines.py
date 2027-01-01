"""One gentle line: while the customer is away, timers send
at most one line, a paused request's own expiry line never reaches the chat, and nothing that
just ended or is queued is offered then."""

from collections.abc import AsyncIterator
from datetime import timedelta

import pytest

from engine.conversation.payloads import intent_payload
from engine.conversation.reading import Reading, Request, When
from engine.domain.clock import FrozenClock
from engine.domain.ids import IdGenerator
from tests.conversation.harness import ChatHarness, chat_harness, texts

PAY_EXPIRED = "I've closed this payment because there was no reply."
IDLE = "I'm here whenever you need me. Just write a message."


@pytest.fixture
async def chat(frozen_clock: FrozenClock, seeded_ids: IdGenerator) -> AsyncIterator[ChatHarness]:
    async with chat_harness(frozen_clock, seeded_ids) as harness:
        yield harness


def wants(intent: str, when: When, quote: str | None = None) -> Reading:
    return Reading(requests=[Request(intent=intent, when=when, when_quote=quote, confidence=0.9)])


async def test_a_paused_requests_expiry_line_never_reaches_the_chat(chat: ChatHarness) -> None:
    await chat.start()
    await chat.say(button=intent_payload("TOY_PAY"))
    await chat.advance(timedelta(minutes=30))
    switched = await chat.say("explain it now", reading=wants("TOY_EXPLAIN", When.NOW))
    assert "Is that clear?" in texts(switched.messages)
    await chat.delivered()
    await chat.advance(timedelta(minutes=31))  # the paused payment's question expires
    assert await chat.delivered() == []


async def test_a_request_that_ends_quietly_on_a_timer_gets_one_plain_line(
    chat: ChatHarness,
) -> None:
    await chat.start()
    await chat.say(button=intent_payload("TOY_EXPLAIN"))
    await chat.delivered()
    await chat.advance(timedelta(minutes=61))  # toy_explain's expiry ends with no message
    assert texts(await chat.delivered()) == IDLE


async def test_a_timed_out_request_that_said_its_own_line_is_not_followed_by_an_offer(
    chat: ChatHarness,
) -> None:
    await chat.start()
    await chat.say(button=intent_payload("TOY_PAY"))
    noted = await chat.say(
        "also explain it after this", reading=wants("TOY_EXPLAIN", When.AFTER, "after this")
    )
    assert noted.understanding is not None
    assert noted.understanding.rule == "request.after"
    await chat.delivered()
    await chat.advance(timedelta(minutes=61))
    sent = await chat.delivered()
    assert len(sent) == 1
    assert PAY_EXPIRED in texts(sent)


async def test_nothing_that_ended_in_the_same_tick_is_offered(chat: ChatHarness) -> None:
    await chat.start()
    await chat.say(button=intent_payload("TOY_PAY"))
    await chat.say("explain it now", reading=wants("TOY_EXPLAIN", When.NOW))
    await chat.delivered()
    await chat.advance(timedelta(minutes=61))  # both questions expire together
    sent = texts(await chat.delivered())
    assert "earlier request" not in sent
    assert "another request earlier" not in sent
    assert PAY_EXPIRED not in sent
