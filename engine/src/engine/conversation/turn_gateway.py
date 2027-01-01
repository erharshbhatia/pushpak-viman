"""The turn gateway: normalize, dedupe, conversation lease, coalescing.

1. Accept: find or create the contact and its open conversation, and insert the inbound turn
   deduplicated on the provider message id. A duplicate is reported, never
   processed twice.
2. Lease: one writer per conversation, a compare-and-set on
   `conversation_state`. A turn arriving while another worker holds the lease stays queued
   (`processed_at IS NULL`); the holder drains it before releasing.
3. Coalesce: consecutive free-text turns that arrived within the window are handled as one.
   Voice turns from different calls are handled separately.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from uuid import UUID

from engine.domain.clock import Clock
from engine.domain.contact import Contact, ContactChannel, ContactId
from engine.domain.conversation import (
    ContactInfo,
    Conversation,
    ConversationId,
    ConversationOwner,
    ConversationState,
    ConversationStateRecord,
    ConversationStatus,
    TurnDirection,
    TurnRecord,
)
from engine.domain.ids import IdGenerator
from engine.domain.turn import TurnId
from engine.domain.values import JsonValue
from engine.persistence.ports.errors import NotFound
from engine.persistence.ports.results import Created
from engine.persistence.ports.uow import UnitOfWork, UnitOfWorkFactory

MAX_PENDING = 20
_VERIFIED_CHANNEL_SESSION = "verifiedChannelSessionId"


class ChannelSessionMismatch(ValueError):
    """Trusted channel messages for one session disagree on the sender."""


@dataclass(frozen=True, slots=True, kw_only=True)
class InboundMessage:
    """A normalized inbound message from any channel adapter."""

    channel: str
    """Channel adapter name (`cli`, `webchat`, …)."""
    user_key: str
    """The channel's user identifier (a phone number for the CLI and messaging); PII."""
    channel_msg_id: str
    """Provider message id: the dedupe key (a retried delivery carries the same id)."""
    text: str | None = None
    button: str | None = None
    metadata: Mapping[str, JsonValue] = field(default_factory=dict)
    """Channel facts kept on the inbound turn's content under `meta` (ids a reply needs)."""
    contact_channel: str | None = None
    """The contact identity's channel (`ContactChannel` value) when it is not `channel`
    uppercased (a channel name that differs from the platform it serves)."""
    mobile: str | None = None
    """The customer's mobile number when the channel knows it but its user key is not it
    (web chat); `conversation.contact.mobile` resolves to it; PII."""
    verified_channel_session_id: UUID | None = None
    """An opaque session from trusted channel ingress, separate from ordinary adapter metadata."""
    channel_received_at: datetime | None = None
    """The trusted ingress clock used to order separate channel sessions."""
    alternate_user_key: str | None = None
    """Another form of the same channel identity, verified by the channel adapter."""
    trace: Mapping[str, str | int | float | bool | None] = field(default_factory=dict)
    """Channel ids and timings for the turn's span and logs only (a call id, the platform's
    message and correlation ids, the delivery attempt). Never personal data, never stored."""


@dataclass(frozen=True, slots=True, kw_only=True)
class Accepted:
    conversation: Conversation
    turn: TurnRecord
    created: bool
    """False for a duplicate delivery (the stored turn is returned)."""


@dataclass(frozen=True, slots=True, kw_only=True)
class GatewaySettings:
    tenant_id: str
    lease_ttl: timedelta
    coalesce_window: timedelta


class TurnGateway:
    def __init__(
        self,
        *,
        uow_factory: UnitOfWorkFactory,
        clock: Clock,
        ids: IdGenerator,
        settings: GatewaySettings,
    ) -> None:
        self._uow_factory = uow_factory
        self._clock = clock
        self._ids = ids
        self._settings = settings

    async def open_conversation(
        self, *, channel: str, user_key: str, new: bool = False
    ) -> Conversation:
        """The contact's open conversation, created if needed; `new` closes the open one
        first (a customer starting over, `rengine chat --new`)."""
        async with self._uow_factory() as uow:
            conversation = await self._open(uow, channel=channel, user_key=user_key, new=new)
            await uow.commit()
        return conversation

    async def accept(self, message: InboundMessage) -> Accepted:
        now = self._clock.now()
        async with self._uow_factory() as uow:
            original = await uow.turns.find_inbound(
                self._settings.tenant_id, message.channel, message.channel_msg_id
            )
            if original is not None:
                conversation = await uow.conversations.get(original.conversation_id)
                if conversation is None:
                    raise NotFound(f"conversation {original.conversation_id} does not exist")
                if message.verified_channel_session_id is not None:
                    await self._check_channel_sender(
                        uow,
                        conversation,
                        ContactChannel(message.contact_channel or message.channel.upper()),
                        message.user_key,
                        message.alternate_user_key,
                    )
                return Accepted(conversation=conversation, turn=original, created=False)
            conversation = await self._open(
                uow,
                channel=message.channel,
                user_key=message.user_key,
                new=False,
                contact_channel=message.contact_channel,
                channel_session_id=message.verified_channel_session_id,
                channel_received_at=message.channel_received_at,
                alternate_user_key=message.alternate_user_key,
            )
            content: dict[str, JsonValue] = {"text": message.text, "button": message.button}
            if message.metadata:
                content["meta"] = dict(message.metadata)
            if message.verified_channel_session_id is not None:
                content[_VERIFIED_CHANNEL_SESSION] = str(message.verified_channel_session_id)
            record = TurnRecord(
                turn_id=TurnId(self._ids.new()),
                tenant_id=self._settings.tenant_id,
                conversation_id=conversation.conversation_id,
                channel=message.channel,
                direction=TurnDirection.IN,
                content=content,
                created_at=now,
                channel_msg_id=message.channel_msg_id,
            )
            inserted = await uow.turns.insert_inbound(record)
            if (
                isinstance(inserted, Created)
                and message.mobile is not None
                and message.mobile != message.user_key
            ):
                await uow.conversation_states.set_contact_phone(
                    conversation.conversation_id, message.mobile, verified=True
                )
            await uow.conversations.touch(conversation.conversation_id, last_turn_at=now)
            await uow.commit()
        return Accepted(
            conversation=conversation,
            turn=inserted.value,
            created=isinstance(inserted, Created),
        )

    def lease_token(self, owner: str) -> str:
        """A lease owner unique to one drain of this process."""
        return f"{owner}:{self._ids.new().hex[-12:]}"

    async def acquire(
        self, conversation_id: ConversationId, *, owner: str
    ) -> ConversationStateRecord | None:
        """Take the conversation lease, or None while another worker holds it."""
        now = self._clock.now()
        async with self._uow_factory() as uow:
            record = await uow.conversation_states.acquire_lease(
                conversation_id, owner=owner, until=now + self._settings.lease_ttl, now=now
            )
            await uow.commit()
        return record

    async def release(self, conversation_id: ConversationId, *, owner: str) -> None:
        async with self._uow_factory() as uow:
            await uow.conversation_states.release_lease(conversation_id, owner=owner)
            await uow.commit()

    async def next_batch(self, conversation_id: ConversationId) -> list[TurnRecord]:
        """The oldest pending turn and the free-text turns coalesced with it."""
        async with self._uow_factory() as uow:
            pending = await uow.turns.list_pending(conversation_id, limit=MAX_PENDING)
        return coalesce(pending, window=self._settings.coalesce_window)

    async def _open(
        self,
        uow: UnitOfWork,
        *,
        channel: str,
        user_key: str,
        new: bool,
        contact_channel: str | None = None,
        channel_session_id: UUID | None = None,
        channel_received_at: datetime | None = None,
        alternate_user_key: str | None = None,
    ) -> Conversation:
        now = self._clock.now()
        channel_kind = ContactChannel(contact_channel or channel.upper())
        tenant_id = self._settings.tenant_id
        contact = None
        if alternate_user_key is not None:
            contact = await uow.contacts.find(tenant_id, channel_kind, user_key)
            if contact is None:
                contact = await uow.contacts.find(tenant_id, channel_kind, alternate_user_key)
        if contact is None:
            contact = (
                await uow.contacts.get_or_create(
                    Contact(
                        contact_id=ContactId(self._ids.new()),
                        tenant_id=tenant_id,
                        channel=channel_kind,
                        channel_user_key=user_key,
                        created_at=now,
                    )
                )
            ).value
        session_received_at = (
            channel_received_at
            if channel_received_at is not None and channel_received_at.utcoffset() is not None
            else now
        )
        if channel_session_id is not None:
            await uow.conversations.lock_channel_session_routing(
                contact.contact_id, channel_session_id
            )
            associated = await uow.conversations.find_by_channel_session(
                self._settings.tenant_id, channel_session_id
            )
            if associated is not None:
                if associated.contact_id != contact.contact_id:
                    await self._check_channel_sender(
                        uow, associated, channel_kind, user_key, alternate_user_key
                    )
                return associated
        existing = await uow.conversations.find_open_for_contact(contact.contact_id)
        late_session = False
        if existing is not None and channel_session_id is not None:
            if existing.channel_session_id is None:
                return await uow.conversations.attach_channel_session(
                    existing.conversation_id, channel_session_id, received_at=session_received_at
                )
            late_session = (
                existing.channel_session_received_at is not None
                and session_received_at < existing.channel_session_received_at
            )
        elif existing is not None and not new:
            return existing
        if existing is not None and not late_session:
            await uow.conversations.close(existing.conversation_id, now=now)
        opened = await uow.conversations.open(
            Conversation(
                conversation_id=ConversationId(self._ids.new()),
                tenant_id=self._settings.tenant_id,
                contact_id=contact.contact_id,
                channel=channel,
                status=ConversationStatus.CLOSED if late_session else ConversationStatus.OPEN,
                owner=ConversationOwner.AUTOMATION,
                started_at=now,
                last_turn_at=now,
                closed_at=now if late_session else None,
                channel_session_id=channel_session_id,
                channel_session_received_at=(
                    session_received_at if channel_session_id is not None else None
                ),
            )
        )
        conversation = opened.value
        state = ConversationState(
            contact=ContactInfo(
                id=contact.contact_id,
                channel=channel,
                contact_channel=contact.channel,
                user_key=contact.channel_user_key,
            )
        )
        await uow.conversation_states.create(
            ConversationStateRecord(
                conversation_id=conversation.conversation_id,
                tenant_id=self._settings.tenant_id,
                version=1,
                state=state,
                updated_at=now,
            )
        )
        return conversation

    async def _check_channel_sender(
        self,
        uow: UnitOfWork,
        conversation: Conversation,
        channel: ContactChannel,
        user_key: str,
        alternate_user_key: str | None,
    ) -> None:
        contact = await uow.contacts.get(ContactId(conversation.contact_id))
        if (
            contact is None
            or contact.channel is not channel
            or contact.channel_user_key not in (user_key, alternate_user_key)
        ):
            raise ChannelSessionMismatch("The inbound channel session has a different sender")


def coalesce(pending: Sequence[TurnRecord], *, window: timedelta) -> list[TurnRecord]:
    """The first pending turn plus the following free-text turns within `window` of it. A
    button or trusted voice-language control is always handled alone. A voice batch stays
    within one call so its reply can use the first turn as the call anchor."""
    if not pending:
        return []
    first = pending[0]
    batch = [first]
    if _button(first) is not None or voice_language_request(first) is not None:
        return batch
    call_id = voice_call_id(first)
    for turn in pending[1:]:
        if (
            _button(turn) is not None
            or voice_language_request(turn) is not None
            or turn.created_at - first.created_at > window
            or voice_call_id(turn) != call_id
        ):
            break
        batch.append(turn)
    return batch


def batch_text(batch: Sequence[TurnRecord]) -> str | None:
    texts = [t for t in (_text(turn) for turn in batch) if t]
    return "\n".join(texts) if texts else None


def batch_button(batch: Sequence[TurnRecord]) -> str | None:
    return _button(batch[0]) if len(batch) == 1 else None


def inbound_session_id(turn: TurnRecord) -> UUID | None:
    value = turn.content.get(_VERIFIED_CHANNEL_SESSION)
    return UUID(value) if isinstance(value, str) else None


def voice_language_request(turn: TurnRecord) -> str | None:
    """The trusted voice channel's isolated language control, never a workflow answer."""
    value = _voice_meta(turn).get("languageRequest")
    return value if isinstance(value, str) and value.strip() else None


def voice_call_id(turn: TurnRecord) -> str | None:
    """The call ID carried by the trusted voice channel."""
    value = _voice_meta(turn).get("callId")
    return value if isinstance(value, str) and value.strip() else None


def _voice_meta(turn: TurnRecord) -> Mapping[str, JsonValue]:
    meta = turn.content.get("meta")
    return meta if isinstance(meta, dict) and meta.get("channel") == ContactChannel.VOICE else {}


def _text(turn: TurnRecord) -> str | None:
    value = turn.content.get("text")
    return value if isinstance(value, str) else None


def _button(turn: TurnRecord) -> str | None:
    value = turn.content.get("button")
    return value if isinstance(value, str) else None
