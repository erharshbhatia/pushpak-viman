"""Postgres `NodeVisitRepository`: append-only, keyed by `(traversal_id, visit_seq)`."""

from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from engine.domain.traversal import TraversalId
from engine.domain.visit import NodeVisit, VisitStatus
from engine.persistence.ports.errors import AlreadyExists
from engine.persistence.ports.results import Cursor, Page
from engine.persistence.postgres.mappers.node_visit import visit_from_row, visit_to_row
from engine.persistence.postgres.source import ConnectionSource
from engine.persistence.postgres.tables import node_visit as v


class PostgresNodeVisitRepository:
    def __init__(self, connection: ConnectionSource) -> None:
        self._connection = connection

    async def append(self, visit: NodeVisit) -> None:
        # ON CONFLICT keeps the transaction usable; a duplicate is a caller bug, reported.
        statement = (
            insert(v)
            .values(**visit_to_row(visit))
            .on_conflict_do_nothing(index_elements=[v.c.traversal_id, v.c.visit_seq])
            .returning(v.c.visit_seq)
        )
        if (await self._connection().execute(statement)).first() is None:
            raise AlreadyExists(
                f"visit {visit.visit_seq} of traversal {visit.traversal_id} is already recorded"
            )

    async def list_for_traversal(
        self, traversal_id: TraversalId, *, limit: int, after: Cursor | None = None
    ) -> Page[NodeVisit]:
        query = (
            select(v)
            .where(v.c.traversal_id == traversal_id)
            .order_by(v.c.visit_seq)
            .limit(limit + 1)
        )
        if after is not None:
            query = query.where(v.c.visit_seq > int(after.token))
        rows = (await self._connection().execute(query)).all()
        items = tuple(visit_from_row(row._mapping) for row in rows[:limit])
        cursor = Cursor(str(items[-1].visit_seq)) if len(rows) > limit else None
        return Page(items=items, next_cursor=cursor)

    async def last_completed(self, traversal_id: TraversalId) -> NodeVisit | None:
        query = (
            select(v)
            .where(v.c.traversal_id == traversal_id, v.c.status == VisitStatus.COMPLETED.value)
            .order_by(v.c.visit_seq.desc())
            .limit(1)
        )
        row = (await self._connection().execute(query)).first()
        return visit_from_row(row._mapping) if row is not None else None

    async def list_completed_of_types(
        self, traversal_ids: Sequence[TraversalId], *, node_types: Sequence[str], limit: int
    ) -> list[NodeVisit]:
        if not traversal_ids or not node_types or limit <= 0:
            return []
        query = (
            select(v)
            .where(
                v.c.traversal_id.in_(list(traversal_ids)),
                v.c.node_type.in_(list(node_types)),
                v.c.status == VisitStatus.COMPLETED.value,
            )
            .order_by(v.c.ended_at.desc(), v.c.visit_seq.desc())
            .limit(limit)
        )
        rows = (await self._connection().execute(query)).all()
        return [visit_from_row(row._mapping) for row in rows]
