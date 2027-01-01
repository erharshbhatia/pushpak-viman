"""`GraphRepository` (`graph`): published, immutable graph versions."""

from datetime import datetime
from typing import Protocol

from engine.domain.graph_record import GraphVersionRef, PublishedGraph
from engine.persistence.ports.results import Cursor, InsertResult, Page


class GraphRepository(Protocol):
    async def publish(self, graph: PublishedGraph) -> InsertResult[PublishedGraph]:
        """Insert `graph` if `(tenant_id, graph_id, version)` is new (`Created`); otherwise
        insert nothing and return the stored row (`Existing`). The caller compares checksums:
        a different checksum under the same version is a publishing error, never an update.

        Publishing a draft treats `Existing` as a conflict, never as success: its
        unit of work's first write is `graph_drafts.delete(..., expected_revision=r)`, then
        `next_version`, then `publish` (see `next_version`)."""
        ...

    async def get(self, tenant_id: str, graph_id: str, version: int) -> PublishedGraph | None: ...

    async def list_published(
        self, tenant_id: str, *, limit: int, after: Cursor | None = None
    ) -> Page[PublishedGraph]:
        """PUBLISHED (not retired) graphs of a tenant ordered by `(graph_id, version)` (graph
        ids in code-point order), at most `limit` per page."""
        ...

    async def next_version(self, tenant_id: str, graph_id: str) -> int:
        """`max(version) + 1` for `graph_id` (1 for a graph id never published); retired
        versions count, so a number is never reused. It is a plain read: two concurrent
        publishers may get the same number.

        The draft publish unit of work serializes on the draft row instead. Its first
        write is `graph_drafts.delete(tenant_id, graph_id, expected_revision=r)`, which locks
        the draft (a second publisher of the same draft waits, then gets `ConcurrencyConflict`
        or `NotFound`); only then `next_version` and `publish`. An `Existing` or
        `ConcurrencyConflict` from `publish` is a conflict (roll back, report it), never a
        success. Importing a version (no draft) takes the same view of `Existing`."""
        ...

    async def list_versions(
        self, tenant_id: str, graph_id: str, *, limit: int, after: Cursor | None = None
    ) -> Page[PublishedGraph]:
        """Every version of `graph_id` (published and retired), ascending, at most `limit`."""
        ...

    async def retire(
        self, tenant_id: str, graph_id: str, version: int, *, now: datetime, by: str
    ) -> PublishedGraph:
        """Mark a PUBLISHED version RETIRED (`retired_at = now`, `retired_by = by`) and return
        it. Raises `NotFound` for an unknown version and `ConcurrencyConflict` if it is
        already retired. Whether retiring is allowed (not the active version) is the caller's
        rule: the caller checks the active pointer after this call in the same unit of work,
        because `ActiveGraphRepository.set` of this version holds a share lock that `retire`
        waits for, so a pointer set concurrently is visible by then."""
        ...

    async def list_resolvable(
        self, tenant_id: str, *, limit: int, after: Cursor | None = None
    ) -> Page[PublishedGraph]:
        """Every version a traversal may be pinned to (PUBLISHED and RETIRED), ordered by
        `(graph_id, version)` (graph ids in code-point order), at most `limit` per page
        (registry preload)."""
        ...

    async def list_resolvable_refs(
        self, tenant_id: str, *, limit: int, after: Cursor | None = None
    ) -> Page[GraphVersionRef]:
        """What `list_resolvable` lists (PUBLISHED and RETIRED, same order and cursor), without
        the specs: a reload reads this and then `get`s only the versions it does not hold."""
        ...
