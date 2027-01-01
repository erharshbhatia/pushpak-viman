"""Early-event delivery: when an `ACT` registers a correlation, events that arrived before it
(held `UNMATCHED` in the inbox) are signalled to the traversal.

Runs inside the registration's unit of work (`CorrelationRegistrar.register`, called by the
`ACT` visit), so the registration, the inbox status changes, and the signals commit together.
No notification is needed: the traversal is being walked by the wake that registered, and its
`WAIT_EVENT` reads the mailbox when it opens (early signals buffer).
"""

from engine.domain.clock import Clock
from engine.domain.correlation import Correlation
from engine.domain.ids import IdGenerator
from engine.domain.traversal import TraversalId
from engine.events.signals import event_signal
from engine.events.sources import EventSourceRegistry
from engine.observability.logging import get_logger
from engine.persistence.ports.errors import ConcurrencyConflict
from engine.persistence.ports.uow import UnitOfWork

log = get_logger(__name__)

DELIVERY_LIMIT = 100
"""Unmatched events delivered per source and key (far above any real provider's retries)."""


class UnmatchedEventDelivery:
    """Implements the `CorrelationRegisteredListener`."""

    def __init__(self, *, sources: EventSourceRegistry, clock: Clock, ids: IdGenerator) -> None:
        self._sources = sources
        self._clock = clock
        self._ids = ids

    async def on_registered(self, uow: UnitOfWork, correlation: Correlation) -> None:
        now = self._clock.now()
        names = {s.name for s in self._sources.routed_by(correlation.source)} | {correlation.source}
        await uow.event_inbox.lock_key(
            correlation.tenant_id,
            correlation_source=correlation.source,
            key=correlation.correlation_key,
        )
        delivered = 0
        for name in sorted(names):
            events = await uow.event_inbox.list_unmatched_by_key(
                correlation.tenant_id,
                source=name,
                correlation_key=correlation.correlation_key,
                limit=DELIVERY_LIMIT,
            )
            for event in events:
                if event.expires_at <= now:
                    continue  # past its TTL: the operators' list, not the traversal
                try:
                    await uow.event_inbox.mark_matched(
                        event.inbox_id, traversal_id=correlation.traversal_id, now=now
                    )
                except ConcurrencyConflict:
                    continue  # expired meanwhile; never abort the registration for it
                signal = event_signal(
                    event, correlation.traversal_id, signal_id=self._ids.new(), now=now
                )
                await uow.signals.store(signal)
                delivered += 1
        if delivered:
            log.info(
                "correlation.delivered_unmatched",
                traversal_id=str(TraversalId(correlation.traversal_id)),
                source=correlation.source,
                events=delivered,
            )
