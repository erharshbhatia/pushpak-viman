"""An inbox event as a traversal signal (shared by intake and early-event delivery).

The dedupe key is `<source>:<event_id>`, so an event reaching a traversal twice (a duplicate
webhook, or intake racing delivery-on-registration) is one signal. The payload
is the validated body, which `WAIT_EVENT` saves to its `save_as`.
"""

from datetime import datetime
from uuid import UUID

from engine.domain.inbox import EventKind, InboxEvent
from engine.domain.signal import Signal, SignalKind, StoredSignal

SIGNAL_KINDS = {EventKind.AUTHORITATIVE: SignalKind.EVENT, EventKind.HINT: SignalKind.HINT}


def dedupe_key(source: str, event_id: str) -> str:
    return f"{source}:{event_id}"


def event_signal(
    event: InboxEvent, traversal_id: UUID, *, signal_id: UUID, now: datetime
) -> StoredSignal:
    return StoredSignal(
        signal_id=signal_id,
        tenant_id=event.tenant_id,
        traversal_id=traversal_id,
        signal=Signal(
            kind=SIGNAL_KINDS[event.kind],
            dedupe_key=dedupe_key(event.source, event.event_id),
            source=event.source,
            payload=dict(event.payload),
            correlation_key=event.correlation_key,
        ),
        received_at=now,
    )
