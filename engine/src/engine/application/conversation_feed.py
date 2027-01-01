"""A conversation's feed: its turns in order, for channels that read replies (the `web` page).

Reads the most recent turns of one conversation (bounded) through `TurnRepository.recent`
and returns those after a cursor (a turn id the reader has seen). Each outbound turn carries
the turn record of the inbound turn that produced it (`TurnUnderstanding.replies`), so a demo
page can show which layer bound the turn and which traversal it went to; replies written
without a turn (the opening greeting, background outcomes) carry none. A reply about a
traversal also carries the root graph version that traversal pinned (`traversal_ref`, one
read per traversal in the page), so the builder's trace opens the version that ran.
"""

from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from uuid import UUID

from engine.conversation.understanding import TurnUnderstanding, parse_understanding
from engine.domain.conversation import ConversationId, TurnDirection, TurnRecord
from engine.domain.traversal import TraversalId
from engine.domain.turn import TurnId
from engine.persistence.ports.uow import UnitOfWork, UnitOfWorkFactory
from engine.response.composer_types import ButtonPayload, OutboundMessage
from engine.response.outbox import payload_message


@dataclass(frozen=True, slots=True, kw_only=True)
class FeedEntry:
    turn_id: UUID
    direction: TurnDirection
    at: datetime
    text: str | None = None
    """Inbound: what the customer typed, or the label of the choice they tapped."""
    button: str | None = None
    """Inbound: the tapped choice's payload."""
    channel_msg_id: str | None = None
    message: OutboundMessage | None = None
    """Outbound: the reply as composed (channel-neutral)."""
    binding: TurnUnderstanding | None = None
    """Outbound: how the inbound turn it answers was bound (None for unsolicited replies)."""
    traversal_id: UUID | None = None
    """Outbound: the traversal the reply is about, when known (binding target or choices)."""
    traversal_ref: str | None = None
    """Outbound: that traversal's root graph and pinned version (`id@version`), when known."""


@dataclass(frozen=True, slots=True, kw_only=True)
class Feed:
    conversation_id: UUID
    entries: tuple[FeedEntry, ...]
    cursor: UUID | None
    """The last entry's turn id (pass back as `after`); the given cursor when nothing is new."""


async def read_feed(
    uow_factory: UnitOfWorkFactory,
    conversation_id: ConversationId,
    *,
    after: UUID | None,
    limit: int,
) -> Feed:
    """Entries after `after`, oldest first. An unknown or aged-out cursor returns the window."""
    async with uow_factory() as uow:
        newest_first = await uow.turns.recent(conversation_id, limit=limit)
        entries = feed_entries(list(reversed(newest_first)))
        ids = [entry.turn_id for entry in entries]
        start = ids.index(after) + 1 if after is not None and after in ids else 0
        fresh = await _with_refs(uow, entries[start:])
    cursor = fresh[-1].turn_id if fresh else after
    return Feed(conversation_id=conversation_id, entries=tuple(fresh), cursor=cursor)


async def read_transcript(
    uow: UnitOfWork,
    conversation_id: ConversationId,
    *,
    through: tuple[datetime, TurnId] | None = None,
    limit: int,
) -> list[FeedEntry]:
    """The last `limit` turns of a chat, oldest first; with `through`, up to that turn."""
    newest_first = await uow.turns.recent(conversation_id, limit=limit, through=through)
    return await _with_refs(uow, feed_entries(list(reversed(newest_first))))


async def _with_refs(uow: UnitOfWork, entries: Sequence[FeedEntry]) -> list[FeedEntry]:
    """Each entry about a traversal, with the graph version that traversal pinned."""
    refs: dict[UUID, str] = {}
    for traversal_id in dict.fromkeys(e.traversal_id for e in entries if e.traversal_id):
        traversal = await uow.traversals.get(TraversalId(traversal_id))
        if traversal is not None:
            refs[traversal_id] = f"{traversal.graph_id}@{traversal.graph_version}"
    return [
        replace(entry, traversal_ref=refs.get(entry.traversal_id)) if entry.traversal_id else entry
        for entry in entries
    ]


def feed_entries(turns: Sequence[TurnRecord]) -> list[FeedEntry]:
    """Oldest-first turns → entries (labels for tapped choices, bindings for replies)."""
    labels: dict[str, str] = {}
    bindings: dict[str, TurnUnderstanding] = {}
    for turn in turns:
        if turn.direction is TurnDirection.IN:
            record = parse_understanding(turn.understanding)
            if record is not None:
                bindings.update(dict.fromkeys(record.replies, record))
    entries: list[FeedEntry] = []
    for turn in turns:
        if turn.direction is TurnDirection.IN:
            entries.append(_inbound(turn, labels))
            continue
        if "message" not in turn.content:
            continue
        message = payload_message(turn.content)
        labels.update({choice.payload: choice.label for choice in message.choices})
        binding = bindings.get(str(turn.turn_id))
        entries.append(
            FeedEntry(
                turn_id=turn.turn_id,
                direction=turn.direction,
                at=turn.created_at,
                message=message,
                binding=binding,
                traversal_id=_traversal_of(message, binding),
            )
        )
    return entries


def _inbound(turn: TurnRecord, labels: dict[str, str]) -> FeedEntry:
    text = turn.content.get("text")
    button = turn.content.get("button")
    shown = text if isinstance(text, str) else None
    pressed = button if isinstance(button, str) else None
    if shown is None and pressed is not None:
        shown = labels.get(pressed, pressed)
    return FeedEntry(
        turn_id=turn.turn_id,
        direction=turn.direction,
        at=turn.created_at,
        text=shown,
        button=pressed,
        channel_msg_id=turn.channel_msg_id,
    )


def _traversal_of(message: OutboundMessage, binding: TurnUnderstanding | None) -> UUID | None:
    if binding is not None and binding.target_traversal_id is not None:
        try:
            return UUID(binding.target_traversal_id)
        except ValueError:
            return None
    for choice in message.choices:
        payload = ButtonPayload.decode(choice.payload)
        if payload is not None:
            return payload.traversal_id
    return None
