"""Contract suite (both backends) for the traversal export: the cursor's claim and
lease, the traversals changed since a position, and the turn a traversal started from."""

from collections.abc import Callable
from dataclasses import replace
from datetime import timedelta

import pytest

from engine.domain.traversal import TraversalId
from engine.domain.traversal_export import TraversalExportCursor
from engine.domain.turn import TurnId
from engine.persistence.ports.errors import LeaseLost
from engine.persistence.ports.uow import UnitOfWork
from tests.persistence.contracts.builders import (
    AT,
    TENANT,
    case,
    inbound_turn,
    new_id,
    outbound_turn,
    seed_conversation,
    seed_graph_and_case,
    traversal,
)

type Factory = Callable[[], UnitOfWork]
LEASE = AT + timedelta(minutes=1)
SECOND = timedelta(seconds=1)


async def test_a_new_cursor_is_claimed_by_one_worker_until_its_lease_ends(
    uow_factory: Factory,
) -> None:
    async with uow_factory() as uow:
        first = await uow.traversal_exports.claim(TENANT, now=AT, lease_until=LEASE)
        await uow.commit()
    assert first == TraversalExportCursor(tenant_id=TENANT, next_run_at=LEASE)
    async with uow_factory() as uow:
        assert await uow.traversal_exports.claim(TENANT, now=AT, lease_until=LEASE) is None
        assert await uow.traversal_exports.claim(TENANT, now=LEASE, lease_until=LEASE + SECOND)


async def test_a_saved_position_is_kept_and_not_due_before_its_time(uow_factory: Factory) -> None:
    later = AT + timedelta(hours=1)
    position = TraversalExportCursor(
        tenant_id=TENANT,
        next_run_at=later,
        sent_until=AT,
        sent_id=TraversalId(new_id()),
        turns_sent_until=AT + SECOND,
        turns_sent_id=TurnId(new_id()),
    )
    async with uow_factory() as uow:
        await uow.traversal_exports.claim(TENANT, now=AT, lease_until=LEASE)
        assert await uow.traversal_exports.save(position, lease=LEASE) == position
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.traversal_exports.claim(TENANT, now=LEASE, lease_until=later) is None
        claimed = await uow.traversal_exports.claim(TENANT, now=later, lease_until=later + SECOND)
    assert claimed == replace(position, next_run_at=later + SECOND)


async def test_saving_under_a_lost_lease_changes_nothing(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        await uow.traversal_exports.claim(TENANT, now=AT, lease_until=LEASE)
        await uow.traversal_exports.claim(TENANT, now=LEASE, lease_until=LEASE + SECOND)
        await uow.commit()
    async with uow_factory() as uow:
        with pytest.raises(LeaseLost):
            await uow.traversal_exports.save(
                TraversalExportCursor(tenant_id=TENANT, next_run_at=AT), lease=LEASE
            )


async def test_list_updated_pages_in_change_order_up_to_a_time(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        first_case = await seed_graph_and_case(uow)
        cases = [first_case, *[await uow.cases.open(case()) for _ in range(3)]]
        # Two changed at the same moment: the id decides, so a page boundary between them holds.
        changes = [timedelta(0), SECOND, SECOND, SECOND * 9]
        rows = [
            replace(traversal(c.case_id), updated_at=AT + change)
            for c, change in zip(cases, changes, strict=True)
        ]
        for row in reversed(rows):
            await uow.traversals.create(row)
        await uow.commit()
    tied = sorted(rows[1:3], key=lambda row: row.id)
    until = AT + SECOND * 5
    async with uow_factory() as uow:
        page = await uow.traversals.list_updated(TENANT, after=None, until=until, limit=2)
        assert [t.id for t in page] == [rows[0].id, tied[0].id]
        rest = await uow.traversals.list_updated(
            TENANT, after=(page[-1].updated_at, page[-1].id), until=until, limit=2
        )
        assert [t.id for t in rest] == [tied[1].id]
        assert await uow.traversals.list_updated("other", after=None, until=until, limit=2) == []


async def test_last_inbound_is_the_latest_received_by_then(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        chat = await seed_conversation(uow)
        first, second = inbound_turn(chat), inbound_turn(chat, at=AT + SECOND * 5)
        await uow.turns.insert_inbound(first)
        await uow.turns.insert_outbound(outbound_turn(chat, at=AT + SECOND))
        await uow.turns.insert_inbound(second)
        await uow.commit()
    async with uow_factory() as uow:
        found = await uow.turns.last_inbound(chat.conversation_id, until=AT + SECOND * 2)
        assert found == first
        assert await uow.turns.last_inbound(chat.conversation_id, until=AT + SECOND * 5) == second
        assert await uow.turns.last_inbound(chat.conversation_id, until=AT - SECOND) is None


async def test_list_processed_pages_in_the_order_turns_were_processed(
    uow_factory: Factory,
) -> None:
    async with uow_factory() as uow:
        chat = await seed_conversation(uow)
        turns = [inbound_turn(chat) for _ in range(5)]
        for turn in turns:
            await uow.turns.insert_inbound(turn)
        await uow.turns.insert_outbound(outbound_turn(chat, at=AT))
        # The last is still waiting; two were processed in one batch, and one after `until`.
        for turn, seconds in zip(turns[:4], (3, 1, 1, 9), strict=True):
            await uow.turns.mark_processed(turn.turn_id, now=AT + SECOND * seconds)
        await uow.commit()
    tied = sorted(turn.turn_id for turn in turns[1:3])
    until = AT + SECOND * 5
    async with uow_factory() as uow:
        first = await uow.turns.list_processed(TENANT, after=None, until=until, limit=1)
        assert [turn.turn_id for turn in first] == tied[:1]
        rest = await uow.turns.list_processed(
            TENANT, after=(AT + SECOND, tied[0]), until=until, limit=5
        )
        assert [turn.turn_id for turn in rest] == [tied[1], turns[0].turn_id]
        assert await uow.turns.list_processed("other", after=None, until=until, limit=5) == []


async def test_list_cleaned_pages_through_the_replies_with_something_hidden(
    uow_factory: Factory,
) -> None:
    async with uow_factory() as uow:
        chat = await seed_conversation(uow)
        cleaned = [
            replace(outbound_turn(chat, at=AT + SECOND * s), content={"hidden": {"card": 1}})
            for s in (3, 1, 9)
        ]
        for turn in (outbound_turn(chat, at=AT), *cleaned):
            await uow.turns.insert_outbound(turn)
        await uow.commit()
    until = AT + SECOND * 5
    async with uow_factory() as uow:
        first = await uow.turns.list_cleaned(TENANT, after=None, until=until, limit=1)
        assert first == [cleaned[1]]
        rest = await uow.turns.list_cleaned(
            TENANT, after=(first[0].created_at, first[0].turn_id), until=until, limit=5
        )
        assert rest == [cleaned[0]]
        assert await uow.turns.list_cleaned("other", after=None, until=until, limit=5) == []
