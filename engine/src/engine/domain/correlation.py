"""Correlations: an external reference → the traversal waiting for its callback.

Registered by an `ACT` node's `correlate` after a confirmed write; event intake routes
callbacks only through them, and delivers events that arrived before the registration.
"""

from dataclasses import dataclass
from datetime import datetime

from engine.domain.traversal import TraversalId


@dataclass(frozen=True, slots=True, kw_only=True)
class Correlation:
    tenant_id: str
    source: str
    """The event source (`WAIT_EVENT.source`), e.g. a provider's callback name."""
    correlation_key: str
    """The backend reference the callback carries."""
    traversal_id: TraversalId
    node_id: str
    """The `ACT` node that registered it."""
    registered_at: datetime
    expires_at: datetime

    def is_live(self, now: datetime) -> bool:
        return now < self.expires_at
