"""Memory twin of `PostgresTurnRepository`."""

from collections.abc import Mapping
from dataclasses import replace
from datetime import datetime

from engine.domain.conversation import ConversationId, TurnDirection, TurnRecord
from engine.domain.turn import TurnId
from engine.domain.values import JsonValue
from engine.persistence.memory.repositories.locking import lock_or_conflict
from engine.persistence.memory.source import TransactionSource
from engine.persistence.memory.store import Collection
from engine.persistence.ports.errors import AlreadyExists, NotFound
from engine.persistence.ports.results import Created, Existing, InsertResult

TURNS: Collection[TurnId, TurnRecord] = Collection("engine.turn")
INBOUND_KEYS: Collection[tuple[str, str, str], None] = Collection("engine.turn#inbound")
"""Lock-only: stands in for `uq_turn_inbound_msg`."""
OUTBOUND_LOCKS: Collection[ConversationId, None] = Collection("engine.turn#outbound")


class MemoryTurnRepository:
    def __init__(self, transaction: TransactionSource) -> None:
        self._transaction = transaction

    async def insert_inbound(self, turn: TurnRecord) -> InsertResult[TurnRecord]:
        if turn.direction is not TurnDirection.IN or turn.channel_msg_id is None:
            raise ValueError("insert_inbound needs an inbound turn with a channel message id")
        transaction = self._transaction()
        key = (turn.tenant_id, turn.channel, turn.channel_msg_id)
        lock_or_conflict(transaction, INBOUND_KEYS, key)
        existing = await self.find_inbound(*key)
        if existing is not None:
            return Existing(existing)
        self._insert(turn)
        return Created(turn)

    async def insert_outbound(self, turn: TurnRecord) -> TurnRecord:
        if turn.direction is not TurnDirection.OUT:
            raise ValueError("insert_outbound needs an outbound turn")
        self._insert(turn)
        return turn

    async def get(self, turn_id: TurnId) -> TurnRecord | None:
        return self._transaction().latest_rows(TURNS).get(turn_id)

    async def find_inbound(
        self, tenant_id: str, channel: str, message_id: str
    ) -> TurnRecord | None:
        key = (tenant_id, channel, message_id)
        for row in self._transaction().latest_rows(TURNS).values():
            if (
                row.direction is TurnDirection.IN
                and (row.tenant_id, row.channel, row.channel_msg_id) == key
            ):
                return row
        return None

    async def has_outbound(self, conversation_id: ConversationId) -> bool:
        return any(
            row.conversation_id == conversation_id and row.direction is TurnDirection.OUT
            for row in self._transaction().latest_rows(TURNS).values()
        )

    async def lock_outbound(self, conversation_id: ConversationId) -> None:
        lock_or_conflict(self._transaction(), OUTBOUND_LOCKS, conversation_id)

    async def recent(
        self,
        conversation_id: ConversationId,
        *,
        limit: int,
        through: tuple[datetime, TurnId] | None = None,
    ) -> list[TurnRecord]:
        rows = [
            row
            for row in self._transaction().latest_rows(TURNS).values()
            if row.conversation_id == conversation_id
            and (through is None or (row.created_at, row.turn_id) <= through)
        ]
        rows.sort(key=lambda row: (row.created_at, row.turn_id), reverse=True)
        return rows[:limit]

    async def last_inbound(
        self, conversation_id: ConversationId, *, until: datetime
    ) -> TurnRecord | None:
        rows = [
            row
            for row in self._transaction().latest_rows(TURNS).values()
            if row.conversation_id == conversation_id
            and row.direction is TurnDirection.IN
            and row.created_at <= until
        ]
        return max(rows, key=lambda row: (row.created_at, row.turn_id), default=None)

    async def list_processed(
        self,
        tenant_id: str,
        *,
        after: tuple[datetime, TurnId] | None,
        until: datetime,
        limit: int,
    ) -> list[TurnRecord]:
        positions = [
            ((row.processed_at, row.turn_id), row)
            for row in self._transaction().latest_rows(TURNS).values()
            if row.tenant_id == tenant_id
            and row.direction is TurnDirection.IN
            and row.processed_at is not None
            and row.processed_at <= until
        ]
        due = [(at, row) for at, row in positions if after is None or at > after]
        due.sort(key=lambda item: item[0])
        return [row for _, row in due[:limit]]

    async def list_cleaned(
        self,
        tenant_id: str,
        *,
        after: tuple[datetime, TurnId] | None,
        until: datetime,
        limit: int,
    ) -> list[TurnRecord]:
        due = [
            row
            for row in self._transaction().latest_rows(TURNS).values()
            if row.tenant_id == tenant_id
            and row.direction is TurnDirection.OUT
            and "hidden" in row.content
            and row.created_at <= until
            and (after is None or (row.created_at, row.turn_id) > after)
        ]
        return sorted(due, key=lambda row: (row.created_at, row.turn_id))[:limit]

    async def list_pending(
        self, conversation_id: ConversationId, *, limit: int
    ) -> list[TurnRecord]:
        rows = [
            row
            for row in self._transaction().latest_rows(TURNS).values()
            if row.conversation_id == conversation_id
            and row.direction is TurnDirection.IN
            and row.processed_at is None
        ]
        rows.sort(key=lambda row: (row.created_at, row.turn_id))
        return rows[:limit]

    async def mark_processed(
        self,
        turn_id: TurnId,
        *,
        now: datetime,
        understanding: Mapping[str, JsonValue] | None = None,
    ) -> TurnRecord:
        transaction = self._transaction()
        lock_or_conflict(transaction, TURNS, turn_id)
        rows = transaction.rows(TURNS)
        stored = rows.get(turn_id)
        if stored is None or stored.direction is not TurnDirection.IN:
            raise NotFound(f"inbound turn {turn_id} does not exist")
        updated = replace(
            stored,
            processed_at=now,
            understanding=understanding if understanding is not None else stored.understanding,
        )
        rows[turn_id] = updated
        return updated

    async def record_plan(
        self, turn_id: TurnId, *, understanding: Mapping[str, JsonValue]
    ) -> TurnRecord:
        transaction = self._transaction()
        lock_or_conflict(transaction, TURNS, turn_id)
        rows = transaction.rows(TURNS)
        stored = rows.get(turn_id)
        if stored is None or stored.direction is not TurnDirection.IN:
            raise NotFound(f"inbound turn {turn_id} does not exist")
        if stored.processed_at is not None:
            raise NotFound(f"inbound turn {turn_id} is processed")
        updated = replace(stored, understanding=understanding)
        rows[turn_id] = updated
        return updated

    def _insert(self, turn: TurnRecord) -> None:
        transaction = self._transaction()
        lock_or_conflict(transaction, TURNS, turn.turn_id)
        rows = transaction.rows(TURNS)
        if turn.turn_id in rows:
            raise AlreadyExists(f"turn {turn.turn_id} already exists")
        rows[turn.turn_id] = turn
