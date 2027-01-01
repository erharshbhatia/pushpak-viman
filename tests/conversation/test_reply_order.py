"""What the conversation says before it hands the turn to a run is delivered before
the run's own messages (outbox rows go out in write order; a run writes at each visit
checkpoint, before the turn's save)."""

from collections.abc import AsyncIterator

import pytest

from engine.conversation.payloads import intent_payload
from engine.conversation.reading import Control, Reading, Request, When
from engine.domain.clock import FrozenClock
from engine.domain.ids import IdGenerator
from tests.conversation.harness import ChatHarness, chat_harness

EXPLANATION = "Here is the explanation."


@pytest.fixture
async def chat(frozen_clock: FrozenClock, seeded_ids: IdGenerator) -> AsyncIterator[ChatHarness]:
    async with chat_harness(frozen_clock, seeded_ids) as harness:
        yield harness


async def test_a_line_said_before_a_start_is_delivered_before_the_run_speaks(
    chat: ChatHarness,
) -> None:
    await chat.start()
    await chat.say(button=intent_payload("TOY_PAY"))
    await chat.delivered()
    reading = Reading(
        control=Control.STOP,
        wants=True,
        requests=[Request(intent="TOY_EXPLAIN", when=When.NOW, confidence=0.9)],
    )
    reply = await chat.say("don't want to pay, explain instead", reading=reading)
    delivered = [m.text for m in await chat.delivered()]
    assert EXPLANATION in delivered
    run_first = delivered.index(EXPLANATION)
    assert run_first > 0, delivered  # the conversation's own line came first
    assert delivered[0] == "Of course, let me help you with that."  # the acknowledgement
    # Each message once: the save found the early-written lines by their keys.
    assert len(delivered) == len(set(delivered))
    # The sync reply is in the same order as the delivery.
    assert [m.text for m in reply.messages] == delivered
