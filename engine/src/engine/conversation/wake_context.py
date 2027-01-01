"""The `conversation` variable graphs read (`conversation.contact.mobile`, …) for a wake
(graph-format §5.1). Implements `engine.runtime.port.ConversationContext`.

The conversation is the one the delivered turn belongs to; for background wakes (callbacks,
timers) it is the conversation the traversal's case was most recently linked to, else the
one that started the traversal. Unknown when there is none (a trigger-started traversal).
"""

from collections.abc import Mapping
from uuid import UUID

from engine.domain.conversation import ConversationId, TurnDirection, TurnRecord
from engine.domain.placement import (
    OfferedRef,
    PlacedAnswer,
    offered_ref,
    placed_answers,
    without_offered,
)
from engine.domain.traversal import Traversal
from engine.domain.turn import Turn, TurnId
from engine.expr.unknown import UNKNOWN, Unknown, Value
from engine.persistence.ports.uow import UnitOfWork
from engine.runtime.port import ConversationView, OpeningChat


class ConversationValues:
    async def load(
        self, uow: UnitOfWork, traversal: Traversal, turn: Turn | None
    ) -> ConversationView:
        inbound = await uow.turns.get(turn.id) if turn is not None else None
        conversation_id = (
            inbound.conversation_id
            if inbound is not None
            else await conversation_for(uow, traversal, None)
        )
        placed = await _placed(uow, traversal)
        if conversation_id is None:
            return ConversationView(UNKNOWN, placed=placed)
        conversation = await uow.conversations.get(conversation_id)
        record = await uow.conversation_states.load(conversation_id)
        if conversation is None or record is None:
            return ConversationView(UNKNOWN, placed=placed)
        contact = record.state.contact
        contact_values: dict[str, Value | Unknown] = {
            "id": str(contact.id),
            "mobile": contact.phone or contact.user_key,
            "channel": contact.channel,
        }
        # A background wake has no delivered turn. Use the last processed turn in the chat.
        if inbound is None and record.state.last_turn_id is not None:
            inbound = await uow.turns.get(TurnId(record.state.last_turn_id))
        if channel_user_id := _channel_user_id(inbound, conversation_id):
            contact_values["channel_user_id"] = channel_user_id
        opening = conversation_id == traversal.origin_conversation_id
        return ConversationView(
            values={
                "id": str(conversation.conversation_id),
                "channel": conversation.channel,
                "language": record.state.language,
                "contact": contact_values,
            },
            # Tool calls are scoped to the traversal's opening conversation.
            contact=contact if opening else None,
            caller_address=contact.verified_address,
            turn_session_id=turn_session_id(inbound, conversation_id) if opening else None,
            placed=placed,
            last_turn_id=record.state.last_turn_id,
        )

    async def opening_chat(
        self, uow: UnitOfWork, traversal: Traversal, turn_id: TurnId | None
    ) -> OpeningChat:
        """The opening conversation's channel and the session of the turn that ended the
        traversal when it is one of that conversation's inbound turns (the conversation state
        is saved only after the ending commits), else of its last processed inbound turn (a
        background wake, a cancel, or a turn in another conversation)."""
        origin = traversal.origin_conversation_id
        if origin is None:
            return OpeningChat()
        conversation_id = ConversationId(origin)
        conversation = await uow.conversations.get(conversation_id)
        if conversation is None:
            return OpeningChat()
        inbound = await uow.turns.get(turn_id) if turn_id is not None else None
        session = turn_session_id(inbound, conversation_id)
        if inbound is None or inbound.conversation_id != conversation_id:
            record = await uow.conversation_states.load(conversation_id)
            last = (
                await uow.turns.get(TurnId(record.state.last_turn_id))
                if record is not None and record.state.last_turn_id is not None
                else None
            )
            session = turn_session_id(last, conversation_id)
        return OpeningChat(
            conversation_id=conversation_id,
            channel=conversation.channel,
            turn_session_id=session,
        )


VISIT_PAGE = 200
"""Visits read per page of a run's visit log."""


async def _placed(uow: UnitOfWork, traversal: Traversal) -> Mapping[str, PlacedAnswer]:
    """Answers the placement reading stored on the run's objective. A value
    given earlier whose offer the run has already answered is left out: the
    run's visit log says which were."""
    case = await uow.cases.get(traversal.case_id)
    placed = placed_answers(case.details) if case is not None else {}
    if not any(answer.given for answer in placed.values()):
        return placed
    refs: list[OfferedRef] = []
    cursor = None
    while True:
        page = await uow.node_visits.list_for_traversal(
            traversal.id, limit=VISIT_PAGE, after=cursor
        )
        refs.extend(ref for visit in page.items if (ref := offered_ref(visit.result)))
        cursor = page.next_cursor
        if cursor is None:
            return without_offered(placed, refs)


def _channel_user_id(inbound: TurnRecord | None, conversation_id: ConversationId) -> str | None:
    return _platform_id(inbound, conversation_id, "userId")


def turn_session_id(inbound: TurnRecord | None, conversation_id: ConversationId) -> str | None:
    """The channel platform's session of an inbound turn of this conversation."""
    return _platform_id(inbound, conversation_id, "sessionId")


def _platform_id(
    inbound: TurnRecord | None, conversation_id: ConversationId, key: str
) -> str | None:
    """A UUID the channel platform put on this conversation's inbound turn (`userId`,
    `sessionId`); None when the turn is not one, or the value is missing or not a UUID."""
    if (
        inbound is None
        or inbound.direction is not TurnDirection.IN
        or inbound.conversation_id != conversation_id
    ):
        return None
    # The platform adapter sets this metadata from the inbound envelope, outside the message body.
    meta = inbound.content.get("meta")
    value = meta.get(key) if isinstance(meta, dict) else None
    if not isinstance(value, str):
        return None
    try:
        return str(UUID(value))
    except ValueError:
        return None


async def conversation_for(
    uow: UnitOfWork, traversal: Traversal, turn: Turn | None
) -> ConversationId | None:
    if turn is not None:
        stored = await uow.turns.get(turn.id)
        if stored is not None:
            return stored.conversation_id
    linked = await uow.cases.list_conversations(traversal.case_id, limit=1)
    if linked:
        return ConversationId(linked[0])
    origin = traversal.origin_conversation_id
    return ConversationId(origin) if origin is not None else None
