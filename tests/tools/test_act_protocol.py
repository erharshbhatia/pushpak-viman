"""The ACT protocol: intent before the call, stored outcomes for a
known key, reconciliation of unknown outcomes and crashes, never a second blind call."""

from datetime import timedelta
from decimal import Decimal

import pytest

from engine.domain.clock import FrozenClock
from engine.domain.errors import WriteInFlight
from engine.domain.ids import UuidV7Generator
from engine.domain.tool_call import ToolCallStatus
from engine.tools.errors import ToolError, ToolErrorCategory
from engine.tools.redaction import REDACTED
from engine.tools.results import ActStatus
from engine.tools.sdk import RawResponse
from tests.tools.toy import item
from tests.tools.writes import CrashAfter, SimulatedCrash, Slow, Writes, build_writes

CREATE = {"item_id": "i-1", "quantity": 2}
NOTE = {"item_id": "i-1", "note": "call me on +10000000001"}
PAST_IN_FLIGHT = timedelta(seconds=26)
"""Beyond the longest toy write timeout (10 s) plus the 15 s default margin."""


@pytest.fixture
async def w(frozen_clock: FrozenClock, seeded_ids: UuidV7Generator) -> Writes:
    return await build_writes(frozen_clock, seeded_ids)


async def test_confirmed_write_is_recorded_and_a_known_key_is_replayed(w: Writes) -> None:
    w.toy.will("items.create", item())
    first = await w.act.perform("items.create", CREATE, w.scope("k1"))
    again = await w.act.perform("items.create", CREATE, w.scope("k1"))
    assert first.status is ActStatus.CONFIRMED
    assert not first.replayed
    assert first.data == {"item_id": "i-1", "price": Decimal("12.50"), "note": None}
    assert again.status is ActStatus.CONFIRMED
    assert again.replayed
    assert again.data == first.data
    assert again.tool_call_id == first.tool_call_id
    assert w.toy.count("items.create") == 1
    (row,) = await w.rows()
    assert row.status is ToolCallStatus.CONFIRMED
    assert row.idempotency_key == "items.create:k1"
    assert row.response == {"raw": True}
    assert row.attempts == 1


async def test_the_connector_receives_the_namespaced_key(w: Writes) -> None:
    w.toy.will("items.create", item())
    await w.act.perform("items.create", CREATE, w.scope("k1"))
    ((_, _, context),) = w.toy.calls
    assert context.idempotency_key == "items.create:k1"


async def test_failed_write_is_final_for_its_key(w: Writes) -> None:
    w.toy.will(
        "items.create",
        ToolError(ToolErrorCategory.BUSINESS_REJECTION, business_reason="OUT_OF_STOCK"),
    )
    failed = await w.act.perform("items.create", CREATE, w.scope("k2"))
    again = await w.act.perform("items.create", CREATE, w.scope("k2"))
    assert failed.status is ActStatus.FAILED
    assert failed.category is ToolErrorCategory.BUSINESS_REJECTION
    assert failed.business_reason == "OUT_OF_STOCK"
    assert again.status is ActStatus.FAILED
    assert again.replayed
    assert w.toy.count("items.create") == 1


async def test_explicit_failure_reply_survives_replay_without_confirming_the_write(
    w: Writes,
) -> None:
    text = "The supplier declined this request."
    w.toy.will(
        "items.create",
        ToolError(
            ToolErrorCategory.BUSINESS_REJECTION,
            business_reason="OUT_OF_STOCK",
            reply_message=text,
            evidence={"code": "OUT_OF_STOCK"},
        ),
    )
    failed = await w.act.perform("items.create", CREATE, w.scope("message"))
    replayed = await w.act.perform("items.create", CREATE, w.scope("message"))
    assert failed.status is replayed.status is ActStatus.FAILED
    assert failed.reply_message == replayed.reply_message == text
    assert failed.data is replayed.data is None
    assert replayed.replayed
    assert w.toy.count("items.create") == 1
    (row,) = await w.rows()
    assert row.response == {"code": "OUT_OF_STOCK"}


async def test_timeout_is_reconciled_to_confirmed(w: Writes) -> None:
    """A write that timed out after acting is found by its reconcile method."""
    w.toy.will("items.create", Slow(1.0, item()))
    w.toy.will("items.find_created", item())
    outcome = await w.act.perform("items.create", CREATE, w.scope("k3"))
    assert outcome.status is ActStatus.CONFIRMED
    (row,) = await w.rows()
    assert row.status is ToolCallStatus.CONFIRMED
    assert row.reconciled_at is not None
    assert w.toy.count("items.create") == 1
    assert w.toy.count("items.find_created") == 1


async def test_reconcile_not_found_means_failed_and_other_failures_stay_unknown(
    w: Writes,
) -> None:
    w.toy.will("items.create", Slow(1.0, item()), Slow(1.0, item()))
    w.toy.will("items.find_created", ToolError(ToolErrorCategory.NOT_FOUND))
    not_applied = await w.act.perform("items.create", CREATE, w.scope("k4"))
    w.toy.will("items.find_created", ToolError(ToolErrorCategory.TRANSIENT))
    undecided = await w.act.perform("items.create", CREATE, w.scope("k5"))
    assert not_applied.status is ActStatus.FAILED
    assert not_applied.category is ToolErrorCategory.NOT_FOUND
    assert undecided.status is ActStatus.UNKNOWN


async def test_an_unknown_row_is_reconciled_again_on_the_next_visit(w: Writes) -> None:
    w.toy.will("items.create", Slow(1.0, item()))
    w.toy.will("items.find_created", ToolError(ToolErrorCategory.TRANSIENT), item())
    first = await w.act.perform("items.create", CREATE, w.scope("k6"))
    second = await w.act.perform("items.create", CREATE, w.scope("k6"))
    assert (first.status, second.status) == (ActStatus.UNKNOWN, ActStatus.CONFIRMED)
    assert w.toy.count("items.create") == 1


async def test_reconciliation_can_keep_reply_text_when_the_write_stays_unknown(w: Writes) -> None:
    text = "The supplier could not confirm this request."
    no_reply = ToolError(ToolErrorCategory.UNKNOWN_OUTCOME)
    w.toy.will(
        "items.reserve",
        ToolError(ToolErrorCategory.UNKNOWN_OUTCOME, reply_message=text),
        no_reply,
        no_reply,
    )
    first = await w.act.perform("items.reserve", NOTE, w.scope("unconfirmed-message"))
    again = await w.act.perform("items.reserve", NOTE, w.scope("unconfirmed-message"))
    assert first.status is again.status is ActStatus.UNKNOWN
    assert first.reply_message == again.reply_message == text
    assert first.data is again.data is None
    assert {context.idempotency_key for _, _, context in w.toy.calls} == {
        "items.reserve:unconfirmed-message"
    }


async def test_crash_between_call_and_record_reconciles_instead_of_calling_again(
    w: Writes, frozen_clock: FrozenClock
) -> None:
    """p03 Tests: the provider acted, the process died before recording; recovery reconciles
    the PENDING intent and never repeats the call."""
    w.toy.will("items.create", CrashAfter())
    with pytest.raises(SimulatedCrash):
        await w.act.perform("items.create", CREATE, w.scope("k7"))
    (pending,) = await w.rows()
    assert pending.status is ToolCallStatus.PENDING
    w.toy.will("items.find_created", item())
    frozen_clock.advance(PAST_IN_FLIGHT)
    recovered = await w.act.perform("items.create", CREATE, w.scope("k7"))
    assert recovered.status is ActStatus.CONFIRMED
    assert w.toy.count("items.create") == 1
    assert w.toy.count("items.find_created") == 1
    (row,) = await w.rows()
    assert row.status is ToolCallStatus.CONFIRMED
    assert row.reconciled_at is not None


async def test_idempotent_write_without_reconcile_repeats_the_same_key(
    w: Writes, frozen_clock: FrozenClock
) -> None:
    w.toy.will("items.reserve", CrashAfter())
    with pytest.raises(SimulatedCrash):
        await w.act.perform("items.reserve", NOTE, w.scope("k8"))
    frozen_clock.advance(PAST_IN_FLIGHT)
    w.toy.will("items.reserve", RawResponse(data=None))
    recovered = await w.act.perform("items.reserve", NOTE, w.scope("k8"))
    assert recovered.status is ActStatus.CONFIRMED
    keys = {context.idempotency_key for _, _, context in w.toy.calls}
    assert keys == {"items.reserve:k8"}


async def test_unsafe_write_with_unknown_outcome_is_never_repeated(w: Writes) -> None:
    w.toy.will("items.notify", Slow(1.0, RawResponse(data=None)))
    first = await w.act.perform("items.notify", NOTE, w.scope("k9"))
    again = await w.act.perform("items.notify", NOTE, w.scope("k9"))
    assert (first.status, again.status) == (ActStatus.UNKNOWN, ActStatus.UNKNOWN)
    assert w.toy.count("items.notify") == 1


async def test_intent_and_evidence_are_redacted(w: Writes) -> None:
    w.toy.will("items.reserve", RawResponse(data=None, evidence={"note": "secret", "ok": True}))
    await w.act.perform("items.reserve", NOTE, w.scope("k10"))
    (row,) = await w.rows()
    assert row.request == {"item_id": "i-1", "note": REDACTED}
    assert row.response == {"note": REDACTED, "ok": True}


async def test_a_read_operation_is_refused_as_a_write(w: Writes) -> None:
    outcome = await w.act.perform("items.get", {"item_id": "i-1"}, w.scope("k11"))
    assert outcome.status is ActStatus.FAILED
    assert outcome.category is ToolErrorCategory.NOT_READY
    assert w.toy.calls == []
    assert await w.rows() == []


async def test_row_records_timing(w: Writes, frozen_clock: FrozenClock) -> None:
    w.toy.will("items.create", item())
    frozen_clock.advance(timedelta(seconds=1))
    await w.act.perform("items.create", CREATE, w.scope("k12"))
    (row,) = await w.rows()
    assert row.started_at == frozen_clock.now()
    assert row.completed_at == frozen_clock.now()
    assert row.latency_ms == 0


MALFORMED = RawResponse(data={"unexpected": 1}, status_code=200)


async def test_write_with_a_malformed_2xx_body_is_reconciled_not_failed(w: Writes) -> None:
    w.toy.will("items.create", MALFORMED)
    w.toy.will("items.find_created", item())
    outcome = await w.act.perform("items.create", CREATE, w.scope("k-bad"))
    assert outcome.status is ActStatus.CONFIRMED
    assert w.toy.count("items.create") == 1
    assert w.toy.count("items.find_created") == 1
    (row,) = await w.rows()
    assert row.status is ToolCallStatus.CONFIRMED
    assert row.reconciled_at is not None


async def test_malformed_2xx_with_inconclusive_reconcile_stays_unknown(w: Writes) -> None:
    w.toy.will("items.create", MALFORMED)
    w.toy.will("items.find_created", MALFORMED, item())
    first = await w.act.perform("items.create", CREATE, w.scope("k-bad2"))
    assert first.status is ActStatus.UNKNOWN
    again = await w.act.perform("items.create", CREATE, w.scope("k-bad2"))
    assert not again.replayed
    assert again.status is ActStatus.CONFIRMED
    assert w.toy.count("items.create") == 1
    assert w.toy.count("items.find_created") == 2


async def test_a_pending_write_younger_than_its_timeout_is_not_reconciled(
    w: Writes, frozen_clock: FrozenClock
) -> None:
    """A PENDING row may belong to a call still in flight in a process whose lease
    lapsed; reconciling it now could settle a write the provider has not finished."""
    w.toy.will("items.create", CrashAfter())
    with pytest.raises(SimulatedCrash):
        await w.act.perform("items.create", CREATE, w.scope("k20"))
    frozen_clock.advance(timedelta(seconds=1))
    with pytest.raises(WriteInFlight):
        await w.act.perform("items.create", CREATE, w.scope("k20"))
    assert w.toy.count("items.find_created") == 0
    assert w.toy.count("items.create") == 1
    (row,) = await w.rows()
    assert row.status is ToolCallStatus.PENDING


async def test_a_pending_write_older_than_timeout_plus_margin_is_reconciled(
    w: Writes, frozen_clock: FrozenClock
) -> None:
    w.toy.will("items.create", CrashAfter())
    with pytest.raises(SimulatedCrash):
        await w.act.perform("items.create", CREATE, w.scope("k21"))
    w.toy.will("items.find_created", ToolError(ToolErrorCategory.NOT_FOUND))
    frozen_clock.advance(PAST_IN_FLIGHT)
    outcome = await w.act.perform("items.create", CREATE, w.scope("k21"))
    assert outcome.status is ActStatus.FAILED
    assert outcome.category is ToolErrorCategory.NOT_FOUND
    assert w.toy.count("items.find_created") == 1
    (row,) = await w.rows()
    assert row.status is ToolCallStatus.FAILED
