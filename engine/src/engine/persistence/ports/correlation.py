"""`CorrelationRepository` (`correlation`): external reference → waiting traversal.
Written by `ACT` `correlate`; read by event intake."""

from datetime import datetime
from typing import Protocol

from engine.domain.correlation import Correlation
from engine.domain.traversal import TraversalId
from engine.persistence.ports.results import InsertResult


class CorrelationRepository(Protocol):
    async def register(self, correlation: Correlation) -> InsertResult[Correlation]:
        """Idempotent on `(tenant_id, source, correlation_key)`: an existing registration is
        returned as `Existing` unchanged (even if it belongs to another traversal; the caller
        decides). A re-run `ACT` visit therefore registers once."""
        ...

    async def lookup(
        self, tenant_id: str, source: str, correlation_key: str, *, now: datetime
    ) -> Correlation | None:
        """The live registration for the key (`now < expires_at`), or None."""
        ...

    async def list_for_traversal(
        self, traversal_id: TraversalId, *, now: datetime, limit: int
    ) -> list[Correlation]:
        """The traversal's live registrations, oldest first (`registered_at`, then source and
        key): what its waits can be answered by (the builder preview's default event key)."""
        ...

    async def expire(self, *, now: datetime, limit: int) -> int:
        """Delete up to `limit` registrations with `expires_at <= now`; returns how many."""
        ...
