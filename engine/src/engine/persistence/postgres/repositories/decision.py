"""Postgres `DecisionRepository`: append-only policy evaluations."""

from uuid import UUID

from sqlalchemy import select, tuple_

from engine.domain.decision import Decision
from engine.domain.traversal import TraversalId
from engine.persistence.ports.results import Cursor, Page
from engine.persistence.postgres.mappers.decision import decision_from_row, decision_to_row
from engine.persistence.postgres.source import ConnectionSource
from engine.persistence.postgres.tables import decision as d


class PostgresDecisionRepository:
    def __init__(self, connection: ConnectionSource) -> None:
        self._connection = connection

    async def record(self, decision: Decision) -> None:
        await self._connection().execute(d.insert().values(**decision_to_row(decision)))

    async def list_for_traversal(
        self, traversal_id: TraversalId, *, limit: int, after: Cursor | None = None
    ) -> Page[Decision]:
        query = (
            select(d)
            .where(d.c.traversal_id == traversal_id)
            .order_by(d.c.visit_seq, d.c.decision_id)
            .limit(limit + 1)
        )
        if after is not None:
            seq, _, decision_id = after.token.partition(":")
            query = query.where(
                tuple_(d.c.visit_seq, d.c.decision_id) > (int(seq), UUID(decision_id))
            )
        rows = (await self._connection().execute(query)).all()
        items = tuple(decision_from_row(row._mapping) for row in rows[:limit])
        last = items[-1] if items else None
        more = len(rows) > limit and last is not None
        cursor = Cursor(f"{last.visit_seq}:{last.decision_id}") if more and last else None
        return Page(items=items, next_cursor=cursor)
