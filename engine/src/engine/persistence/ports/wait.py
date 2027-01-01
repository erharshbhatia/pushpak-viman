"""`WaitRepository` (`traversal_wait`): what a traversal waits for (at most one row).

Routing an external event by its key is `CorrelationRepository`'s job.
"""

from typing import Protocol

from engine.domain.traversal import TraversalId
from engine.domain.wait import TraversalWait


class WaitRepository(Protocol):
    async def open(self, wait: TraversalWait) -> None:
        """Record the open wait. Raises `AlreadyExists` if the traversal already has one."""
        ...

    async def get_open(self, traversal_id: TraversalId) -> TraversalWait | None: ...

    async def close(self, traversal_id: TraversalId) -> bool:
        """Delete the open wait; True if there was one (history is in `node_visit`)."""
        ...
