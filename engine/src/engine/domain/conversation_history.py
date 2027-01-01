"""Reading chats back: one line per conversation, what to look for, and a saved chat.

A saved chat is a name and a link for a conversation the engine already stores. It copies no
message: `through` marks the last turn it shows, so later messages stay out of the link until
the chat is saved again.
"""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from uuid import UUID

from engine.domain.conversation import Conversation, ConversationId
from engine.domain.traversal import TraversalStatus
from engine.domain.turn import TurnId


class ChatStatus(StrEnum):
    """Where a chat stands, as a person reading the list sees it."""

    OPEN = "open"
    WITH_PERSON = "with_person"
    """Open, and a person answers instead of the workflows."""
    CLOSED = "closed"


@dataclass(frozen=True, slots=True, kw_only=True)
class ConversationFilter:
    """Every given condition must hold."""

    text: str | None = None
    """Part of any message, either side; or the last digits (four or more) of the contact."""
    status: ChatStatus | None = None
    language: str | None = None
    graph_id: str | None = None
    """A workflow that was started in the chat."""
    channel: str | None = None
    since: datetime | None = None
    until: datetime | None = None
    """Last activity from `since` up to, but not including, `until`."""

    @property
    def contact_digits(self) -> str | None:
        """The search text as the end of a phone number, when it can be one."""
        if self.text is None:
            return None
        digits = self.text.strip().lstrip("+").replace(" ", "").replace("-", "")
        return digits if len(digits) >= 4 and digits.isascii() and digits.isdigit() else None


@dataclass(frozen=True, slots=True, kw_only=True)
class ConversationRun:
    """One workflow started in a chat."""

    traversal_id: UUID
    graph_id: str
    graph_version: int
    status: TraversalStatus
    outcome: str | None
    started_at: datetime


@dataclass(frozen=True, slots=True, kw_only=True)
class ConversationSummary:
    conversation: Conversation
    user_key: str
    """The channel's user key; PII, masked before it is shown."""
    language: str | None
    messages: int
    last_customer_text: str | None
    runs: tuple[ConversationRun, ...]
    """Oldest first."""


@dataclass(frozen=True, slots=True, kw_only=True)
class SavedChat:
    saved_chat_id: UUID
    tenant_id: str
    conversation_id: ConversationId
    name: str
    share_token: str
    """Opens the chat read-only; unguessable."""
    through_at: datetime
    through_turn_id: TurnId
    messages: int
    created_at: datetime
    updated_at: datetime
