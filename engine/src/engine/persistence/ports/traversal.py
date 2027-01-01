"""`TraversalRepository` (`traversal`): leases, version fencing, recovery, open-per-case."""

from collections.abc import Sequence
from datetime import datetime
from typing import Protocol

from engine.domain.case import CaseId
from engine.domain.traversal import Traversal, TraversalId
from engine.persistence.ports.results import InsertResult


class TraversalRepository(Protocol):
    async def create(self, traversal: Traversal) -> InsertResult[Traversal]:
        """Insert a new traversal (with the creator's lease already set).

        One open traversal per root graph per case (`uq_traversal_open_per_case_graph`):
        if the case already has a non-terminal traversal of `graph_id`, nothing is inserted
        and that traversal is returned as `Existing`. A concurrent unit of work creating the
        same pair may make this raise `ConcurrencyConflict` instead; retry with `find_open`.
        """
        ...

    async def get(self, traversal_id: TraversalId) -> Traversal | None: ...

    async def find_open(self, case_id: CaseId, graph_id: str) -> Traversal | None:
        """The non-terminal traversal of root graph `graph_id` for `case_id`, if any."""
        ...

    async def list_open_for_cases(
        self, case_ids: Sequence[CaseId], *, limit: int
    ) -> list[Traversal]:
        """Non-terminal traversals of these cases, oldest first (resume offers)."""
        ...

    async def list_for_cases(self, case_ids: Sequence[CaseId], *, limit: int) -> list[Traversal]:
        """Traversals of these cases, open and ended, newest first (objective status and
        repeats)."""
        ...

    async def acquire_lease(
        self, traversal_id: TraversalId, *, owner: str, until: datetime, now: datetime
    ) -> Traversal | None:
        """Take the lease if it is free, expired (`lease_expires_at < now`), or already
        `owner`'s; returns the traversal holding the new lease (version unchanged).

        Returns None while another owner holds an unexpired lease; a row locked by a
        concurrent unit of work counts as held. Raises `NotFound` for an unknown traversal.
        """
        ...

    async def extend_lease(self, traversal_id: TraversalId, *, owner: str, until: datetime) -> None:
        """Push the lease out while a long node runs. Raises `LeaseLost` if not `owner`'s."""
        ...

    async def save_checkpoint(
        self, traversal: Traversal, *, expected_version: int, owner: str, lease_until: datetime
    ) -> Traversal:
        """Store the traversal's mutable state (status, frames and pause state, outcome,
        `updated_at`, `completed_at`), reset `wake_failures` to 0, set
        `version = expected_version + 1` and extend the lease to `lease_until`, only if `owner`
        holds the lease at `expected_version`.

        Raises `LeaseLost` otherwise (the lease expired and was taken, or another writer
        checkpointed first); the caller stops walking. Returns the stored traversal.
        """
        ...

    async def record_wake_failure(self, traversal_id: TraversalId, *, owner: str) -> int:
        """Count one wake of the traversal that raised, only while `owner` holds the lease
        (not fenced by version: the wake may have checkpointed before it failed). Returns the
        consecutive failures now recorded; every `save_checkpoint` resets them to 0.
        Raises `LeaseLost` if `owner` does not hold the lease."""
        ...

    async def release_lease(
        self, traversal_id: TraversalId, *, owner: str, expected_version: int
    ) -> Traversal:
        """Clear the lease. Raises `LeaseLost` unless `owner` holds it at `expected_version`."""
        ...

    async def list_updated(
        self,
        tenant_id: str,
        *,
        after: tuple[datetime, TraversalId] | None,
        until: datetime,
        limit: int,
    ) -> list[Traversal]:
        """The tenant's traversals last changed after the `(updated_at, id)` position `after`
        (from the start when None) and no later than `until`, in that order."""
        ...

    async def list_expired_walking(self, *, now: datetime, limit: int) -> list[Traversal]:
        """`RUNNING` traversals whose lease expired before `now` (crash recovery), oldest
        lease first."""
        ...

    async def count_open_pinned(self, tenant_id: str, graph_id: str, version: int) -> int:
        """How many non-terminal traversals of the tenant use `graph_id@version`, either as
        their root graph or in any frame of their frame stack (a running subgraph). A
        traversal is counted once however many of its frames use the version (usage before
        retiring)."""
        ...
