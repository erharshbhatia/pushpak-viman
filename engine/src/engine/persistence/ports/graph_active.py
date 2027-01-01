"""`ActiveGraphRepository` (`graph_active`): the active-version pointer per graph id."""

from datetime import datetime
from typing import Protocol

from engine.domain.graph_record import ActiveVersion
from engine.persistence.ports.results import Cursor, Page


class ActiveGraphRepository(Protocol):
    async def get(self, tenant_id: str, graph_id: str) -> ActiveVersion | None: ...

    async def lock_active_set(self, tenant_id: str) -> None:
        """Serialize changes to the tenant's set of active versions until the unit of work
        ends. Every unit of work that may move a pointer (activate, publish with activation,
        import with activation) takes it first, then reads the pointers and checks that the
        active roots still declare distinct intents. Postgres waits for the holder
        (a transaction-scoped advisory lock); the memory twin cannot wait and raises
        `ConcurrencyConflict` while another unit of work holds it."""
        ...

    async def set(
        self, tenant_id: str, graph_id: str, version: int, *, now: datetime, by: str
    ) -> ActiveVersion:
        """Point `graph_id` at `version` (insert or replace; last writer wins) and return the
        pointer. The target must be a PUBLISHED version: raises `NotFound` if `graph_id@version`
        was never stored and `ConcurrencyConflict` if it is RETIRED.

        The target row stays share-locked until the unit of work ends, so a concurrent
        `GraphRepository.retire` of it waits for this commit (and a `set` behind an
        uncommitted retire waits, then sees RETIRED). Which versions may be activated (root
        graphs only) is the caller's rule."""
        ...

    async def clear(self, tenant_id: str, graph_id: str) -> ActiveVersion | None:
        """Remove the pointer of `graph_id` (take it offline) and return the removed
        pointer, or None when there was none. New traversals of `graph_id` then start on no
        version; traversals already running keep their pinned versions."""
        ...

    async def list_active(
        self, tenant_id: str, *, limit: int, after: Cursor | None = None
    ) -> Page[ActiveVersion]:
        """Active pointers of a tenant ordered by graph id (code-point order), at most `limit`
        per page."""
        ...
