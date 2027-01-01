"""Contract suite: `CaseRepository` core and dialogue methods (both backends)."""

from collections.abc import Callable
from dataclasses import replace
from datetime import timedelta

import pytest

from engine.domain.case import Case, CaseStatus
from engine.domain.conversation import ConversationId
from engine.persistence.ports.errors import AlreadyExists, ConcurrencyConflict, NotFound
from engine.persistence.ports.uow import UnitOfWork
from tests.persistence.contracts.builders import AT, TENANT, case, new_id, seed_conversation

type Factory = Callable[[], UnitOfWork]


async def test_open_then_get_round_trips(uow_factory: Factory) -> None:
    opened = case()
    async with uow_factory() as uow:
        await uow.cases.open(opened)
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.cases.get(opened.case_id) == opened


async def test_open_duplicate_id_raises(uow_factory: Factory) -> None:
    opened = case()
    async with uow_factory() as uow:
        await uow.cases.open(opened)
        await uow.commit()
    async with uow_factory() as uow:
        with pytest.raises(AlreadyExists):
            await uow.cases.open(opened)


async def test_set_status_bumps_version_and_sets_closed_at(uow_factory: Factory) -> None:
    opened = case()
    later = AT + timedelta(hours=1)
    async with uow_factory() as uow:
        await uow.cases.open(opened)
        closed = await uow.cases.set_status(
            opened.case_id, status=CaseStatus.CLOSED, expected_version=1, now=later
        )
        await uow.commit()
    assert (closed.version, closed.closed_at, closed.status) == (2, later, CaseStatus.CLOSED)
    async with uow_factory() as uow:
        reopened = await uow.cases.set_status(
            opened.case_id, status=CaseStatus.OPEN, expected_version=2, now=later
        )
    assert reopened.closed_at is None


async def test_set_status_with_stale_version_conflicts(uow_factory: Factory) -> None:
    opened = case()
    async with uow_factory() as uow:
        await uow.cases.open(opened)
        await uow.cases.set_status(
            opened.case_id, status=CaseStatus.WAITING, expected_version=1, now=AT
        )
        await uow.commit()
    async with uow_factory() as uow:
        with pytest.raises(ConcurrencyConflict):
            await uow.cases.set_status(
                opened.case_id, status=CaseStatus.RESOLVED, expected_version=1, now=AT
            )


async def test_set_status_of_unknown_case_raises_not_found(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        with pytest.raises(NotFound):
            await uow.cases.set_status(
                case(new_id()).case_id, status=CaseStatus.CLOSED, expected_version=1, now=AT
            )


# --- dialogue methods --------------------------------------------------------------------------


async def test_set_customer_bumps_version(uow_factory: Factory) -> None:
    older = case()
    async with uow_factory() as uow:
        await uow.cases.open(older)
        await uow.cases.set_customer(older.case_id, customer_ref="cust:1", expected_version=1)
        await uow.commit()
    async with uow_factory() as uow:
        found = await uow.cases.get(older.case_id)
        assert found is not None
        assert (found.customer_ref, found.version) == ("cust:1", 2)
        with pytest.raises(ConcurrencyConflict):
            await uow.cases.set_customer(older.case_id, customer_ref="x", expected_version=1)
        with pytest.raises(NotFound):
            await uow.cases.set_customer(case().case_id, customer_ref="x", expected_version=1)


async def test_link_conversation_is_idempotent_and_lists_newest_first(
    uow_factory: Factory,
) -> None:
    opened = case()
    async with uow_factory() as uow:
        await uow.cases.open(opened)
        first = await seed_conversation(uow)
        second = await seed_conversation(uow)
        await uow.cases.link_conversation(
            opened.case_id, first.conversation_id, tenant_id=TENANT, now=AT
        )
        await uow.cases.link_conversation(
            opened.case_id, second.conversation_id, tenant_id=TENANT, now=AT + timedelta(hours=1)
        )
        await uow.cases.link_conversation(
            opened.case_id, first.conversation_id, tenant_id=TENANT, now=AT + timedelta(hours=2)
        )
        await uow.commit()
    async with uow_factory() as uow:
        linked = await uow.cases.list_conversations(opened.case_id, limit=10)
        assert linked == [second.conversation_id, first.conversation_id]
        assert await uow.cases.list_conversations(opened.case_id, limit=1) == linked[:1]
        with pytest.raises(NotFound):
            await uow.cases.link_conversation(
                case().case_id, first.conversation_id, tenant_id=TENANT, now=AT
            )


async def test_confirming_a_case_customer_only_writes_once(uow_factory: Factory) -> None:
    opened = replace(case(), customer_ref=None)
    async with uow_factory() as uow:
        assert await uow.cases.set_customer_if_unset(opened.case_id, customer_ref="cust:a") is None
        await uow.cases.open(opened)
        await uow.commit()
    async with uow_factory() as uow:
        confirmed = await uow.cases.set_customer_if_unset(opened.case_id, customer_ref="cust:a")
        assert confirmed == replace(opened, customer_ref="cust:a", version=opened.version + 1)
        await uow.commit()
    async with uow_factory() as uow:
        assert (
            await uow.cases.set_customer_if_unset(opened.case_id, customer_ref="cust:b")
            == confirmed
        )
        await uow.commit()


# --- objectives --------------------------------------------------------------------


def objective(
    intent: str | None = "INTENT_A", *, ref: str | None = "cust:1", hours: int = 0
) -> Case:
    return replace(case(), intent=intent, customer_ref=ref, opened_at=AT + timedelta(hours=hours))


async def test_open_round_trips_intent_and_details(uow_factory: Factory) -> None:
    opened = replace(objective(), details={"amount": "500", "items": [1, {"a": None}]})
    async with uow_factory() as uow:
        await uow.cases.open(opened)
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.cases.get(opened.case_id) == opened
        legacy = case()
        await uow.cases.open(legacy)
        assert await uow.cases.get(legacy.case_id) == legacy
        assert (legacy.intent, legacy.details) == (None, {})


async def test_set_details_is_compare_and_set(uow_factory: Factory) -> None:
    opened = objective()
    async with uow_factory() as uow:
        await uow.cases.open(opened)
        amended = await uow.cases.set_details(
            opened.case_id, details={"when": "today"}, expected_version=1
        )
        await uow.commit()
    assert (amended.details, amended.version) == ({"when": "today"}, 2)
    async with uow_factory() as uow:
        assert await uow.cases.get(opened.case_id) == amended
        with pytest.raises(ConcurrencyConflict):
            await uow.cases.set_details(opened.case_id, details={}, expected_version=1)
        with pytest.raises(NotFound):
            await uow.cases.set_details(case().case_id, details={}, expected_version=1)


async def test_sync_status_sets_and_clears_closed_at_and_skips_no_ops(
    uow_factory: Factory,
) -> None:
    opened, legacy = objective(), case()
    later = AT + timedelta(hours=1)
    async with uow_factory() as uow:
        await uow.cases.open(opened)
        await uow.cases.open(legacy)
        waiting = await uow.cases.sync_status(opened.case_id, status=CaseStatus.WAITING, now=AT)
        assert waiting is not None
        assert (waiting.status, waiting.version, waiting.closed_at) == (CaseStatus.WAITING, 2, None)
        assert (
            await uow.cases.sync_status(opened.case_id, status=CaseStatus.WAITING, now=AT) is None
        )
        closed = await uow.cases.sync_status(opened.case_id, status=CaseStatus.CLOSED, now=later)
        assert closed is not None
        assert (closed.status, closed.version, closed.closed_at) == (CaseStatus.CLOSED, 3, later)
        reopened = await uow.cases.sync_status(opened.case_id, status=CaseStatus.OPEN, now=later)
        assert reopened is not None
        assert (reopened.closed_at, reopened.version) == (None, 4)
        assert (
            await uow.cases.sync_status(legacy.case_id, status=CaseStatus.RESOLVED, now=AT) is None
        )
        assert await uow.cases.sync_status(case().case_id, status=CaseStatus.OPEN, now=AT) is None
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.cases.get(legacy.case_id) == legacy


async def test_find_active_for_customer_excludes_resolved_and_closed(
    uow_factory: Factory,
) -> None:
    waiting, open_, resolved, closed = (objective(hours=h) for h in range(4))
    async with uow_factory() as uow:
        for opened in (waiting, open_, resolved, closed):
            await uow.cases.open(opened)
        await uow.cases.open(objective(ref="cust:2"))
        await uow.cases.sync_status(waiting.case_id, status=CaseStatus.WAITING, now=AT)
        await uow.cases.sync_status(resolved.case_id, status=CaseStatus.RESOLVED, now=AT)
        await uow.cases.sync_status(closed.case_id, status=CaseStatus.CLOSED, now=AT)
        await uow.commit()
    async with uow_factory() as uow:
        found = await uow.cases.find_active_for_customer(TENANT, "cust:1", limit=10)
        assert [c.case_id for c in found] == [open_.case_id, waiting.case_id]
        assert await uow.cases.find_active_for_customer(TENANT, "cust:1", limit=1) == found[:1]
        assert await uow.cases.find_active_for_customer("other", "cust:1", limit=10) == []


async def test_list_for_conversation_is_bounded_by_time_and_limit(uow_factory: Factory) -> None:
    old, mid, new, elsewhere = (objective(hours=h) for h in (0, 1, 2, 3))
    async with uow_factory() as uow:
        conversation = await seed_conversation(uow)
        other = await seed_conversation(uow)
        for opened in (old, mid, new, elsewhere):
            await uow.cases.open(opened)
        for opened in (old, mid, new):
            await uow.cases.link_conversation(
                opened.case_id, conversation.conversation_id, tenant_id=TENANT, now=AT
            )
        await uow.cases.link_conversation(
            elsewhere.case_id, other.conversation_id, tenant_id=TENANT, now=AT
        )
        await uow.commit()
    cid = ConversationId(conversation.conversation_id)
    async with uow_factory() as uow:
        since = AT + timedelta(hours=1)
        listed = await uow.cases.list_for_conversation(cid, opened_since=since, limit=10)
        assert [c.case_id for c in listed] == [new.case_id, mid.case_id]
        assert await uow.cases.list_for_conversation(cid, opened_since=AT, limit=1) == listed[:1]


async def test_find_active_for_customer_intent_only_open_objectives_newest_first(
    uow_factory: Factory,
) -> None:
    first, second, resolved = objective(hours=0), objective(hours=1), objective(hours=2)
    waiting = objective(hours=3)
    async with uow_factory() as uow:
        for opened in (
            first,
            second,
            resolved,
            waiting,
            objective("INTENT_B"),
            objective(ref="cust:2"),
            case(),
        ):
            await uow.cases.open(opened)
        await uow.cases.sync_status(resolved.case_id, status=CaseStatus.RESOLVED, now=AT)
        await uow.cases.sync_status(waiting.case_id, status=CaseStatus.WAITING, now=AT)
        await uow.commit()
    async with uow_factory() as uow:
        cases = uow.cases
        found = await cases.find_active_for_customer_intent(TENANT, "cust:1", "INTENT_A", limit=10)
        assert [c.case_id for c in found] == [waiting.case_id, second.case_id, first.case_id]
        limited = await cases.find_active_for_customer_intent(TENANT, "cust:1", "INTENT_A", limit=1)
        assert limited == found[:1]


async def test_newer_finished_objectives_do_not_hide_an_older_open_one(
    uow_factory: Factory,
) -> None:
    still_open = objective(hours=0)
    finished = [objective(hours=hour) for hour in range(1, 21)]
    async with uow_factory() as uow:
        for opened in (still_open, *finished):
            await uow.cases.open(opened)
        for done in finished:
            await uow.cases.sync_status(done.case_id, status=CaseStatus.RESOLVED, now=AT)
        await uow.commit()
    async with uow_factory() as uow:
        found = await uow.cases.find_active_for_customer_intent(
            TENANT, "cust:1", "INTENT_A", limit=20
        )
    assert [c.case_id for c in found] == [still_open.case_id]
