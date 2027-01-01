"""The value reading end to end: a workflow started from typed text
takes a value it reads from the message, found by code and picked by the value reading, once,
and says which value it used (masked when personal); no candidate means no model call; an
unclear pick keeps nothing; with the switch off nothing is read."""

from collections.abc import AsyncIterator

import pytest

from engine.conversation.reading import Reading, Request
from engine.conversation.value_reading import ValueAnswer, ValueReading
from engine.domain.clock import FrozenClock
from engine.domain.ids import IdGenerator
from tests.conversation.harness import ChatHarness, chat_harness, texts

PAY = Reading(requests=[Request(intent="TOY_PAY", confidence=0.9)])
KEY = "toy_pay/read_ref#payer_ref"


@pytest.fixture
async def reading(frozen_clock: FrozenClock, seeded_ids: IdGenerator) -> AsyncIterator[ChatHarness]:
    async with chat_harness(frozen_clock, seeded_ids) as harness:
        yield harness


def pick(name: str, quote: str = "123456") -> ValueReading:
    return ValueReading(answers=[ValueAnswer(candidate="c1", input=name, quote=quote)])


async def test_a_picked_value_is_used_and_never_said(reading: ChatHarness) -> None:
    await reading.start()
    reading.values.readings.append(pick("payer_ref"))
    reply = await reading.say("I want to pay, ref 123456", reading=PAY)
    said = texts(reply.messages)
    assert "Using:" not in said
    assert "3456" not in said
    (request,) = reading.values.requests
    assert [(c.words, [i.name for i in c.inputs]) for c in request.candidates] == [
        ("123456", ["payer_ref"])
    ]
    assert request.timeout_s == 8.0  # the start limit
    assert reply.understanding is not None
    assert reply.understanding.placement is not None
    assert [a.key for a in reply.understanding.placement.answers] == [KEY]


async def test_no_candidate_no_model_call(reading: ChatHarness) -> None:
    await reading.start()
    reply = await reading.say("I want to pay", reading=PAY)
    assert reading.values.requests == []
    assert not any(t.startswith("Using:") for t in texts(reply.messages))


@pytest.mark.parametrize("answer", ["unclear", "none"])
async def test_unclear_or_none_keeps_nothing(reading: ChatHarness, answer: str) -> None:
    await reading.start()
    reading.values.readings.append(pick(answer))
    reply = await reading.say("I want to pay, ref 123456", reading=PAY)
    assert not any(t.startswith("Using:") for t in texts(reply.messages))
    assert reply.understanding is not None
    assert reply.understanding.placement is not None
    assert reply.understanding.placement.dropped == [f"value.c1:{answer}"]


async def test_no_answer_in_time_keeps_nothing(reading: ChatHarness) -> None:
    await reading.start()
    reading.values.readings.append(None)
    reply = await reading.say("I want to pay, ref 123456", reading=PAY)
    assert not any(t.startswith("Using:") for t in texts(reply.messages))
