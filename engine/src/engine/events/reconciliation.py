"""Unmatched events past their TTL move to `EXPIRED`: the operators' reconciliation list
(never silently dropped); expired correlations are deleted. Run periodically
(worker tick) or on demand."""

from engine.domain.clock import Clock
from engine.domain.inbox import InboxEvent
from engine.observability.logging import get_logger
from engine.persistence.ports.uow import UnitOfWorkFactory

log = get_logger(__name__)


class InboxReconciler:
    def __init__(self, *, uow_factory: UnitOfWorkFactory, clock: Clock, batch_size: int) -> None:
        self._uow_factory = uow_factory
        self._clock = clock
        self._batch_size = batch_size

    async def expire_due(self) -> int:
        """Expire one batch of unmatched events whose TTL passed; returns how many."""
        async with self._uow_factory() as uow:
            expired = await uow.event_inbox.expire_unmatched(
                now=self._clock.now(), limit=self._batch_size
            )
            await uow.commit()
        for event in expired:
            log.warning(
                "webhook.unmatched_expired",
                source=event.source,
                event_id=event.event_id,
                inbox_id=str(event.inbox_id),
            )
        return len(expired)

    async def list_expired(self, tenant_id: str, *, limit: int) -> list[InboxEvent]:
        async with self._uow_factory() as uow:
            return await uow.event_inbox.list_expired(tenant_id, limit=limit)


class CorrelationExpirer:
    """Deletes correlations past their TTL (a bounded batch per worker tick), so the table
    does not grow and a reused reference starts clean."""

    def __init__(self, *, uow_factory: UnitOfWorkFactory, clock: Clock, batch_size: int) -> None:
        self._uow_factory = uow_factory
        self._clock = clock
        self._batch_size = batch_size

    async def expire_due(self) -> int:
        async with self._uow_factory() as uow:
            expired = await uow.correlations.expire(now=self._clock.now(), limit=self._batch_size)
            await uow.commit()
        if expired:
            log.info("correlation.expired", count=expired)
        return expired
