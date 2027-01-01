"""Correlation registration for `ACT` `correlate` and the hook event intake plugs into.

After a confirmed write, the `ACT` node registers `(source, key) → traversal` so the
provider's callback can find the waiting traversal. Callbacks can arrive before that: event intake
keeps them as unmatched inbox rows and implements `CorrelationRegisteredListener` to deliver them,
inside the registration's unit of work, the moment the correlation exists.
"""

from datetime import timedelta
from typing import Protocol

from engine.domain.clock import Clock
from engine.domain.correlation import Correlation
from engine.domain.traversal import TraversalId
from engine.observability.logging import get_logger
from engine.persistence.ports.results import Created
from engine.persistence.ports.uow import UnitOfWork, UnitOfWorkFactory
from engine.tools.results import Correlated

log = get_logger(__name__)


class CorrelationRegisteredListener(Protocol):
    async def on_registered(self, uow: UnitOfWork, correlation: Correlation) -> None:
        """Called once per new registration, inside its unit of work (before commit): deliver
        inbox events for `(source, key)` that arrived earlier. Must not commit."""
        ...


class NoCorrelationListener:
    async def on_registered(self, uow: UnitOfWork, correlation: Correlation) -> None:
        return None


class CorrelationRegistrar:
    def __init__(
        self,
        uow_factory: UnitOfWorkFactory,
        *,
        clock: Clock,
        tenant_id: str,
        ttl: timedelta,
        listener: CorrelationRegisteredListener | None = None,
    ) -> None:
        self._uow_factory = uow_factory
        self._clock = clock
        self._tenant_id = tenant_id
        self._ttl = ttl
        self._listener = listener or NoCorrelationListener()

    async def register(
        self, *, source: str, key: str, traversal_id: TraversalId, node_id: str
    ) -> Correlated:
        """Idempotent: a re-run visit finds its own registration and changes nothing."""
        now = self._clock.now()
        correlation = Correlation(
            tenant_id=self._tenant_id,
            source=source,
            correlation_key=key,
            traversal_id=traversal_id,
            node_id=node_id,
            registered_at=now,
            expires_at=now + self._ttl,
        )
        async with self._uow_factory() as uow:
            registered = await uow.correlations.register(correlation)
            if isinstance(registered, Created):
                await self._listener.on_registered(uow, correlation)
            await uow.commit()
        conflict = registered.value.traversal_id != traversal_id
        if conflict:
            log.warning(
                "correlation.conflict",
                source=source,
                traversal_id=str(traversal_id),
                owner=str(registered.value.traversal_id),
            )
        return Correlated(created=isinstance(registered, Created), conflict=conflict)
