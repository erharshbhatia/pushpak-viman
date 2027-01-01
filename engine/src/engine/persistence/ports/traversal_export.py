"""`TraversalExportRepository` (`traversal_export`): how far a tenant's export has come.

One row per tenant. A worker claims it by moving `next_run_at` past a lease, so one worker sends
at a time, and saving is fenced by that lease.
"""

from datetime import datetime
from typing import Protocol

from engine.domain.traversal_export import TraversalExportCursor


class TraversalExportRepository(Protocol):
    async def claim(
        self, tenant_id: str, *, now: datetime, lease_until: datetime
    ) -> TraversalExportCursor | None:
        """The tenant's cursor, now due again at `lease_until`, when it was due at `now`; a tenant
        without one gets a new cursor. None when it is not due or another worker holds it."""
        ...

    async def save(
        self, cursor: TraversalExportCursor, *, lease: datetime
    ) -> TraversalExportCursor:
        """Store the cursor. Raises `LeaseLost` unless it is still claimed under `lease`."""
        ...
