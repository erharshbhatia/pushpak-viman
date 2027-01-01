"""Postgres `TraversalRepository`: leases and version fencing are conditional `UPDATE`s."""

from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import Executable, exists, func, or_, select, text, tuple_, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from engine.domain.case import CaseId
from engine.domain.traversal import TERMINAL_STATUSES, Traversal, TraversalId, TraversalStatus
from engine.persistence.ports.errors import AlreadyExists, LeaseLost, NotFound
from engine.persistence.ports.results import Created, Existing, InsertResult
from engine.persistence.postgres.mappers.traversal import (
    mutable_columns,
    traversal_from_row,
    traversal_to_row,
)
from engine.persistence.postgres.source import ConnectionSource
from engine.persistence.postgres.tables import traversal as t

_TERMINAL = sorted(status.value for status in TERMINAL_STATUSES)
_OPEN = t.c.status.not_in(_TERMINAL)
_OPEN_INDEX_WHERE = text("NOT (status IN ('CANCELLED', 'COMPLETED', 'FAILED'))")


class PostgresTraversalRepository:
    def __init__(self, connection: ConnectionSource) -> None:
        self._connection = connection

    async def create(self, traversal: Traversal) -> InsertResult[Traversal]:
        statement = (
            pg_insert(t)
            .values(**traversal_to_row(traversal))
            .on_conflict_do_nothing(
                index_elements=[t.c.case_id, t.c.graph_id], index_where=_OPEN_INDEX_WHERE
            )
            .returning(t.c.traversal_id)
        )
        if (await self._connection().execute(statement)).first() is not None:
            return Created(traversal)
        existing = await self.find_open(traversal.case_id, traversal.graph_id)
        if existing is None:
            raise AlreadyExists(f"traversal for case {traversal.case_id} could not be created")
        return Existing(existing)

    async def get(self, traversal_id: TraversalId) -> Traversal | None:
        return await self._one(select(t).where(t.c.traversal_id == traversal_id))

    async def find_open(self, case_id: CaseId, graph_id: str) -> Traversal | None:
        query = select(t).where(t.c.case_id == case_id, t.c.graph_id == graph_id, _OPEN)
        return await self._one(query)

    async def list_open_for_cases(
        self, case_ids: Sequence[CaseId], *, limit: int
    ) -> list[Traversal]:
        if not case_ids:
            return []
        query = (
            select(t)
            .where(t.c.case_id.in_(list(case_ids)), _OPEN)
            .order_by(t.c.created_at, t.c.traversal_id)
            .limit(limit)
        )
        rows = (await self._connection().execute(query)).all()
        return [traversal_from_row(row._mapping) for row in rows]

    async def list_for_cases(self, case_ids: Sequence[CaseId], *, limit: int) -> list[Traversal]:
        if not case_ids:
            return []
        query = (
            select(t)
            .where(t.c.case_id.in_(list(case_ids)))
            .order_by(t.c.created_at.desc(), t.c.traversal_id.desc())
            .limit(limit)
        )
        rows = (await self._connection().execute(query)).all()
        return [traversal_from_row(row._mapping) for row in rows]

    async def acquire_lease(
        self, traversal_id: TraversalId, *, owner: str, until: datetime, now: datetime
    ) -> Traversal | None:
        statement = (
            update(t)
            .where(
                t.c.traversal_id == traversal_id,
                t.c.lease_owner.is_(None)
                | (t.c.lease_expires_at < now)
                | (t.c.lease_owner == owner),
            )
            .values(lease_owner=owner, lease_expires_at=until)
            .returning(t)
        )
        acquired = await self._one(statement)
        if acquired is not None:
            return acquired
        found = await self._connection().execute(
            select(exists().where(t.c.traversal_id == traversal_id))
        )
        if not found.scalar():
            raise NotFound(f"traversal {traversal_id} does not exist")
        return None

    async def extend_lease(self, traversal_id: TraversalId, *, owner: str, until: datetime) -> None:
        statement = (
            update(t)
            .where(t.c.traversal_id == traversal_id, t.c.lease_owner == owner)
            .values(lease_expires_at=until)
            .returning(t.c.traversal_id)
        )
        if (await self._connection().execute(statement)).first() is None:
            raise LeaseLost(f"traversal {traversal_id}: lease is not held by {owner}")

    async def save_checkpoint(
        self, traversal: Traversal, *, expected_version: int, owner: str, lease_until: datetime
    ) -> Traversal:
        statement = (
            update(t)
            .where(
                t.c.traversal_id == traversal.id,
                t.c.lease_owner == owner,
                t.c.version == expected_version,
            )
            .values(
                **mutable_columns(traversal),
                version=expected_version + 1,
                lease_expires_at=lease_until,
                wake_failures=0,
            )
            .returning(t)
        )
        saved = await self._one(statement)
        if saved is None:
            raise LeaseLost(
                f"traversal {traversal.id}: not held by {owner} at version {expected_version}"
            )
        return saved

    async def record_wake_failure(self, traversal_id: TraversalId, *, owner: str) -> int:
        statement = (
            update(t)
            .where(t.c.traversal_id == traversal_id, t.c.lease_owner == owner)
            .values(wake_failures=t.c.wake_failures + 1)
            .returning(t.c.wake_failures)
        )
        failures = (await self._connection().execute(statement)).scalar_one_or_none()
        if failures is None:
            raise LeaseLost(f"traversal {traversal_id}: lease is not held by {owner}")
        return int(failures)

    async def release_lease(
        self, traversal_id: TraversalId, *, owner: str, expected_version: int
    ) -> Traversal:
        statement = (
            update(t)
            .where(
                t.c.traversal_id == traversal_id,
                t.c.lease_owner == owner,
                t.c.version == expected_version,
            )
            .values(lease_owner=None, lease_expires_at=None)
            .returning(t)
        )
        released = await self._one(statement)
        if released is None:
            raise LeaseLost(
                f"traversal {traversal_id}: not held by {owner} at version {expected_version}"
            )
        return released

    async def list_updated(
        self,
        tenant_id: str,
        *,
        after: tuple[datetime, TraversalId] | None,
        until: datetime,
        limit: int,
    ) -> list[Traversal]:
        query = (
            select(t)
            .where(t.c.tenant_id == tenant_id, t.c.updated_at <= until)
            .order_by(t.c.updated_at, t.c.traversal_id)
            .limit(limit)
        )
        if after is not None:
            query = query.where(tuple_(t.c.updated_at, t.c.traversal_id) > after)
        rows = (await self._connection().execute(query)).all()
        return [traversal_from_row(row._mapping) for row in rows]

    async def list_expired_walking(self, *, now: datetime, limit: int) -> list[Traversal]:
        query = (
            select(t)
            .where(t.c.status == TraversalStatus.RUNNING.value, t.c.lease_expires_at < now)
            .order_by(t.c.lease_expires_at, t.c.traversal_id)
            .limit(limit)
        )
        rows = (await self._connection().execute(query)).all()
        return [traversal_from_row(row._mapping) for row in rows]

    async def count_open_pinned(self, tenant_id: str, graph_id: str, version: int) -> int:
        # A subgraph pin lives only in the frame stack document (frame_state.py): JSONB
        # containment matches any frame naming this graph version.
        in_frame = {"frames": [{"graph_id": graph_id, "graph_version": version}]}
        query = select(func.count()).where(
            t.c.tenant_id == tenant_id,
            _OPEN,
            or_(
                (t.c.graph_id == graph_id) & (t.c.graph_version == version),
                t.c.frame_stack.contains(in_frame),
            ),
        )
        return int((await self._connection().execute(query)).scalar_one())

    async def _one(self, statement: Executable) -> Traversal | None:
        row = (await self._connection().execute(statement)).first()
        return traversal_from_row(row._mapping) if row is not None else None
