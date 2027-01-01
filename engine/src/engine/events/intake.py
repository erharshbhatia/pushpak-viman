"""Event intake: verify → normalize → inbox (unique) → correlate → signal.

One unit of work per webhook: the inbox row, the correlation lookup, and the signal commit
together; the caller acknowledges only after that commit, then workers are notified. A bad
signature stores nothing (401). Duplicates (same source and event id) are acknowledged
without a second signal; an event with no registered correlation is held
`UNMATCHED` for the TTL and delivered when the correlation appears.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import timedelta
from uuid import UUID

from engine.domain.clock import Clock
from engine.domain.ids import IdGenerator
from engine.domain.inbox import InboxEvent, InboxStatus
from engine.domain.traversal import TraversalId
from engine.events.signals import dedupe_key, event_signal
from engine.events.signature import is_valid_signature
from engine.events.sources import (
    EventSource,
    EventSourceRegistry,
    InvalidBody,
    NormalizedEvent,
)
from engine.observability.logging import get_logger
from engine.observability.tracing import NoOpTracer, SpanHandle, SpanKind, SpanSpec, Tracer
from engine.persistence.ports.notifier import WakeupNotifier
from engine.persistence.ports.results import Existing
from engine.persistence.ports.uow import UnitOfWorkFactory

log = get_logger(__name__)

_SOURCE_NAME_LIMIT = 64
"""An unknown source name comes from the URL: only this much of it is logged or echoed."""


@dataclass(frozen=True, slots=True, kw_only=True)
class EventAccepted:
    inbox_id: UUID
    status: InboxStatus
    traversal_id: UUID | None = None
    duplicate: bool = False


@dataclass(frozen=True, slots=True, kw_only=True)
class EventRejected:
    status_code: int
    """401 bad or missing signature, 404 unknown source, 400 malformed body."""
    reason: str


type IntakeResult = EventAccepted | EventRejected


class EventIntake:
    def __init__(
        self,
        *,
        sources: EventSourceRegistry,
        uow_factory: UnitOfWorkFactory,
        notifier: WakeupNotifier,
        clock: Clock,
        ids: IdGenerator,
        tenant_id: str,
        unmatched_ttl: timedelta,
        tracer: Tracer | None = None,
    ) -> None:
        """`tracer` records one root span per webhook whose signature was valid: what was
        decided, never the body. A request from an unknown source or with a bad signature is
        logged and counted by its HTTP status only, so nobody who merely reaches the URL can
        write traces."""
        self._tracer: Tracer = tracer if tracer is not None else NoOpTracer()
        self._sources = sources
        self._uow_factory = uow_factory
        self._notifier = notifier
        self._clock = clock
        self._ids = ids
        self._tenant_id = tenant_id
        self._unmatched_ttl = unmatched_ttl

    async def receive(
        self, source_name: str, raw_body: bytes, headers: Mapping[str, str]
    ) -> IntakeResult:
        source = self._sources.get(source_name)
        if source is None:
            shown = source_name[:_SOURCE_NAME_LIMIT]
            log.warning("webhook.unknown_source", source=shown)
            return EventRejected(status_code=404, reason=f"unknown event source {shown!r}")
        header = _header(headers, source.spec.signature_header)
        if not is_valid_signature(source.secret, raw_body, header):
            log.warning(
                "webhook.bad_signature", source=source_name, has_secret=source.secret is not None
            )
            return EventRejected(status_code=401, reason="invalid signature")
        spec = SpanSpec(
            kind=SpanKind.INTAKE,
            name="webhook",
            tags=("intake:webhook", f"source:{source.name}"),
            metadata={"source": source.name},
        )
        with self._tracer.span(spec) as span:
            return await self._receive(source, raw_body, span)

    async def _receive(
        self, source: EventSource, raw_body: bytes, span: SpanHandle
    ) -> IntakeResult:
        source_name = source.name
        normalized = source.normalize(raw_body)
        if isinstance(normalized, InvalidBody):
            log.warning("webhook.invalid_body", source=source_name, reason=normalized.reason)
            return _rejected(span, 400, "INVALID_BODY", normalized.reason)
        accepted = await self._store(source, normalized)
        if accepted.traversal_id is not None and not accepted.duplicate:
            await self._notifier.notify(TraversalId(accepted.traversal_id))
        log.info(
            "webhook.accepted",
            source=source_name,
            event_id=normalized.event_id,
            status=accepted.status.value,
            duplicate=accepted.duplicate,
            traversal_id=str(accepted.traversal_id) if accepted.traversal_id else None,
        )
        result = "duplicate" if accepted.duplicate else accepted.status.value.lower()
        span.update(
            metadata={
                "result": result,
                "status_code": 200,
                "dedupe_key": dedupe_key(source.name, normalized.event_id),
                "inbox_id": str(accepted.inbox_id),
                "inbox_status": accepted.status.value,
                "duplicate": accepted.duplicate,
                "traversal_id": str(accepted.traversal_id) if accepted.traversal_id else None,
            },
            tags=(f"webhook:{result}",),
        )
        return accepted

    async def _store(
        self,
        source: EventSource,
        normalized: NormalizedEvent,
    ) -> EventAccepted:
        now = self._clock.now()
        key = normalized.correlation_key
        async with self._uow_factory() as uow:
            await uow.event_inbox.lock_key(
                self._tenant_id, correlation_source=source.correlation_source, key=key
            )
            correlation = await uow.correlations.lookup(
                self._tenant_id, source.correlation_source, key, now=now
            )
            traversal_id = correlation.traversal_id if correlation is not None else None
            event = InboxEvent(
                inbox_id=self._ids.new(),
                tenant_id=self._tenant_id,
                source=source.name,
                event_id=normalized.event_id,
                kind=source.kind,
                correlation_key=key,
                status=InboxStatus.MATCHED if traversal_id else InboxStatus.UNMATCHED,
                payload=normalized.payload,
                received_at=now,
                expires_at=now + self._unmatched_ttl,
                traversal_id=traversal_id,
                matched_at=now if traversal_id else None,
            )
            stored = await uow.event_inbox.store(event)
            if isinstance(stored, Existing):
                existing = stored.value
                return EventAccepted(
                    inbox_id=existing.inbox_id,
                    status=existing.status,
                    traversal_id=existing.traversal_id,
                    duplicate=True,
                )
            if traversal_id is not None:
                await uow.signals.store(
                    event_signal(event, traversal_id, signal_id=self._ids.new(), now=now)
                )
            await uow.commit()
        return EventAccepted(
            inbox_id=event.inbox_id, status=event.status, traversal_id=traversal_id
        )


def _header(headers: Mapping[str, str], name: str) -> str | None:
    wanted = name.lower()
    return next((value for key, value in headers.items() if key.lower() == wanted), None)


def _rejected(span: SpanHandle, status_code: int, category: str, reason: str) -> EventRejected:
    """A signed webhook's rejection, marked on its span. `reason` is free text about the body
    (today a count of validation errors, never the body itself), so it is the error detail,
    sent only when content capture is on; the category is always sent."""
    span.update(
        metadata={"result": "rejected", "status_code": status_code},
        error=category,
        error_detail=reason,
        tags=("webhook:rejected",),
    )
    return EventRejected(status_code=status_code, reason=reason)
