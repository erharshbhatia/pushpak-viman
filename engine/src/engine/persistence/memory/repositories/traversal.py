"""Memory twin of `PostgresTraversalRepository`.

Leases use row-lock emulation: a conditional `UPDATE` in Postgres locks the row, so
a concurrent acquirer waits and then finds the lease taken; here it finds the row locked and
gets the same answer (None / `LeaseLost`) without waiting.
"""

from collections.abc import Sequence
from dataclasses import replace
from datetime import datetime

from engine.domain.case import CaseId
from engine.domain.traversal import Traversal, TraversalId, TraversalStatus
from engine.persistence.memory.repositories.locking import lock_or_conflict
from engine.persistence.memory.source import TransactionSource
from engine.persistence.memory.store import Collection
from engine.persistence.ports.errors import AlreadyExists, LeaseLost, NotFound
from engine.persistence.ports.results import Created, Existing, InsertResult

TRAVERSALS: Collection[TraversalId, Traversal] = Collection("engine.traversal")
OPEN_KEYS: Collection[tuple[CaseId, str], None] = Collection("engine.traversal#open")
"""Lock-only: stands in for `uq_traversal_open_per_case_graph`."""


class MemoryTraversalRepository:
    def __init__(self, transaction: TransactionSource) -> None:
        self._transaction = transaction

    async def create(self, traversal: Traversal) -> InsertResult[Traversal]:
        transaction = self._transaction()
        lock_or_conflict(transaction, OPEN_KEYS, (traversal.case_id, traversal.graph_id))
        existing = await self.find_open(traversal.case_id, traversal.graph_id)
        if existing is not None:
            return Existing(existing)
        lock_or_conflict(transaction, TRAVERSALS, traversal.id)
        rows = transaction.rows(TRAVERSALS)
        if traversal.id in rows:
            raise AlreadyExists(f"traversal {traversal.id} already exists")
        rows[traversal.id] = traversal
        return Created(traversal)

    async def get(self, traversal_id: TraversalId) -> Traversal | None:
        return self._transaction().latest_rows(TRAVERSALS).get(traversal_id)

    async def find_open(self, case_id: CaseId, graph_id: str) -> Traversal | None:
        for row in self._transaction().latest_rows(TRAVERSALS).values():
            if row.case_id == case_id and row.graph_id == graph_id and not row.status.is_terminal:
                return row
        return None

    async def list_open_for_cases(
        self, case_ids: Sequence[CaseId], *, limit: int
    ) -> list[Traversal]:
        wanted = set(case_ids)
        rows = [
            row
            for row in self._transaction().latest_rows(TRAVERSALS).values()
            if row.case_id in wanted and not row.status.is_terminal
        ]
        rows.sort(key=lambda row: (row.created_at, row.id))
        return rows[:limit]

    async def list_for_cases(self, case_ids: Sequence[CaseId], *, limit: int) -> list[Traversal]:
        wanted = set(case_ids)
        rows = [
            row
            for row in self._transaction().latest_rows(TRAVERSALS).values()
            if row.case_id in wanted
        ]
        rows.sort(key=lambda row: (row.created_at, row.id), reverse=True)
        return rows[:limit]

    async def acquire_lease(
        self, traversal_id: TraversalId, *, owner: str, until: datetime, now: datetime
    ) -> Traversal | None:
        transaction = self._transaction()
        if not transaction.try_lock_latest(TRAVERSALS, traversal_id):
            return None
        rows = transaction.rows(TRAVERSALS)
        stored = rows.get(traversal_id)
        if stored is None:
            raise NotFound(f"traversal {traversal_id} does not exist")
        expires = stored.lease_expires_at
        is_free = stored.lease_owner is None or (expires is not None and expires < now)
        if not is_free and stored.lease_owner != owner:
            return None
        leased = replace(stored, lease_owner=owner, lease_expires_at=until)
        rows[traversal_id] = leased
        return leased

    async def extend_lease(self, traversal_id: TraversalId, *, owner: str, until: datetime) -> None:
        rows, stored = self._locked(traversal_id, owner=owner)
        rows[traversal_id] = replace(stored, lease_expires_at=until)

    async def save_checkpoint(
        self, traversal: Traversal, *, expected_version: int, owner: str, lease_until: datetime
    ) -> Traversal:
        rows, stored = self._locked(traversal.id, owner=owner, version=expected_version)
        saved = replace(
            stored,
            status=traversal.status,
            frames=traversal.frames,
            wait=traversal.wait,
            prompt=traversal.prompt,
            active_turn=traversal.active_turn,
            last_input_turn_id=traversal.last_input_turn_id,
            last_visit_seq=traversal.last_visit_seq,
            outcome=traversal.outcome,
            updated_at=traversal.updated_at,
            completed_at=traversal.completed_at,
            version=expected_version + 1,
            lease_expires_at=lease_until,
            wake_failures=0,
        )
        rows[traversal.id] = saved
        return saved

    async def record_wake_failure(self, traversal_id: TraversalId, *, owner: str) -> int:
        rows, stored = self._locked(traversal_id, owner=owner)
        counted = replace(stored, wake_failures=stored.wake_failures + 1)
        rows[traversal_id] = counted
        return counted.wake_failures

    async def release_lease(
        self, traversal_id: TraversalId, *, owner: str, expected_version: int
    ) -> Traversal:
        rows, stored = self._locked(traversal_id, owner=owner, version=expected_version)
        released = replace(stored, lease_owner=None, lease_expires_at=None)
        rows[traversal_id] = released
        return released

    async def list_updated(
        self,
        tenant_id: str,
        *,
        after: tuple[datetime, TraversalId] | None,
        until: datetime,
        limit: int,
    ) -> list[Traversal]:
        changed = [
            row
            for row in self._transaction().latest_rows(TRAVERSALS).values()
            if row.tenant_id == tenant_id
            and row.updated_at <= until
            and (after is None or (row.updated_at, row.id) > after)
        ]
        changed.sort(key=lambda row: (row.updated_at, row.id))
        return changed[:limit]

    async def list_expired_walking(self, *, now: datetime, limit: int) -> list[Traversal]:
        expired = [
            row
            for row in self._transaction().latest_rows(TRAVERSALS).values()
            if row.status is TraversalStatus.RUNNING
            and row.lease_expires_at is not None
            and row.lease_expires_at < now
        ]
        expired.sort(key=lambda row: (row.lease_expires_at, row.id))
        return expired[:limit]

    async def count_open_pinned(self, tenant_id: str, graph_id: str, version: int) -> int:
        return sum(
            1
            for row in self._transaction().latest_rows(TRAVERSALS).values()
            if row.tenant_id == tenant_id
            and not row.status.is_terminal
            and (
                (row.graph_id, row.graph_version) == (graph_id, version)
                or any((f.graph_id, f.graph_version) == (graph_id, version) for f in row.frames)
            )
        )

    def _locked(
        self, traversal_id: TraversalId, *, owner: str, version: int | None = None
    ) -> tuple[dict[TraversalId, Traversal], Traversal]:
        """Lock the row and check the fence (owner, and version when given)."""
        transaction = self._transaction()
        if not transaction.try_lock_latest(TRAVERSALS, traversal_id):
            raise LeaseLost(f"traversal {traversal_id} is being written by another worker")
        rows = transaction.rows(TRAVERSALS)
        stored = rows.get(traversal_id)
        if stored is None or stored.lease_owner != owner:
            raise LeaseLost(f"traversal {traversal_id}: lease is not held by {owner}")
        if version is not None and stored.version != version:
            raise LeaseLost(f"traversal {traversal_id}: version is not {version}")
        return rows, stored
