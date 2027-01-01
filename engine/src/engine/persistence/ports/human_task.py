"""`HumanTaskRepository` (`human_task`, `human_task_note`): tasks handed to people.

State changes are version-checked (`ConcurrencyConflict` on a stale `expected_version`);
which transitions are allowed is the humans use cases' decision, except the invariants
the table enforces (one active task per traversal, released tasks carry an outcome).
"""

from collections.abc import Mapping
from datetime import datetime
from typing import Protocol
from uuid import UUID

from engine.domain.human_task import HumanTask, HumanTaskId, HumanTaskNote
from engine.domain.values import JsonValue
from engine.persistence.ports.results import Cursor, Page


class HumanTaskRepository(Protocol):
    async def create(self, task: HumanTask) -> HumanTask:
        """Insert a new task. Raises `AlreadyExists` if the id exists or the traversal already
        has an active (`OPEN`/`CLAIMED`) task."""
        ...

    async def get(self, task_id: HumanTaskId) -> HumanTask | None: ...

    async def get_active_for_traversal(self, traversal_id: UUID) -> HumanTask | None:
        """The traversal's `OPEN` or `CLAIMED` task, if any (at most one exists)."""
        ...

    async def claim(
        self, task_id: HumanTaskId, *, agent: str, expected_version: int, now: datetime
    ) -> HumanTask:
        """Set `CLAIMED` with `assignee`; version + 1. Raises `NotFound`, or
        `ConcurrencyConflict` when the version moved or the task is not active."""
        ...

    async def release(
        self,
        task_id: HumanTaskId,
        *,
        outcome: Mapping[str, JsonValue],
        expected_version: int,
        now: datetime,
    ) -> HumanTask:
        """Set `RELEASED` with `outcome`; version + 1. Raises `NotFound`, or
        `ConcurrencyConflict` when the version moved or the task is not active."""
        ...

    async def cancel_active(self, traversal_id: UUID, *, now: datetime) -> HumanTask | None:
        """Cancel the traversal's active task, if any (its wait ended without a release: SLA
        breach or cancel); version + 1. Returns the cancelled task, or None."""
        ...

    async def list_open(
        self, tenant_id: str, *, queue: str | None, limit: int, after: Cursor | None = None
    ) -> Page[HumanTask]:
        """Active tasks (all queues when `queue` is None), soonest SLA first (keyset pages)."""
        ...

    async def list_sla_due(self, *, now: datetime, limit: int) -> list[HumanTask]:
        """Active tasks with `sla_due_at <= now`, soonest first."""
        ...

    async def add_note(self, note: HumanTaskNote) -> HumanTaskNote:
        """Append a note to the task's thread. Raises `NotFound` for an unknown task."""
        ...

    async def list_notes(self, task_id: HumanTaskId, *, limit: int) -> list[HumanTaskNote]:
        """The task's thread, oldest first."""
        ...
