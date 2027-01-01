"""Signals: what wakes a waiting traversal besides a customer turn.

A signal is stored in the traversal's mailbox (`traversal_signal`) with a dedupe key, so a
duplicate delivery is a value (`Existing`), and an early signal waits until its wait opens.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from uuid import UUID

from engine.expr.unknown import Value


class SignalKind(StrEnum):
    EVENT = "EVENT"
    """An authoritative external event for a `WAIT_EVENT` (matched by `source`)."""
    HINT = "HINT"
    """A non-authoritative event: follows the wait node's `hint.<source>` edge."""
    TIMER_FIRED = "TIMER_FIRED"
    """A durable timer fired (payload: `timer_id`, `node_id`, `purpose`)."""
    AGENT_RELEASE = "AGENT_RELEASE"
    """A human released a `HANDOFF`."""
    CANCEL = "CANCEL"


@dataclass(frozen=True, slots=True, kw_only=True)
class Signal:
    kind: SignalKind
    dedupe_key: str
    """Unique per traversal: `<source>:<event_id>`, `timer:<timer_id>`, `release:<task_id>`."""
    source: str | None = None
    payload: Mapping[str, Value] = field(default_factory=dict)
    correlation_key: str | None = None
    """`EVENT`/`HINT`: the reference the event carried; a wait that has a key takes only the
    event for that key."""


@dataclass(frozen=True, slots=True, kw_only=True)
class StoredSignal:
    signal_id: UUID
    tenant_id: str
    traversal_id: UUID
    signal: Signal
    received_at: datetime
    consumed_at: datetime | None = None
    consumed_visit_seq: int | None = None

    @property
    def is_pending(self) -> bool:
        return self.consumed_at is None
