"""Memory twin of `PostgresToolCallRepository`."""

from uuid import UUID

from engine.domain.tool_call import ToolCallOutcome, ToolCallRecord, ToolCallStatus
from engine.domain.traversal import TraversalId
from engine.persistence.memory.repositories.locking import lock_or_conflict
from engine.persistence.memory.source import TransactionSource
from engine.persistence.memory.store import Collection
from engine.persistence.ports.errors import ConcurrencyConflict, NotFound
from engine.persistence.ports.results import Created, Cursor, Existing, InsertResult, Page

TOOL_CALLS: Collection[UUID, ToolCallRecord] = Collection("engine.tool_call")
IDEMPOTENCY_KEYS: Collection[tuple[str, str], UUID] = Collection("engine.tool_call#idempotency")
"""The unique index `(tenant_id, idempotency_key)`."""


class MemoryToolCallRepository:
    def __init__(self, transaction: TransactionSource) -> None:
        self._transaction = transaction

    async def begin(self, record: ToolCallRecord) -> InsertResult[ToolCallRecord]:
        if record.idempotency_key is None or record.status is not ToolCallStatus.PENDING:
            raise ValueError("begin needs a PENDING record with an idempotency key")
        transaction = self._transaction()
        index_key = (record.tenant_id, record.idempotency_key)
        lock_or_conflict(transaction, IDEMPOTENCY_KEYS, index_key)
        keys = transaction.rows(IDEMPOTENCY_KEYS)
        existing_id = keys.get(index_key)
        if existing_id is not None:
            return Existing(transaction.latest_rows(TOOL_CALLS)[existing_id])
        keys[index_key] = record.tool_call_id
        transaction.rows(TOOL_CALLS)[record.tool_call_id] = record
        return Created(record)

    async def record(self, record: ToolCallRecord) -> None:
        if record.idempotency_key is not None:
            raise ValueError("record is for calls without an idempotency key; use begin")
        self._transaction().rows(TOOL_CALLS)[record.tool_call_id] = record

    async def mark_confirmed(self, tool_call_id: UUID, outcome: ToolCallOutcome) -> ToolCallRecord:
        return self._settle(tool_call_id, ToolCallStatus.CONFIRMED, outcome)

    async def mark_failed(self, tool_call_id: UUID, outcome: ToolCallOutcome) -> ToolCallRecord:
        if outcome.error_category is None:
            raise ValueError("a failed call needs an error category")
        return self._settle(tool_call_id, ToolCallStatus.FAILED, outcome)

    async def mark_unknown(self, tool_call_id: UUID, outcome: ToolCallOutcome) -> ToolCallRecord:
        return self._settle(tool_call_id, ToolCallStatus.UNKNOWN, outcome)

    def _settle(
        self, tool_call_id: UUID, status: ToolCallStatus, outcome: ToolCallOutcome
    ) -> ToolCallRecord:
        transaction = self._transaction()
        if tool_call_id not in transaction.latest_rows(TOOL_CALLS):
            raise NotFound(f"tool call {tool_call_id} does not exist")
        lock_or_conflict(transaction, TOOL_CALLS, tool_call_id)
        rows = transaction.rows(TOOL_CALLS)
        current = rows[tool_call_id]
        if current.status.is_settled:
            raise ConcurrencyConflict(f"tool call {tool_call_id} is already {current.status}")
        settled = current.settled(status, outcome)
        rows[tool_call_id] = settled
        return settled

    async def get(self, tool_call_id: UUID) -> ToolCallRecord | None:
        return self._transaction().latest_rows(TOOL_CALLS).get(tool_call_id)

    async def get_by_key(self, tenant_id: str, idempotency_key: str) -> ToolCallRecord | None:
        transaction = self._transaction()
        found = transaction.latest_rows(IDEMPOTENCY_KEYS).get((tenant_id, idempotency_key))
        return None if found is None else transaction.latest_rows(TOOL_CALLS).get(found)

    async def list_for_traversal(
        self, traversal_id: TraversalId, *, limit: int, after: Cursor | None = None
    ) -> Page[ToolCallRecord]:
        position: tuple[int, UUID] | None = None
        if after is not None:
            seq, _, call_id = after.token.partition(":")
            position = (int(seq), UUID(call_id))
        calls = sorted(
            (
                c
                for c in self._transaction().latest_rows(TOOL_CALLS).values()
                if c.traversal_id == traversal_id
                and (position is None or (c.visit_seq, c.tool_call_id) > position)
            ),
            key=lambda c: (c.visit_seq, c.tool_call_id),
        )
        items = tuple(calls[:limit])
        last = items[-1] if items else None
        more = len(calls) > limit and last is not None
        cursor = Cursor(f"{last.visit_seq}:{last.tool_call_id}") if more and last else None
        return Page(items=items, next_cursor=cursor)
