from datetime import UTC, datetime, timedelta

from engine.domain.clock import FrozenClock
from engine.domain.ids import UuidV7Generator, seeded_id_generator

AT = datetime(2026, 9, 27, 9, 30, tzinfo=UTC)


def test_ids_are_version_7_with_rfc_variant_and_clock_timestamp() -> None:
    clock = FrozenClock(AT)
    new_id = UuidV7Generator(clock).new()

    assert new_id.version == 7
    assert new_id.variant == "specified in RFC 4122"
    assert new_id.int >> 80 == int(AT.timestamp() * 1000)


def test_same_seed_and_clock_give_the_same_ids() -> None:
    first = seeded_id_generator(FrozenClock(AT), seed=7)
    second = seeded_id_generator(FrozenClock(AT), seed=7)

    assert [first.new() for _ in range(5)] == [second.new() for _ in range(5)]


def test_different_seeds_give_different_ids() -> None:
    assert seeded_id_generator(FrozenClock(AT), seed=1).new() != (
        seeded_id_generator(FrozenClock(AT), seed=2).new()
    )


def test_ids_sort_in_creation_order_even_when_the_clock_stands_still() -> None:
    generator = seeded_id_generator(FrozenClock(AT), seed=3)
    ids = [generator.new() for _ in range(5000)]  # more than the 12-bit counter holds

    assert ids == sorted(ids)
    assert len(set(ids)) == len(ids)


def test_ids_follow_the_clock_forward() -> None:
    clock = FrozenClock(AT)
    generator = seeded_id_generator(clock, seed=4)
    before = generator.new()
    clock.advance(timedelta(milliseconds=1))

    after = generator.new()

    assert after > before
    assert after.int >> 80 == int(AT.timestamp() * 1000) + 1
