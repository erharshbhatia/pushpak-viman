"""First-reply ordering across conversation opening and worker recovery."""

from collections.abc import Sequence
from datetime import timedelta
from uuid import UUID

import pytest

from engine.channels.port import Delivered, DeliveryResult
from engine.domain.clock import FrozenClock
from engine.domain.conversation import Conversation, ConversationId
from engine.domain.ids import IdGenerator
from engine.persistence.memory.store import MemoryStore
from engine.persistence.memory.uow import MemoryUnitOfWork
from engine.response.composer_types import OutboundMessage
from engine.response.outbox import OutboxDelivery, ReplyWriter, payload_message
from tests.persistence.contracts.builders import seed_conversation


async def test_opening_keeps_its_order_when_a_recovery_write_started_earlier(
    frozen_clock: FrozenClock, seeded_ids: IdGenerator, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = MemoryStore()
    async with MemoryUnitOfWork(store) as uow:
        conversation = await seed_conversation(uow)
        await uow.commit()
    writer = ReplyWriter(clock=frozen_clock, ids=seeded_ids, tenant_id=conversation.tenant_id)
    welcome = "Hello, welcome to Akasha Compute support!"
    business_reply = "Which invoice would you like to view?"
    conv_id = conversation.conversation_id
    channel = conversation.channel

    async with MemoryUnitOfWork(store) as recovery:
        find_outbound = recovery.turns.has_outbound

        async def opening_wins(conversation_id: ConversationId) -> bool:
            # The opening commits while recovery is waiting to check for a first reply.
            frozen_clock.advance(timedelta(seconds=1))
            async with MemoryUnitOfWork(store) as opening:
                await writer.write(
                    opening,
                    conversation_id=conversation_id,
                    channel=channel,
                    messages=[OutboundMessage(text=welcome, welcome_length=len(welcome))],
                    welcome_only=True,
                )
                await opening.commit()
            return await find_outbound(conversation_id)

        monkeypatch.setattr(recovery.turns, "has_outbound", opening_wins)
        await writer.write(
            recovery,
            conversation_id=conv_id,
            channel=channel,
            messages=[OutboundMessage(text=business_reply)],
            recovery_welcome=welcome,
        )
        await recovery.commit()

    async with MemoryUnitOfWork(store) as uow:
        turns = await uow.turns.recent(conv_id, limit=5)
        outbox = await uow.outbox.claim_pending(channel=channel, now=frozen_clock.now(), limit=5)

    assert [payload_message(turn.content).text for turn in reversed(turns)] == [
        welcome,
        business_reply,
    ]
    assert [payload_message(row.payload).text for row in outbox] == [welcome, business_reply]


class _RecordingChannel:
    name = "cli"

    def __init__(self) -> None:
        self.delivered: list[str] = []

    async def deliver(self, conversation_id: UUID, message: OutboundMessage) -> DeliveryResult:
        self.delivered.append(message.text)
        return Delivered()


async def _conversation_with_replies(
    store: MemoryStore, writer: ReplyWriter, *texts: str
) -> Conversation:
    async with MemoryUnitOfWork(store) as uow:
        conversation = await seed_conversation(uow)
        await writer.write(
            uow,
            conversation_id=conversation.conversation_id,
            channel=conversation.channel,
            messages=[OutboundMessage(text=text) for text in texts],
            dedupe_prefix="turn",
        )
        await uow.commit()
    return conversation


async def test_a_prepare_hook_sees_the_due_replies_outside_the_unit_of_work_then_they_go_out(
    frozen_clock: FrozenClock, seeded_ids: IdGenerator
) -> None:
    store = MemoryStore()
    writer = ReplyWriter(clock=frozen_clock, ids=seeded_ids, tenant_id="t1")
    conversation = await _conversation_with_replies(store, writer, "First", "Second")
    channel = _RecordingChannel()
    channel.name = conversation.channel
    prepared: list[tuple[UUID, str, str | None]] = []

    async def prepare(replies: Sequence[tuple[UUID, OutboundMessage]]) -> None:
        # The rows were let go: another worker could claim them while a model is asked.
        async with MemoryUnitOfWork(store) as other:
            free = await other.outbox.claim_pending(
                channel=conversation.channel, now=frozen_clock.now(), limit=5
            )
        assert len(free) == 2
        prepared.extend((cid, message.text, message.delivery_key) for cid, message in replies)

    outbox = OutboxDelivery(
        uow_factory=lambda: MemoryUnitOfWork(store),
        clock=frozen_clock,
        channel=channel,
        prepare=prepare,
    )
    assert await outbox.deliver_pending() == 2
    assert prepared == [
        (conversation.conversation_id, "First", "turn:0"),
        (conversation.conversation_id, "Second", "turn:1"),
    ]
    assert channel.delivered == ["First", "Second"]
    assert await outbox.deliver_pending() == 0
    assert len(prepared) == 2


async def test_a_reply_that_became_due_during_prepare_waits_for_the_next_pass(
    frozen_clock: FrozenClock, seeded_ids: IdGenerator
) -> None:
    store = MemoryStore()
    writer = ReplyWriter(clock=frozen_clock, ids=seeded_ids, tenant_id="t1")
    conversation = await _conversation_with_replies(store, writer, "First")
    channel = _RecordingChannel()
    channel.name = conversation.channel
    passes: list[list[str]] = []

    async def prepare(replies: Sequence[tuple[UUID, OutboundMessage]]) -> None:
        passes.append([message.text for _, message in replies])
        if len(passes) == 1:
            async with MemoryUnitOfWork(store) as uow:
                await writer.write(
                    uow,
                    conversation_id=conversation.conversation_id,
                    channel=conversation.channel,
                    messages=[OutboundMessage(text="Late")],
                    dedupe_prefix="later",
                )
                await uow.commit()

    outbox = OutboxDelivery(
        uow_factory=lambda: MemoryUnitOfWork(store),
        clock=frozen_clock,
        channel=channel,
        prepare=prepare,
    )
    assert await outbox.deliver_pending() == 1
    assert channel.delivered == ["First"]
    assert await outbox.deliver_pending() == 1
    assert channel.delivered == ["First", "Late"]
    assert passes == [["First"], ["Late"]]
