"""Generic scoped counters (`engine.counter.*`): graphs give namespaces their meaning.

An increment names the event it counts (`event_ref`), so a repeated event never counts twice; a
count whose window has passed restarts at 1; a reset starts a new window at 0 and keeps the record
of counted events.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta


@dataclass(frozen=True, slots=True, kw_only=True)
class Counter:
    tenant_id: str
    namespace: str
    subject_key: str
    count: int
    window_started_at: datetime
    last_event_at: datetime
    last_event_ref: str
    version: int
    updated_at: datetime

    def counted(self, event_ref: str, *, window: timedelta, now: datetime) -> "Counter":
        """This counter after counting `event_ref` at `now` (an expired window restarts)."""
        expired = now - self.window_started_at > window
        return Counter(
            tenant_id=self.tenant_id,
            namespace=self.namespace,
            subject_key=self.subject_key,
            count=1 if expired else self.count + 1,
            window_started_at=now if expired else self.window_started_at,
            last_event_at=now,
            last_event_ref=event_ref,
            version=self.version + 1,
            updated_at=now,
        )

    def reset(self, *, now: datetime) -> "Counter":
        return Counter(
            tenant_id=self.tenant_id,
            namespace=self.namespace,
            subject_key=self.subject_key,
            count=0,
            window_started_at=now,
            last_event_at=self.last_event_at,
            last_event_ref=self.last_event_ref,
            version=self.version + 1,
            updated_at=now,
        )


def first_count(
    *, tenant_id: str, namespace: str, subject_key: str, event_ref: str, now: datetime
) -> Counter:
    """The counter created by its first counted event."""
    return Counter(
        tenant_id=tenant_id,
        namespace=namespace,
        subject_key=subject_key,
        count=1,
        window_started_at=now,
        last_event_at=now,
        last_event_ref=event_ref,
        version=1,
        updated_at=now,
    )
