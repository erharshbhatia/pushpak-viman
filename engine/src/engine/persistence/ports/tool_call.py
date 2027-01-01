"""`ToolCallRepository` (`tool_call`): the ACT protocol's intent log and every call's evidence."""

from typing import Protocol
from uuid import UUID

from engine.domain.tool_call import ToolCallOutcome, ToolCallRecord
from engine.domain.traversal import TraversalId
from engine.persistence.ports.results import Cursor, InsertResult, Page


class ToolCallRepository(Protocol):
    async def begin(self, record: ToolCallRecord) -> InsertResult[ToolCallRecord]:
        """Record a write's intent (`PENDING`, with an idempotency key) before calling.

        Idempotent on `(tenant_id, idempotency_key)`: an existing row for the key is returned
        as `Existing` (whatever its status) and nothing is written. Two concurrent `begin`s of
        one key: exactly one gets `Created` (Postgres waits on the unique index; the memory
        twin reports the loser as `ConcurrencyConflict` until the winner commits)."""
        ...

    async def record(self, record: ToolCallRecord) -> None:
        """Insert a settled call without an idempotency key (a read's evidence)."""
        ...

    async def mark_confirmed(self, tool_call_id: UUID, outcome: ToolCallOutcome) -> ToolCallRecord:
        """Settle as `CONFIRMED`. Allowed from `PENDING` or `UNKNOWN` (a reconcile); a row
        already `CONFIRMED`/`FAILED` raises `ConcurrencyConflict`; a missing row `NotFound`.
        `outcome.attempts` adds to the stored count."""
        ...

    async def mark_failed(self, tool_call_id: UUID, outcome: ToolCallOutcome) -> ToolCallRecord:
        """Settle as `FAILED` (needs `outcome.error_category`); same transitions as above."""
        ...

    async def mark_unknown(self, tool_call_id: UUID, outcome: ToolCallOutcome) -> ToolCallRecord:
        """Record an unknown outcome (`PENDING` → `UNKNOWN`, or still `UNKNOWN` after a
        reconcile that could not decide); same guards as above."""
        ...

    async def get(self, tool_call_id: UUID) -> ToolCallRecord | None: ...

    async def get_by_key(self, tenant_id: str, idempotency_key: str) -> ToolCallRecord | None: ...

    async def list_for_traversal(
        self, traversal_id: TraversalId, *, limit: int, after: Cursor | None = None
    ) -> Page[ToolCallRecord]:
        """A traversal's calls in `(visit_seq, tool_call_id)` order (UUIDv7: call order)."""
        ...
