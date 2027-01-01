"""Postgres `ModelCallRepository`: the append-only model-call audit."""

from uuid import UUID

from sqlalchemy import func, literal, select, tuple_

from engine.domain.model_call import ModelCall
from engine.domain.traversal import TraversalId
from engine.persistence.ports.results import Cursor, Page
from engine.persistence.postgres.mappers.model_call import model_call_from_row, model_call_to_row
from engine.persistence.postgres.source import ConnectionSource
from engine.persistence.postgres.tables import model_call as m

NO_VISIT = -1
"""Sort key of a call without a visit (calls a node made always have one)."""


class PostgresModelCallRepository:
    def __init__(self, connection: ConnectionSource) -> None:
        self._connection = connection

    async def record(self, call: ModelCall) -> None:
        await self._connection().execute(m.insert().values(**model_call_to_row(call)))

    async def list_for_traversal(
        self, traversal_id: TraversalId, *, limit: int, after: Cursor | None = None
    ) -> Page[ModelCall]:
        seq_key = func.coalesce(m.c.visit_seq, literal(NO_VISIT))
        query = (
            select(m)
            .where(m.c.traversal_id == traversal_id)
            .order_by(seq_key, m.c.model_call_id)
            .limit(limit + 1)
        )
        if after is not None:
            seq, _, call_id = after.token.partition(":")
            query = query.where(tuple_(seq_key, m.c.model_call_id) > (int(seq), UUID(call_id)))
        rows = (await self._connection().execute(query)).all()
        items = tuple(model_call_from_row(row._mapping) for row in rows[:limit])
        last = items[-1] if items else None
        if last is None or len(rows) <= limit:
            return Page(items=items)
        last_seq = last.visit_seq if last.visit_seq is not None else NO_VISIT
        return Page(items=items, next_cursor=Cursor(f"{last_seq}:{last.model_call_id}"))
