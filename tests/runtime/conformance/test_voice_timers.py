"""A timer-to-agent pattern through the real runtime and Kafka outbox."""

from datetime import timedelta
from pathlib import Path
from uuid import UUID

import pytest

from engine.bootstrap import build_outbox_delivery
from engine.channels.kafka.delivery import KafkaDelivery
from engine.domain.outcome import Handoff, Waiting
from engine.domain.turn import Turn
from engine.runtime.port import Started, StartRequest
from tests.channels.kafka.test_delivery import FakeProducer, _gateway, _inbound
from tests.runtime.conftest import HarnessFactory

VOICE_TIMER = Path(__file__).parents[1] / "fixtures" / "voice_timer"
WAIT_INPUT = str(UUID(int=21))
NEWER_INPUT = str(UUID(int=22))
AGENT_INPUT = str(UUID(int=23))


@pytest.mark.parametrize("redial", [False, True])
@pytest.mark.parametrize("direct_transfer", [False, True])
async def test_timer_replies_use_the_input_that_opened_the_wait(
    make_harness: HarnessFactory, *, redial: bool, direct_transfer: bool
) -> None:
    async with make_harness(graphs_dir=VOICE_TIMER) as first:
        gateway = _gateway(first.container)
        accepted = await gateway.accept(_inbound("VOICE"))
        conversation_id = accepted.conversation.conversation_id
        started = await first.runtime.start_traversal(
            StartRequest(
                graph="voice_timer@1",
                case_id=await first.open_case(),
                turn=Turn(id=accepted.turn.turn_id, text="I need help"),
                origin_conversation_id=conversation_id,
            )
        )
        assert isinstance(started, Started)
        tid = started.traversal_id
        answer = await gateway.accept(_inbound("VOICE", message=WAIT_INPUT))
        waiting = await first.runtime.deliver_turn(
            tid, Turn(id=answer.turn.turn_id, button="no" if direct_transfer else "yes")
        )
        assert isinstance(waiting, Waiting)
        state = await first.traversal(tid)
        assert state.active_turn is None
        assert state.last_input_turn_id == answer.turn.turn_id

    async with make_harness(graphs_dir=VOICE_TIMER, owner="next-worker") as second:
        assert (await second.advance(timedelta(seconds=2))).timers_fired == 1
        gateway = _gateway(second.container)
        latest = await gateway.accept(
            _inbound("VOICE", message=NEWER_INPUT, call_id="room-two" if redial else "voice-room-1")
        )
        assert latest.conversation.conversation_id == conversation_id
        producer = FakeProducer()
        channel = KafkaDelivery(
            name="voice",
            uow_factory=second.container.uow_factory,
            producer=producer,
            topic="turn.outbound",
            clock=second.clock,
            spoken=True,
        )
        delivery = build_outbox_delivery(second.container, channel)
        assert await delivery.deliver_pending() == 1
        if redial:
            assert not producer.sent
            return

        (reply,) = producer.bodies()
        assert reply["inReplyTo"] == WAIT_INPUT
        if direct_transfer:
            assert reply["voice"] == {"transferTo": "COMMERCIAL"}
            return

        assert "Talk to an agent" in str(reply["content"])
        assert "voice" not in reply
        agent = await gateway.accept(_inbound("VOICE", message=AGENT_INPUT))
        handed_off = await second.runtime.deliver_turn(
            tid, Turn(id=agent.turn.turn_id, button="AGENT")
        )
        assert isinstance(handed_off, Handoff)
        assert await delivery.deliver_pending() == 1
        transfer = producer.bodies()[-1]
        assert transfer["inReplyTo"] == AGENT_INPUT
        assert transfer["voice"] == {"transferTo": "COMMERCIAL"}
