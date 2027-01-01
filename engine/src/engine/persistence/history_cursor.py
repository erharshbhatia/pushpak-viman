"""The position of a chat in the history list: latest activity first, then id. Shared by both
backends, so a cursor means the same on each."""

from datetime import datetime
from uuid import UUID

from engine.domain.conversation import Conversation
from engine.persistence.ports.results import Cursor


def cursor_of(conversation: Conversation) -> Cursor:
    return Cursor(f"{conversation.last_turn_at.isoformat()}|{conversation.conversation_id}")


def position_of(cursor: Cursor) -> tuple[datetime, UUID]:
    """Raises `ValueError` for a token `cursor_of` did not make."""
    at, _, conversation_id = cursor.token.partition("|")
    moment = datetime.fromisoformat(at)
    if moment.tzinfo is None:
        raise ValueError("a history cursor needs a time zone")
    return moment, UUID(conversation_id)
