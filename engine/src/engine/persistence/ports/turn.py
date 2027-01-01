"""`TurnRepository` (`turn`): what was said, inbound and outbound.

Inbound turns are deduplicated on the provider message id. An inbound turn
with `processed_at` unset is queued behind the conversation lease; there is no separate
queue table.
"""

from collections.abc import Mapping
from datetime import datetime
from typing import Protocol

from engine.domain.conversation import ConversationId, TurnRecord
from engine.domain.turn import TurnId
from engine.domain.values import JsonValue
from engine.persistence.ports.results import InsertResult


class TurnRepository(Protocol):
    async def insert_inbound(self, turn: TurnRecord) -> InsertResult[TurnRecord]:
        """Insert an inbound turn, or return the stored one as `Existing` when a turn with
        the same `(tenant, channel, channel_msg_id)` exists (duplicate delivery). A concurrent
        insert of the same message may raise `ConcurrencyConflict`; retry."""
        ...

    async def insert_outbound(self, turn: TurnRecord) -> TurnRecord:
        """Insert an outbound turn. Raises `AlreadyExists` if `turn_id` is taken."""
        ...

    async def get(self, turn_id: TurnId) -> TurnRecord | None: ...

    async def find_inbound(
        self, tenant_id: str, channel: str, message_id: str
    ) -> TurnRecord | None:
        """Find an accepted message before its retry can affect conversation routing."""
        ...

    async def has_outbound(self, conversation_id: ConversationId) -> bool:
        """Whether a reply is already persisted for this conversation."""
        ...

    async def lock_outbound(self, conversation_id: ConversationId) -> None:
        """Serialize writers considering the conversation's first outbound turn until commit."""
        ...

    async def recent(
        self,
        conversation_id: ConversationId,
        *,
        limit: int,
        through: tuple[datetime, TurnId] | None = None,
    ) -> list[TurnRecord]:
        """The conversation's latest turns, newest first; with `through`, those up to and
        including that turn."""
        ...

    async def last_inbound(
        self, conversation_id: ConversationId, *, until: datetime
    ) -> TurnRecord | None:
        """The conversation's latest inbound turn received no later than `until`."""
        ...

    async def list_processed(
        self,
        tenant_id: str,
        *,
        after: tuple[datetime, TurnId] | None,
        until: datetime,
        limit: int,
    ) -> list[TurnRecord]:
        """Inbound turns processed after the position and no later than `until`, in
        `(processed_at, turn_id)` order."""
        ...

    async def list_cleaned(
        self,
        tenant_id: str,
        *,
        after: tuple[datetime, TurnId] | None,
        until: datetime,
        limit: int,
    ) -> list[TurnRecord]:
        """Outbound turns with something hidden in their text, written after the
        position and no later than `until`, in `(created_at, turn_id)` order."""
        ...

    async def list_pending(
        self, conversation_id: ConversationId, *, limit: int
    ) -> list[TurnRecord]:
        """Inbound turns not yet processed, oldest first."""
        ...

    async def mark_processed(
        self,
        turn_id: TurnId,
        *,
        now: datetime,
        understanding: Mapping[str, JsonValue] | None = None,
    ) -> TurnRecord:
        """Set `processed_at` (and the turn record) on an inbound turn. Raises `NotFound`."""
        ...

    async def record_plan(
        self, turn_id: TurnId, *, understanding: Mapping[str, JsonValue]
    ) -> TurnRecord:
        """Store the turn record (reading and plan) on an inbound turn before its plan runs,
        leaving `processed_at` unset, so a redelivered batch runs the stored plan instead of
        reading again. Raises `NotFound` for an unknown or already processed
        turn."""
        ...
