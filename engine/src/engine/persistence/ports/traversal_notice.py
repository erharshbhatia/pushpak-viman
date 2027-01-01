"""`TraversalNoticeRepository` (`traversal_notices`): endings and handoffs waiting to be told to
a connector.

`add` runs in the unit of work that commits the ending or handoff and is idempotent on the
dedupe key. Workers claim due rows with `SKIP LOCKED` and push them past a lease, so a notice
whose sender died is claimed again once the lease runs out. `mark_sent` and `mark_failed` are
fenced by that lease: a sender whose lease ran out, and whose notice another worker
claimed, cannot overwrite the newer attempt.
"""

from datetime import datetime
from typing import Protocol
from uuid import UUID

from engine.domain.traversal import TraversalId
from engine.domain.traversal_notice import TraversalNotice
from engine.persistence.ports.results import InsertResult


class TraversalNoticeRepository(Protocol):
    async def add(self, notice: TraversalNotice) -> InsertResult[TraversalNotice]:
        """Insert a `PENDING` row; `Existing` when `(tenant, dedupe_key)` is taken."""
        ...

    async def claim_due(
        self, *, now: datetime, lease_until: datetime, limit: int
    ) -> list[TraversalNotice]:
        """Up to `limit` `PENDING`/`FAILED` rows due at `now`, oldest first, skipping rows another
        unit of work holds; each claimed row is due again at `lease_until`."""
        ...

    async def mark_sent(
        self, notice_id: UUID, *, lease: datetime, now: datetime
    ) -> TraversalNotice:
        """`SENT` with `sent_at = now`, counting the attempt. Raises `NotFound`, or `LeaseLost`
        unless the row is still claimed under `lease` (its `next_attempt_at` from `claim_due`)."""
        ...

    async def mark_failed(
        self, notice_id: UUID, *, lease: datetime, error: str, retry_at: datetime | None
    ) -> TraversalNotice:
        """Count a failed attempt: `FAILED` due again at `retry_at`, or `DEAD` when `retry_at`
        is None. Raises `NotFound`, or `LeaseLost` as `mark_sent`."""
        ...

    async def list_for_traversal(
        self, traversal_id: TraversalId, *, limit: int
    ) -> list[TraversalNotice]:
        """Up to `limit` of the traversal's notices, oldest first."""
        ...
