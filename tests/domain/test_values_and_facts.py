"""Tagged JSON for expression values, and fact freshness."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from engine.domain.facts import Fact, FactSource, Provenance, source_allowed
from engine.domain.values import TAG, ValueDecodeError, decode_value, encode_value
from engine.expr.unknown import UNKNOWN, Unknown, Value

AT = datetime(2026, 9, 27, 9, 30, tzinfo=UTC)

scalars = st.one_of(
    st.none(),
    st.booleans(),
    st.integers(),
    st.text(max_size=10),
    st.decimals(allow_nan=False, allow_infinity=False, places=2),
    st.datetimes(timezones=st.just(UTC)),
    st.timedeltas(min_value=timedelta(0), max_value=timedelta(days=30)).map(
        lambda d: timedelta(seconds=round(d.total_seconds()))
    ),
)
values = st.recursive(
    scalars,
    lambda children: (
        st.lists(children, max_size=3) | st.dictionaries(st.text(max_size=4), children, max_size=3)
    ),
    max_leaves=10,
)


@given(values)
def test_every_value_round_trips_through_json(value: object) -> None:
    assert decode_value(encode_value(value)) == value  # type: ignore[arg-type]


def test_types_json_lacks_are_tagged_and_maps_holding_the_tag_are_wrapped() -> None:
    assert encode_value(Decimal("1.50")) == {TAG: "decimal", "v": "1.50"}
    assert encode_value(UNKNOWN) == {TAG: "unknown"}
    tricky: dict[str, Value | Unknown] = {TAG: "decimal", "v": "1"}
    assert decode_value(encode_value(tricky)) == tricky
    with pytest.raises(ValueError, match="timezone"):
        encode_value(datetime(2026, 1, 1))
    with pytest.raises(ValueDecodeError):
        decode_value({TAG: "mystery", "v": 1})


def test_facts_go_stale_after_their_window_and_realtime_facts_after_a_pause() -> None:
    near = Fact(
        1, Provenance(source=FactSource.ENTERPRISE, observed_at=AT, max_age=timedelta(seconds=60))
    )
    live = Fact(1, Provenance(source=FactSource.ENTERPRISE, observed_at=AT, realtime=True))
    forever = Fact(1, Provenance(source=FactSource.CUSTOMER, observed_at=AT))
    later = AT + timedelta(seconds=61)
    assert near.is_fresh(now=AT + timedelta(seconds=60), wake_started_at=AT)
    assert not near.is_fresh(now=later, wake_started_at=AT)
    assert live.is_fresh(now=later, wake_started_at=AT)
    assert not live.is_fresh(now=later, wake_started_at=later)
    assert forever.is_fresh(now=AT + timedelta(days=400), wake_started_at=later)


@pytest.mark.parametrize(
    ("slot", "allowed"),
    [
        (FactSource.ENTERPRISE, {FactSource.ENTERPRISE}),
        (FactSource.COMPUTED, {FactSource.ENTERPRISE, FactSource.COMPUTED}),
        (FactSource.CUSTOMER, {FactSource.CUSTOMER, FactSource.COMPUTED, FactSource.ENTERPRISE}),
        (FactSource.MODEL, set(FactSource)),
    ],
)
def test_source_allowed_never_lets_a_typed_value_stand_in_for_verified_data(
    slot: FactSource, allowed: set[FactSource]
) -> None:
    """A carried value keeps its own confirmation time."""
    assert {fact for fact in FactSource if source_allowed(slot, fact)} == allowed
