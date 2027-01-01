"""Postgres `HumanTaskRepository`: optimistic `version`; one active task per traversal
(`uq_human_task_active_per_traversal`)."""

from collections.abc import Mapping
from datetime import datetime
from uuid import UUID

from sqlalchemy import select, tuple_, update
from sqlalchemy.dialects.postgresql import insert

from engine.domain.human_task import HumanTask, HumanTaskId, HumanTaskNote, HumanTaskStatus
from engine.domain.values import JsonValue
from engine.persistence.ports.errors import AlreadyExists, ConcurrencyConflict, NotFound
from engine.persistence.ports.results import Cursor, Page
from engine.persistence.postgres.mappers.human_task import (
    note_from_row,
    note_to_row,
    task_from_row,
    task_to_row,
)
from engine.persistence.postgres.source import ConnectionSource
from engine.persistence.postgres.tables import human_task as h
from engine.persistence.postgres.tables import human_task_note as n

ACTIVE = (HumanTaskStatus.OPEN.value, HumanTaskStatus.CLAIMED.value)


def _token(task: HumanTask) -> str:
    return f"{task.sla_due_at.isoformat()}|{task.task_id}"


def _position(cursor: Cursor) -> tuple[datetime, UUID]:
    due, task_id = cursor.token.split("|", 1)
    return datetime.fromisoformat(due), UUID(task_id)


class PostgresHumanTaskRepository:
    def __init__(self, connection: ConnectionSource) -> None:
        self._connection = connection

    async def create(self, task: HumanTask) -> HumanTask:
        # No conflict target: both the primary key and the partial unique index count.
        statement = (
            insert(h).values(**task_to_row(task)).on_conflict_do_nothing().returning(h.c.task_id)
        )
        if (await self._connection().execute(statement)).first() is None:
            raise AlreadyExists(
                f"human task {task.task_id} exists or traversal {task.traversal_id} "
                "already has an active task"
            )
        return task

    async def get(self, task_id: HumanTaskId) -> HumanTask | None:
        row = (await self._connection().execute(select(h).where(h.c.task_id == task_id))).first()
        return task_from_row(row._mapping) if row is not None else None

    async def get_active_for_traversal(self, traversal_id: UUID) -> HumanTask | None:
        query = select(h).where(h.c.traversal_id == traversal_id, h.c.status.in_(ACTIVE))
        row = (await self._connection().execute(query)).first()
        return task_from_row(row._mapping) if row is not None else None

    async def claim(
        self, task_id: HumanTaskId, *, agent: str, expected_version: int, now: datetime
    ) -> HumanTask:
        return await self._transition(
            task_id,
            expected_version,
            status=HumanTaskStatus.CLAIMED.value,
            assignee=agent,
            claimed_at=now,
        )

    async def release(
        self,
        task_id: HumanTaskId,
        *,
        outcome: Mapping[str, JsonValue],
        expected_version: int,
        now: datetime,
    ) -> HumanTask:
        return await self._transition(
            task_id,
            expected_version,
            status=HumanTaskStatus.RELEASED.value,
            outcome=dict(outcome),
            released_at=now,
        )

    async def cancel_active(self, traversal_id: UUID, *, now: datetime) -> HumanTask | None:
        statement = (
            update(h)
            .where(h.c.traversal_id == traversal_id, h.c.status.in_(ACTIVE))
            .values(status=HumanTaskStatus.CANCELLED.value, version=h.c.version + 1)
            .returning(h)
        )
        row = (await self._connection().execute(statement)).first()
        return task_from_row(row._mapping) if row is not None else None

    async def list_open(
        self, tenant_id: str, *, queue: str | None, limit: int, after: Cursor | None = None
    ) -> Page[HumanTask]:
        query = (
            select(h)
            .where(h.c.tenant_id == tenant_id, h.c.status.in_(ACTIVE))
            .order_by(h.c.sla_due_at, h.c.task_id)
            .limit(limit + 1)
        )
        if queue is not None:
            query = query.where(h.c.queue == queue)
        if after is not None:
            query = query.where(tuple_(h.c.sla_due_at, h.c.task_id) > tuple_(*_position(after)))
        rows = (await self._connection().execute(query)).all()
        items = tuple(task_from_row(row._mapping) for row in rows[:limit])
        cursor = Cursor(_token(items[-1])) if len(rows) > limit else None
        return Page(items=items, next_cursor=cursor)

    async def list_sla_due(self, *, now: datetime, limit: int) -> list[HumanTask]:
        query = (
            select(h)
            .where(h.c.status.in_(ACTIVE), h.c.sla_due_at <= now)
            .order_by(h.c.sla_due_at, h.c.task_id)
            .limit(limit)
        )
        rows = (await self._connection().execute(query)).all()
        return [task_from_row(row._mapping) for row in rows]

    async def add_note(self, note: HumanTaskNote) -> HumanTaskNote:
        if await self.get(note.task_id) is None:
            raise NotFound(f"human task {note.task_id} does not exist")
        statement = (
            insert(n)
            .values(**note_to_row(note))
            .on_conflict_do_nothing(index_elements=[n.c.note_id])
            .returning(n.c.note_id)
        )
        if (await self._connection().execute(statement)).first() is None:
            raise AlreadyExists(f"note {note.note_id} already exists")
        return note

    async def list_notes(self, task_id: HumanTaskId, *, limit: int) -> list[HumanTaskNote]:
        query = (
            select(n)
            .where(n.c.task_id == task_id)
            .order_by(n.c.created_at, n.c.note_id)
            .limit(limit)
        )
        rows = (await self._connection().execute(query)).all()
        return [note_from_row(row._mapping) for row in rows]

    async def _transition(
        self, task_id: HumanTaskId, expected_version: int, **values: object
    ) -> HumanTask:
        statement = (
            update(h)
            .where(
                h.c.task_id == task_id,
                h.c.version == expected_version,
                h.c.status.in_(ACTIVE),
            )
            .values(**values, version=expected_version + 1)
            .returning(h)
        )
        row = (await self._connection().execute(statement)).first()
        if row is not None:
            return task_from_row(row._mapping)
        stored = await self.get(task_id)
        if stored is None:
            raise NotFound(f"human task {task_id} does not exist")
        raise ConcurrencyConflict(
            f"human task {task_id} is {stored.status} at version {stored.version}, "
            f"expected an active task at version {expected_version}"
        )
