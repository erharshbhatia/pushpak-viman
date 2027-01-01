"""`ConversationHistoryRepository` on both backends."""

from dataclasses import replace
from datetime import timedelta
from uuid import UUID

import pytest

from engine.domain.conversation import Conversation, ConversationOwner, TurnDirection, TurnRecord
from engine.domain.conversation_history import ChatStatus, ConversationFilter
from engine.domain.values import JsonValue
from engine.persistence.ports.results import Cursor
from engine.persistence.ports.uow import UnitOfWork, UnitOfWorkFactory
from tests.persistence.contracts.builders import (
    AT,
    GRAPH_ID,
    TENANT,
    conversation,
    inbound_turn,
    outbound_turn,
    seed_contact,
    seed_graph_and_case,
    state_record,
    traversal,
)

EVERYTHING = ConversationFilter()


async def _chat(
    uow: UnitOfWork,
    *,
    minutes: int,
    phone: str,
    said: tuple[str, ...] = (),
    language: str | None = None,
) -> Conversation:
    """A chat last active `minutes` after AT, with what the customer typed in it."""
    contact = await seed_contact(uow, phone)
    at = AT + timedelta(minutes=minutes)
    row = replace(conversation(contact.contact_id), last_turn_at=at)
    await uow.conversations.open(row)
    if language is not None:
        record = state_record(row)
        state = record.state.model_copy(update={"language": language})
        await uow.conversation_states.create(replace(record, state=state))
    for n, text in enumerate(said):
        turn = replace(inbound_turn(row), content={"text": text}, created_at=AT + n * SECOND)
        await uow.turns.insert_inbound(turn)
    return row


SECOND = timedelta(seconds=1)


async def _ids(uow: UnitOfWork, where: ConversationFilter) -> list[UUID]:
    page = await uow.conversation_history.search(TENANT, where, limit=50)
    assert await uow.conversation_history.count(TENANT, where) == len(page.items)
    return [item.conversation.conversation_id for item in page.items]


async def test_chats_list_latest_activity_first_in_pages(uow_factory: UnitOfWorkFactory) -> None:
    async with uow_factory() as uow:
        rows = [
            await _chat(uow, minutes=m, phone=f"55501000{n:02d}")
            for n, m in enumerate((1, 3, 2, 2))
        ]
        await uow.commit()
        want = [
            row.conversation_id
            for row in sorted(rows, key=lambda r: (r.last_turn_at, r.conversation_id), reverse=True)
        ]
        seen: list[UUID] = []
        after: Cursor | None = None
        for n in range(4):
            assert (after is None) == (n == 0)
            page = await uow.conversation_history.search(TENANT, EVERYTHING, limit=1, after=after)
            seen += [item.conversation.conversation_id for item in page.items]
            after = page.next_cursor
        assert after is None
        assert seen == want
        assert await uow.conversation_history.count(TENANT, EVERYTHING) == 4
        assert await uow.conversation_history.count("other", EVERYTHING) == 0


@pytest.mark.parametrize("token", ["", "nonsense", "2026-01-01T00:00:00|x"])
async def test_a_cursor_we_did_not_issue_is_refused(
    uow_factory: UnitOfWorkFactory, token: str
) -> None:
    async with uow_factory() as uow:
        with pytest.raises(ValueError, match=r"."):
            await uow.conversation_history.search(TENANT, EVERYTHING, limit=1, after=Cursor(token))


async def test_each_filter_keeps_only_its_chats(uow_factory: UnitOfWorkFactory) -> None:
    async with uow_factory() as uow:
        slow = await _chat(
            uow, minutes=1, phone="5550104321", said=("My server is 100% SLOW",), language="en"
        )
        hindi = await _chat(
            uow, minutes=2, phone="5550109999", said=("मेरा सर्वर धीमा है",), language="hi"
        )
        closed = await _chat(uow, minutes=3, phone="5550108888")
        await uow.conversations.close(closed.conversation_id, now=AT + timedelta(hours=1))
        person = await _chat(uow, minutes=4, phone="5550107777")
        await uow.conversations.set_owner(person.conversation_id, owner=ConversationOwner.AGENT)
        reply = outbound_turn(hindi)
        await uow.turns.insert_outbound(
            replace(reply, content={"message": {"text": "Restarted gpu_nil"}})
        )
        await uow.commit()

        cases = {
            "slow": [slow],
            "100%": [slow],
            "1%0": [],
            "gpu_nil": [hindi],
            "gpuxnil": [],
            "धीमा": [hindi],
            "4321": [slow],
            "+555 010-4321": [slow],
            "321": [],
        }
        for text, want in cases.items():
            found = await _ids(uow, ConversationFilter(text=text))
            assert found == [row.conversation_id for row in want], text
        for status, want in (
            (ChatStatus.OPEN, [hindi, slow]),
            (ChatStatus.CLOSED, [closed]),
            (ChatStatus.WITH_PERSON, [person]),
        ):
            found = await _ids(uow, ConversationFilter(status=status))
            assert found == [row.conversation_id for row in want], status
        assert await _ids(uow, ConversationFilter(language="hi")) == [hindi.conversation_id]
        assert await _ids(uow, ConversationFilter(channel="nowhere")) == []
        window = ConversationFilter(
            since=AT + timedelta(minutes=2), until=AT + timedelta(minutes=3)
        )
        assert await _ids(uow, window) == [hindi.conversation_id]


async def test_a_summary_counts_messages_and_names_the_workflows(
    uow_factory: UnitOfWorkFactory,
) -> None:
    async with uow_factory() as uow:
        case = await seed_graph_and_case(uow)
        row = await _chat(uow, minutes=1, phone="5550101111", said=("first", "second"))
        other = await _chat(uow, minutes=2, phone="5550102222")
        run = replace(traversal(case.case_id), origin_conversation_id=row.conversation_id)
        await uow.traversals.create(run)
        await uow.commit()

        found = await uow.conversation_history.get(TENANT, row.conversation_id)
        assert found is not None
        assert (found.messages, found.last_customer_text, found.user_key) == (
            2,
            "second",
            "5550101111",
        )
        assert [(r.graph_id, r.traversal_id, r.status) for r in found.runs] == [
            (GRAPH_ID, run.id, run.status)
        ]
        assert await _ids(uow, ConversationFilter(graph_id=GRAPH_ID)) == [row.conversation_id]
        assert await uow.conversation_history.get("other", row.conversation_id) is None
        bare = await uow.conversation_history.get(TENANT, other.conversation_id)
        assert bare is not None
        assert (bare.messages, bare.last_customer_text, bare.runs) == (0, None, ())


async def test_recent_turns_can_stop_at_a_turn(uow_factory: UnitOfWorkFactory) -> None:
    async with uow_factory() as uow:
        row = await _chat(uow, minutes=1, phone="5550101111", said=("a", "b", "c"))
        await uow.commit()
        newest: list[TurnRecord] = await uow.turns.recent(row.conversation_id, limit=10)
        middle = newest[1]
        upto = await uow.turns.recent(
            row.conversation_id, limit=10, through=(middle.created_at, middle.turn_id)
        )
        assert [turn.content["text"] for turn in upto] == ["b", "a"]
        assert {turn.direction for turn in upto} == {TurnDirection.IN}


async def test_a_tapped_choice_reads_as_its_label(uow_factory: UnitOfWorkFactory) -> None:
    def offer(label: str) -> dict[str, JsonValue]:
        choice: JsonValue = {"label": label, "payload": "p:1"}
        return {"message": {"text": "Pick one", "choices": [choice]}}

    async with uow_factory() as uow:
        row = await _chat(uow, minutes=1, phone="5550101111", said=("menu",))
        quiet = await _chat(uow, minutes=2, phone="5550102222")
        for n, label in enumerate(("Old name", "Data-hall fire", "Newer name")):
            at = AT + (n * 2 + 1) * SECOND
            await uow.turns.insert_outbound(
                replace(outbound_turn(row), content=offer(label), created_at=at)
            )
            if n == 1:
                tap = replace(inbound_turn(row), content={"text": None, "button": "p:1"})
                await uow.turns.insert_inbound(replace(tap, created_at=at + SECOND))
        stray = replace(inbound_turn(quiet), content={"text": None, "button": "p:unknown"})
        await uow.turns.insert_inbound(stray)
        await uow.commit()

        found = await uow.conversation_history.get(TENANT, row.conversation_id)
        assert found is not None
        assert found.last_customer_text == "Data-hall fire"
        assert await _ids(uow, ConversationFilter(text="data-hall")) == [row.conversation_id]
        assert await _ids(uow, ConversationFilter(text="newer name")) == []
        unknown = await uow.conversation_history.get(TENANT, quiet.conversation_id)
        assert unknown is not None
        assert unknown.last_customer_text is None
