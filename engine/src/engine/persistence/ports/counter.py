"""`CounterRepository` (`counter`, `counter_event`): generic scoped counters with event dedupe."""

from datetime import datetime, timedelta
from typing import Protocol

from engine.domain.counter import Counter
from engine.persistence.ports.results import InsertResult


class CounterRepository(Protocol):
    async def get(self, tenant_id: str, namespace: str, subject_key: str) -> Counter | None:
        """The counter, or None if nothing was ever counted or reset for the subject."""
        ...

    async def increment(
        self,
        tenant_id: str,
        namespace: str,
        subject_key: str,
        *,
        event_ref: str,
        window: timedelta,
        now: datetime,
    ) -> InsertResult[Counter]:
        """Count `event_ref` once. `Created(counter)` when counted (a window older than
        `window` restarts at 1); `Existing(counter)` when this event was already counted for
        the subject (even before a reset), with nothing written.

        Concurrency: increments of one subject serialize on the counter row (Postgres
        `FOR UPDATE`), so parallel increments with distinct refs all count and a repeated ref
        counts once. The memory twin reports an overlapping transaction as
        `ConcurrencyConflict`."""
        ...

    async def reset(
        self, tenant_id: str, namespace: str, subject_key: str, *, now: datetime
    ) -> Counter | None:
        """Set the count to 0 and start a new window at `now`; counted events stay recorded.
        None (nothing written) when the counter does not exist."""
        ...
