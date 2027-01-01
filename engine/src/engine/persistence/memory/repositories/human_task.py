"""Memory twin of `PostgresHumanTaskRepository`."""

from collections.abc import Mapping
from dataclasses import replace
from datetime import datetime
from uuid import UUID

from engine.domain.human_task import HumanTask, HumanTaskId, HumanTaskNote, HumanTaskStatus
from engine.domain.values import JsonValue
from engine.persistence.memory.repositories.locking import lock_or_conflict
from engine.persistence.memory.source import TransactionSource
from engine.persistence.memory.store import Collection
from engine.persistence.ports.errors import AlreadyExists, ConcurrencyConflict, NotFound
from engine.persistence.ports.results import Cursor, Page

TASKS: Collection[HumanTaskId, HumanTask] = Collection("engine.human_task")
NOTES: Collection[UUID, HumanTaskNote] = Collection("engine.human_task_note")
ACTIVE_INDEX: Collection[UUID, UUID] = Collection("engine.human_task#active_per_traversal")
"""Lock keys emulating `uq_human_task_active_per_traversal`."""


def page_token(task: HumanTask) -> str:
    return f"{task.sla_due_at.isoformat()}|{task.task_id}"


def parse_token(cursor: Cursor) -> tuple[datetime, UUID]:
    due, task_id = cursor.token.split("|", 1)
    return datetime.fromisoformat(due), UUID(task_id)


class MemoryHumanTaskRepository:
    def __init__(self, transaction: TransactionSource) -> None:
        self._transaction = transaction

    async def create(self, task: HumanTask) -> HumanTask:
        transaction = self._transaction()
        lock_or_conflict(transaction, TASKS, task.task_id)
        lock_or_conflict(transaction, ACTIVE_INDEX, task.traversal_id)
        rows = transaction.rows(TASKS)
        if task.task_id in rows:
            raise AlreadyExists(f"human task {task.task_id} already exists")
        if task.status.is_active and await self.get_active_for_traversal(task.traversal_id):
            raise AlreadyExists(f"traversal {task.traversal_id} already has an active task")
        rows[task.task_id] = task
        return task

    async def get(self, task_id: HumanTaskId) -> HumanTask | None:
        return self._transaction().latest_rows(TASKS).get(task_id)

    async def get_active_for_traversal(self, traversal_id: UUID) -> HumanTask | None:
        rows = self._transaction().latest_rows(TASKS)
        return next(
            (t for t in rows.values() if t.traversal_id == traversal_id and t.status.is_active),
            None,
        )

    async def claim(
        self, task_id: HumanTaskId, *, agent: str, expected_version: int, now: datetime
    ) -> HumanTask:
        stored = self._locked_active(task_id, expected_version)
        claimed = replace(
            stored,
            status=HumanTaskStatus.CLAIMED,
            assignee=agent,
            claimed_at=now,
            version=expected_version + 1,
        )
        self._transaction().rows(TASKS)[task_id] = claimed
        return claimed

    async def release(
        self,
        task_id: HumanTaskId,
        *,
        outcome: Mapping[str, JsonValue],
        expected_version: int,
        now: datetime,
    ) -> HumanTask:
        stored = self._locked_active(task_id, expected_version)
        released = replace(
            stored,
            status=HumanTaskStatus.RELEASED,
            outcome=dict(outcome),
            released_at=now,
            version=expected_version + 1,
        )
        self._transaction().rows(TASKS)[task_id] = released
        return released

    async def cancel_active(self, traversal_id: UUID, *, now: datetime) -> HumanTask | None:
        active = await self.get_active_for_traversal(traversal_id)
        if active is None:
            return None
        stored = self._locked_active(active.task_id, active.version)
        cancelled = replace(stored, status=HumanTaskStatus.CANCELLED, version=stored.version + 1)
        self._transaction().rows(TASKS)[active.task_id] = cancelled
        return cancelled

    async def list_open(
        self, tenant_id: str, *, queue: str | None, limit: int, after: Cursor | None = None
    ) -> Page[HumanTask]:
        active = sorted(
            (
                t
                for t in self._transaction().latest_rows(TASKS).values()
                if t.tenant_id == tenant_id
                and t.status.is_active
                and (queue is None or t.queue == queue)
            ),
            key=lambda t: (t.sla_due_at, t.task_id),
        )
        if after is not None:
            position = parse_token(after)
            active = [t for t in active if (t.sla_due_at, t.task_id) > position]
        items = tuple(active[:limit])
        cursor = Cursor(page_token(items[-1])) if len(active) > limit else None
        return Page(items=items, next_cursor=cursor)

    async def list_sla_due(self, *, now: datetime, limit: int) -> list[HumanTask]:
        due = sorted(
            (
                t
                for t in self._transaction().latest_rows(TASKS).values()
                if t.status.is_active and t.sla_due_at <= now
            ),
            key=lambda t: (t.sla_due_at, t.task_id),
        )
        return due[:limit]

    async def add_note(self, note: HumanTaskNote) -> HumanTaskNote:
        transaction = self._transaction()
        if note.task_id not in transaction.latest_rows(TASKS):
            raise NotFound(f"human task {note.task_id} does not exist")
        lock_or_conflict(transaction, NOTES, note.note_id)
        rows = transaction.rows(NOTES)
        if note.note_id in rows:
            raise AlreadyExists(f"note {note.note_id} already exists")
        rows[note.note_id] = note
        return note

    async def list_notes(self, task_id: HumanTaskId, *, limit: int) -> list[HumanTaskNote]:
        notes = sorted(
            (n for n in self._transaction().latest_rows(NOTES).values() if n.task_id == task_id),
            key=lambda n: (n.created_at, n.note_id),
        )
        return notes[:limit]

    def _locked_active(self, task_id: HumanTaskId, expected_version: int) -> HumanTask:
        transaction = self._transaction()
        lock_or_conflict(transaction, TASKS, task_id)
        stored = transaction.rows(TASKS).get(task_id)
        if stored is None:
            raise NotFound(f"human task {task_id} does not exist")
        if stored.version != expected_version:
            raise ConcurrencyConflict(
                f"human task {task_id} changed since version {expected_version}"
            )
        if not stored.status.is_active:
            raise ConcurrencyConflict(f"human task {task_id} is already {stored.status}")
        return stored
