"""Durable timers (`traversal_timer`): claimed by the worker and turned into signals."""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from uuid import UUID


class TimerPurpose(StrEnum):
    WAIT = "WAIT"
    """A `WAIT_TIMER` delay."""
    TIMEOUT = "TIMEOUT"
    """A `WAIT_EVENT` deadline."""
    SLA = "SLA"
    """A `HANDOFF` SLA."""
    PROMPT_EXPIRY = "PROMPT_EXPIRY"
    """A pending question expires."""


@dataclass(frozen=True, slots=True, kw_only=True)
class Timer:
    timer_id: UUID
    tenant_id: str
    traversal_id: UUID
    node_id: str
    purpose: TimerPurpose
    due_at: datetime
    fired_at: datetime | None = None
    cancelled_at: datetime | None = None

    @property
    def is_live(self) -> bool:
        return self.fired_at is None and self.cancelled_at is None
