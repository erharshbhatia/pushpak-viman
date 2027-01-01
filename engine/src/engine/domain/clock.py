"""Injected time: nothing else in the engine reads the wall clock."""

from datetime import UTC, datetime, timedelta
from typing import Protocol

from engine.domain.errors import EngineError


class NaiveDatetimeError(EngineError):
    """A datetime without a timezone was given where UTC is required."""


class Clock(Protocol):
    """Source of the current time. Always returns a timezone-aware UTC datetime."""

    def now(self) -> datetime: ...


class SystemClock:
    """The real wall clock (UTC). Used only through the container."""

    def now(self) -> datetime:
        return datetime.now(UTC)


class FrozenClock:
    """A clock that only moves when told to; for tests, the simulator, and replays."""

    def __init__(self, at: datetime) -> None:
        self._now = _require_utc(at)

    def now(self) -> datetime:
        return self._now

    def advance(self, delta: timedelta) -> datetime:
        """Move the clock forward by `delta` and return the new time."""
        self._now = self._now + delta
        return self._now

    def set(self, at: datetime) -> None:
        """Jump to `at` (must be timezone-aware)."""
        self._now = _require_utc(at)


def _require_utc(at: datetime) -> datetime:
    if at.tzinfo is None or at.utcoffset() is None:
        raise NaiveDatetimeError(f"expected a timezone-aware datetime, got {at!r}")
    return at.astimezone(UTC)
