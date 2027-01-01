"""Replies to the customer: outbound turns + outbox rows, and the delivery loop.

`ReplyWriter` records each reply as an outbound `turn` and an `outbox` row in the caller's
unit of work (the one that also saves the conversation state, or the runtime's final
checkpoint for background outcomes), so a reply is never recorded without its delivery entry.
`OutboxDelivery` claims due rows of a channel (`SKIP LOCKED`), delivers them in order, and
marks them delivered, or failed with a backoff (dead after `max_attempts`).

A channel that says replies in the customer's language gives the loop a `prepare`
hook. A model call must not run inside a unit of work, so a pass then has three steps: look
at the due rows and let go of them, prepare them, claim again and deliver the rows it looked
at (a row that became due in between waits for the next pass).
"""

from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import timedelta
from uuid import UUID

from engine.channels.port import ChannelDelivery, Delivered
from engine.domain.clock import Clock
from engine.domain.contact import ContactChannel
from engine.domain.conversation import (
    ConversationId,
    OutboxMessage,
    OutboxStatus,
    TurnDirection,
    TurnRecord,
)
from engine.domain.ids import IdGenerator
from engine.domain.turn import TurnId
from engine.domain.values import JsonValue
from engine.observability.logging import get_logger
from engine.persistence.ports.uow import UnitOfWork, UnitOfWorkFactory
from engine.response.composer_types import OutboundMessage

log = get_logger(__name__)


def message_payload(message: OutboundMessage) -> dict[str, JsonValue]:
    dumped: dict[str, JsonValue] = message.model_dump(mode="json")
    payload: dict[str, JsonValue] = {"message": dumped}
    if message.welcome_length:
        payload["welcome_length"] = message.welcome_length
    if message.hidden:
        payload["hidden"] = {**message.hidden}
    if message.voice_reply_turn_id is not None:
        payload["voice_reply_turn_id"] = str(message.voice_reply_turn_id)
    if message.asynchronous_voice_reply:
        payload["asynchronous_voice_reply"] = True
    return payload


def payload_message(payload: Mapping[str, JsonValue]) -> OutboundMessage:
    message = OutboundMessage.model_validate(payload["message"])
    length = payload.get("welcome_length")
    if isinstance(length, int) and 0 < length <= len(message.text):
        message = message.model_copy(update={"welcome_length": length})
    voice_reply_turn = payload.get("voice_reply_turn_id")
    if isinstance(voice_reply_turn, str):
        message = message.model_copy(update={"voice_reply_turn_id": TurnId(UUID(voice_reply_turn))})
    if payload.get("asynchronous_voice_reply") is True:
        message = message.model_copy(update={"asynchronous_voice_reply": True})
    return message


class ReplyWriter:
    def __init__(
        self,
        *,
        clock: Clock,
        ids: IdGenerator,
        tenant_id: str,
        first_reply_prefix: Callable[[ConversationId], str | None] | None = None,
        clean: Callable[[str], tuple[str, dict[str, int]]] | None = None,
    ) -> None:
        self._clean = clean
        self._clock = clock
        self._ids = ids
        self._tenant_id = tenant_id
        self._first_reply_prefix = first_reply_prefix

    def cleaned(self, messages: Sequence[OutboundMessage]) -> list[OutboundMessage]:
        """The messages with their text through the last check: what is stored and
        what the caller is handed back are the same words. Checking one again changes nothing."""
        clean = self._clean
        if clean is None:
            return list(messages)
        checked: list[OutboundMessage] = []
        for message in messages:
            text, hidden = clean(message.text)
            if hidden:
                message = message.model_copy(update={"text": text, "hidden": hidden})
            checked.append(message)
        return checked

    async def write(
        self,
        uow: UnitOfWork,
        *,
        conversation_id: ConversationId,
        channel: str,
        messages: Sequence[OutboundMessage],
        dedupe_prefix: str | None = None,
        recovery_welcome: str | None = None,
        welcome_only: bool = False,
        originating_turn_id: TurnId | None = None,
        asynchronous: bool = False,
    ) -> list[TurnId]:
        """One outbound turn and one outbox row per message, in order. `dedupe_prefix` (the
        inbound turn id) makes a re-run of the same turn enqueue nothing new; a message that
        carries its own `delivery_key` (enqueued by the runtime's checkpoint) is
        keyed by it instead."""
        written: list[TurnId] = []
        messages = self.cleaned(messages)
        prefix = None
        if messages:
            has_outbound = await uow.turns.has_outbound(conversation_id)
            if not has_outbound:
                # A checkpoint recovery and an explicit open can run in different workers.
                await uow.turns.lock_outbound(conversation_id)
                has_outbound = await uow.turns.has_outbound(conversation_id)
            if has_outbound:
                if welcome_only:
                    return []
            else:
                prefix = (
                    self._first_reply_prefix(conversation_id) if self._first_reply_prefix else None
                ) or recovery_welcome
        # The feed and delivery queue sort by time, so timestamp replies after the first write
        # has been decided.
        now = self._clock.now()
        voice_turn_id = None
        if messages and originating_turn_id is not None:
            inbound = await uow.turns.get(originating_turn_id)
            if inbound is not None and inbound.conversation_id == conversation_id:
                meta = inbound.content.get("meta")
                if isinstance(meta, dict) and meta.get("channel") == ContactChannel.VOICE:
                    voice_turn_id = inbound.turn_id
        for index, message in enumerate(messages):
            key = message.delivery_key or (
                f"{dedupe_prefix}:{index}" if dedupe_prefix is not None else None
            )
            recorded = await uow.outbox.get_by_dedupe_key(self._tenant_id, key) if key else None
            if recorded is not None:
                # Already recorded (a re-run of the same reply): keep the original turn.
                written.append(recorded.turn_id)
                continue
            if prefix is not None:
                welcome = f"{prefix}\n\n" if message.text else prefix
                message = message.model_copy(
                    update={"text": welcome + message.text, "welcome_length": len(welcome)}
                )
                prefix = None
            if voice_turn_id is not None:
                message = message.model_copy(
                    update={
                        "voice_reply_turn_id": voice_turn_id,
                        "asynchronous_voice_reply": asynchronous,
                    }
                )
            turn_id = TurnId(self._ids.new())
            payload = message_payload(message)
            await uow.turns.insert_outbound(
                TurnRecord(
                    turn_id=turn_id,
                    tenant_id=self._tenant_id,
                    conversation_id=conversation_id,
                    channel=channel,
                    direction=TurnDirection.OUT,
                    content=payload,
                    created_at=now,
                )
            )
            await uow.outbox.enqueue(
                OutboxMessage(
                    outbox_id=self._ids.new(),
                    tenant_id=self._tenant_id,
                    conversation_id=conversation_id,
                    turn_id=turn_id,
                    channel=channel,
                    dedupe_key=key or str(turn_id),
                    payload=payload,
                    status=OutboxStatus.PENDING,
                    attempts=0,
                    next_attempt_at=now,
                    created_at=now,
                )
            )
            written.append(turn_id)
        return written


@dataclass(frozen=True, slots=True, kw_only=True)
class DeliverySettings:
    batch_size: int = 20
    retry_after: timedelta = timedelta(seconds=5)
    max_attempts: int = 5


type PrepareReplies = Callable[[Sequence[tuple[UUID, OutboundMessage]]], Awaitable[None]]
"""Gets the replies about to be delivered (conversation id, message with its outbox key as
`delivery_key`), outside any unit of work. Must not raise."""


class OutboxDelivery:
    def __init__(
        self,
        *,
        uow_factory: UnitOfWorkFactory,
        clock: Clock,
        channel: ChannelDelivery,
        settings: DeliverySettings | None = None,
        prepare: PrepareReplies | None = None,
    ) -> None:
        self._uow_factory = uow_factory
        self._clock = clock
        self._channel = channel
        self._settings = settings or DeliverySettings()
        self._prepare = prepare

    async def deliver_pending(self) -> int:
        """Deliver every due row of the channel; returns how many were delivered."""
        delivered = 0
        while True:
            count = await self._deliver_batch()
            delivered += count
            if count < self._settings.batch_size:
                return delivered

    async def _deliver_batch(self) -> int:
        prepared: frozenset[UUID] | None = None
        if self._prepare is not None:
            # Leaving the unit of work without a commit releases the claimed rows.
            async with self._uow_factory() as uow:
                seen = await uow.outbox.claim_pending(
                    channel=self._channel.name,
                    now=self._clock.now(),
                    limit=self._settings.batch_size,
                )
            if not seen:
                return 0
            await self._prepare([(row.conversation_id, _message(row)) for row in seen])
            prepared = frozenset(row.outbox_id for row in seen)
        async with self._uow_factory() as uow:
            rows = await uow.outbox.claim_pending(
                channel=self._channel.name, now=self._clock.now(), limit=self._settings.batch_size
            )
            done = 0
            for row in rows:
                if prepared is not None and row.outbox_id not in prepared:
                    continue
                await self._deliver_one(uow, row)
                done += 1
            await uow.commit()
        return done

    async def _deliver_one(self, uow: UnitOfWork, row: OutboxMessage) -> None:
        message = _message(row)
        result = await self._channel.deliver(row.conversation_id, message)
        now = self._clock.now()
        if isinstance(result, Delivered):
            await uow.outbox.mark_delivered(
                row.outbox_id, now=now, provider_msg_id=result.provider_msg_id
            )
            return
        final = not result.retryable or row.attempts + 1 >= self._settings.max_attempts
        log.warning("outbox.delivery_failed", outbox_id=str(row.outbox_id), final=final)
        await uow.outbox.mark_failed(
            row.outbox_id,
            error=result.error,
            retry_at=None if final else now + self._settings.retry_after,
        )


def _message(row: OutboxMessage) -> OutboundMessage:
    # The row's dedupe key identifies the reply across retries; channels that need a stable
    # id derive it from `delivery_key`.
    return payload_message(row.payload).model_copy(update={"delivery_key": row.dedupe_key})


def reply_messages(turns: Sequence[TurnRecord]) -> list[OutboundMessage]:
    return [payload_message(turn.content) for turn in turns]


def outbound_ids(ids: Sequence[UUID]) -> list[str]:
    return [str(i) for i in ids]
