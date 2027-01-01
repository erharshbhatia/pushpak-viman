"""A confirmation lapses after 60 minutes between two customer messages."""

from datetime import UTC, datetime, timedelta

from engine.conversation.confirmation import confirmation_lapsed

AT = datetime(2026, 12, 8, 9, 0, tzinfo=UTC)
IDLE = timedelta(minutes=60)


def test_a_gap_of_59_59_keeps_it_and_60_01_lapses_it() -> None:
    assert not confirmation_lapsed(AT, AT, AT + timedelta(minutes=59, seconds=59), idle=IDLE)
    assert confirmation_lapsed(AT, AT, AT + timedelta(minutes=60, seconds=1), idle=IDLE)


def test_the_later_of_message_and_confirmation_counts() -> None:
    previous = AT
    confirmed = AT + timedelta(minutes=30)
    assert not confirmation_lapsed(confirmed, previous, AT + timedelta(minutes=80), idle=IDLE)
    assert confirmation_lapsed(confirmed, previous, AT + timedelta(minutes=91), idle=IDLE)


def test_a_legacy_confirmation_without_time_counts_from_the_previous_message() -> None:
    assert confirmation_lapsed(None, AT, AT + timedelta(minutes=61), idle=IDLE)
    assert not confirmation_lapsed(None, AT, AT + timedelta(minutes=59), idle=IDLE)
    assert not confirmation_lapsed(None, None, AT + timedelta(days=2), idle=IDLE)
