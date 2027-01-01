"""Postgres `ToolCallRepository`: idempotent `begin` on the tenant-scoped key, guarded settles."""

from uuid import UUID

from sqlalchemy import select, tuple_, update
from sqlalchemy.dialects.postgresql import insert

from engine.domain.tool_call import ToolCallOutcome, ToolCallRecord, ToolCallStatus
from engine.domain.traversal import TraversalId
from engine.persistence.ports.errors import ConcurrencyConflict, NotFound
from engine.persistence.ports.results import Created, Cursor, Existing, InsertResult, Page
from engine.persistence.postgres.mappers.tool_call import tool_call_from_row, tool_call_to_row
from engine.persistence.postgres.source import ConnectionSource
from engine.persistence.postgres.tables import tool_call as tc


class PostgresToolCallRepository:
    def __init__(self, connection: ConnectionSource) -> None:
        self._connection = connection

    async def begin(self, record: ToolCallRecord) -> InsertResult[ToolCallRecord]:
        if record.idempotency_key is None or record.status is not ToolCallStatus.PENDING:
            raise ValueError("begin needs a PENDING record with an idempotency key")
        statement = (
            insert(tc)
            .values(**tool_call_to_row(record))
            .on_conflict_do_nothing(
                index_elements=[tc.c.tenant_id, tc.c.idempotency_key],
                index_where=tc.c.idempotency_key.is_not(None),
            )
            .returning(tc.c.tool_call_id)
        )
        if (await self._connection().execute(statement)).first() is not None:
            return Created(record)
        existing = await self.get_by_key(record.tenant_id, record.idempotency_key)
        if existing is None:
            raise ConcurrencyConflict(f"tool call key {record.idempotency_key!r} vanished")
        return Existing(existing)

    async def record(self, record: ToolCallRecord) -> None:
        if record.idempotency_key is not None:
            raise ValueError("record is for calls without an idempotency key; use begin")
        await self._connection().execute(tc.insert().values(**tool_call_to_row(record)))

    async def mark_confirmed(self, tool_call_id: UUID, outcome: ToolCallOutcome) -> ToolCallRecord:
        return await self._settle(tool_call_id, ToolCallStatus.CONFIRMED, outcome)

    async def mark_failed(self, tool_call_id: UUID, outcome: ToolCallOutcome) -> ToolCallRecord:
        if outcome.error_category is None:
            raise ValueError("a failed call needs an error category")
        return await self._settle(tool_call_id, ToolCallStatus.FAILED, outcome)

    async def mark_unknown(self, tool_call_id: UUID, outcome: ToolCallOutcome) -> ToolCallRecord:
        return await self._settle(tool_call_id, ToolCallStatus.UNKNOWN, outcome)

    async def _settle(
        self, tool_call_id: UUID, status: ToolCallStatus, outcome: ToolCallOutcome
    ) -> ToolCallRecord:
        query = select(tc).where(tc.c.tool_call_id == tool_call_id).with_for_update()
        row = (await self._connection().execute(query)).first()
        if row is None:
            raise NotFound(f"tool call {tool_call_id} does not exist")
        current = tool_call_from_row(row._mapping)
        if current.status.is_settled:
            raise ConcurrencyConflict(f"tool call {tool_call_id} is already {current.status}")
        settled = current.settled(status, outcome)
        values = tool_call_to_row(settled)
        await self._connection().execute(
            update(tc).where(tc.c.tool_call_id == tool_call_id).values(**values)
        )
        return settled

    async def get(self, tool_call_id: UUID) -> ToolCallRecord | None:
        query = select(tc).where(tc.c.tool_call_id == tool_call_id)
        row = (await self._connection().execute(query)).first()
        return None if row is None else tool_call_from_row(row._mapping)

    async def get_by_key(self, tenant_id: str, idempotency_key: str) -> ToolCallRecord | None:
        query = select(tc).where(
            tc.c.tenant_id == tenant_id, tc.c.idempotency_key == idempotency_key
        )
        row = (await self._connection().execute(query)).first()
        return None if row is None else tool_call_from_row(row._mapping)

    async def list_for_traversal(
        self, traversal_id: TraversalId, *, limit: int, after: Cursor | None = None
    ) -> Page[ToolCallRecord]:
        query = (
            select(tc)
            .where(tc.c.traversal_id == traversal_id)
            .order_by(tc.c.visit_seq, tc.c.tool_call_id)
            .limit(limit + 1)
        )
        if after is not None:
            seq, _, call_id = after.token.partition(":")
            query = query.where(
                tuple_(tc.c.visit_seq, tc.c.tool_call_id) > (int(seq), UUID(call_id))
            )
        rows = (await self._connection().execute(query)).all()
        items = tuple(tool_call_from_row(row._mapping) for row in rows[:limit])
        last = items[-1] if items else None
        more = len(rows) > limit and last is not None
        cursor = Cursor(f"{last.visit_seq}:{last.tool_call_id}") if more and last else None
        return Page(items=items, next_cursor=cursor)
