from datetime import UTC, datetime, timedelta, timezone

import pytest

from engine.domain.clock import FrozenClock, NaiveDatetimeError, SystemClock


def test_frozen_clock_returns_the_same_time_until_advanced() -> None:
    clock = FrozenClock(datetime(2026, 9, 27, 9, 30, tzinfo=UTC))

    assert clock.now() == clock.now() == datetime(2026, 9, 27, 9, 30, tzinfo=UTC)
    assert clock.advance(timedelta(minutes=5)) == datetime(2026, 9, 27, 9, 35, tzinfo=UTC)
    assert clock.now() == datetime(2026, 9, 27, 9, 35, tzinfo=UTC)


def test_frozen_clock_normalises_to_utc() -> None:
    ist = timezone(timedelta(hours=5, minutes=30))
    clock = FrozenClock(datetime(2026, 9, 27, 15, 0, tzinfo=ist))

    assert clock.now() == datetime(2026, 9, 27, 9, 30, tzinfo=UTC)
    assert clock.now().tzinfo is UTC


def test_frozen_clock_rejects_naive_datetimes() -> None:
    with pytest.raises(NaiveDatetimeError):
        FrozenClock(datetime(2026, 9, 27, 9, 30))
    clock = FrozenClock(datetime(2026, 9, 27, tzinfo=UTC))
    with pytest.raises(NaiveDatetimeError):
        clock.set(datetime(2026, 9, 28))


def test_system_clock_is_timezone_aware_utc() -> None:
    assert SystemClock().now().tzinfo is UTC
