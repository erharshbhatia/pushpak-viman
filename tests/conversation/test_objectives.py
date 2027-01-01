"""Objectives at the application layer (memory store and Postgres; bindings are constructed): account confirmation time, objective status, the objectives book, and today's
dispatcher on objectives."""

from datetime import datetime, timedelta
from uuid import UUID

import pytest

from engine.conversation.objectives import Objective, ObjectiveBook
from engine.conversation.payloads import intent_payload
from engine.conversation.reading import Reading, Request, When
from engine.conversation.snapshot import load_one
from engine.conversation.turn_gateway import InboundMessage
from engine.domain.case import Case, CaseId, CaseOwner, CaseStatus
from engine.domain.conversation import ConversationId, ConversationStateRecord, ObjectiveAgenda
from engine.domain.ids import IdGenerator
from engine.domain.traversal import TraversalId, TraversalStatus
from engine.domain.turn import Turn, TurnId
from engine.runtime.port import AlreadyOpen, Started, StartRequest
from engine.tools.results import CallScope, Success
from tests.conversation.harness import CONTACT, ChatHarness

TENANT = "default"


async def _state(chat: ChatHarness, conversation_id: UUID) -> ConversationStateRecord:
    async with chat.uow_factory() as uow:
        record = await uow.conversation_states.load(ConversationId(conversation_id))
    assert record is not None
    return record


async def _confirm(chat: ChatHarness, ref: str) -> ConversationId:
    """Start a workflow and confirm `ref` during a turn, as the `contact` connector does."""
    started = await chat.say(button=intent_payload("TOY_PAY"))
    assert started.understanding is not None
    case_id = (await chat.traversal(started.understanding.target_traversal_id)).case_id
    accepted = await chat.accept_only(
        InboundMessage(channel="cli", user_key=CONTACT, channel_msg_id="confirm", text="CARD")
    )
    linked = await chat.engine.tools.gateway.call(
        "engine.contact.link_customer",
        {"contact": str(accepted.conversation.contact_id), "customer_ref": ref},
        CallScope(case_id=case_id, turn_id=accepted.turn.turn_id),
    )
    assert isinstance(linked, Success)
    await chat.say("CARD", msg_id="confirm")
    return ConversationId(accepted.conversation.conversation_id)


@pytest.mark.parametrize(
    ("gap", "kept"), [(timedelta(minutes=59), True), (timedelta(minutes=61), False)]
)
async def test_account_confirmation_lapses_after_an_idle_hour(
    chat: ChatHarness, gap: timedelta, kept: bool
) -> None:
    confirmed_at = chat.clock.now()
    conversation_id = await _confirm(chat, "ref:1")
    stored = (await _state(chat, conversation_id)).state
    assert stored.confirmed_customer is not None
    assert (stored.confirmed_customer.ref, stored.confirmed_customer.confirmed_at) == (
        "ref:1",
        confirmed_at,
    )
    chat.clock.advance(gap)
    await chat.say("menu")
    after = (await _state(chat, conversation_id)).state
    assert (after.confirmed_ref == "ref:1") is kept
    assert (after.confirmed_customer is not None) is kept


# --- the objectives book ------------------------------------------------------------------


def _book(chat: ChatHarness, ids: IdGenerator) -> ObjectiveBook:
    return ObjectiveBook(
        uow_factory=chat.uow_factory,
        runtime=chat.engine.runtime.runtime,
        clock=chat.clock,
        ids=ids,
        tenant_id=TENANT,
        repeat_window=timedelta(hours=24),
    )


async def _turn(
    chat: ChatHarness, msg_id: str, *, contact: str = CONTACT
) -> tuple[ConversationId, Turn]:
    accepted = await chat.accept_only(
        InboundMessage(channel="cli", user_key=contact, channel_msg_id=msg_id, text="hello")
    )
    turn = Turn(id=TurnId(accepted.turn.turn_id), text="hello")
    return ConversationId(accepted.conversation.conversation_id), turn


async def _explained(
    chat: ChatHarness, ids: IdGenerator, *, ref: str | None, msg_id: str = "m-explain"
) -> tuple[ConversationId, Objective, TraversalId]:
    """An objective of TOY_EXPLAIN whose run completed."""
    book = _book(chat, ids)
    conversation_id, turn = await _turn(chat, msg_id)
    objective = await book.record(
        "TOY_EXPLAIN", {}, conversation_id=conversation_id, customer_ref=ref, turn=turn.id
    )
    started = await book.start(
        objective.id, "toy_explain@1", turn=turn, conversation_id=conversation_id
    )
    assert isinstance(started, Started)
    await chat.engine.runtime.runtime.deliver_turn(
        started.traversal_id, Turn(id=TurnId(ids.new()), text="yes")
    )
    return conversation_id, objective, started.traversal_id


async def _case(chat: ChatHarness, objective: CaseId) -> Case:
    async with chat.uow_factory() as uow:
        case = await uow.cases.get(objective)
    assert case is not None
    return case


async def test_repeat_finder_matches_open_objectives_never_finished_ones(
    chat: ChatHarness, seeded_ids: IdGenerator
) -> None:
    """A finished objective is not a repeat, on this
    conversation or the customer's other ones; asking for it again is a new request."""
    book = _book(chat, seeded_ids)
    conversation_id, done, _ = await _explained(chat, seeded_ids, ref="ref:1")
    assert (await _case(chat, done.id)).status is CaseStatus.RESOLVED
    now = chat.clock.now()

    other_conversation, _ = await _turn(chat, "m-other", contact="5550000009")
    for conversation in (conversation_id, other_conversation):
        assert (
            await book.find_repeat(
                "TOY_EXPLAIN", conversation_id=conversation, customer_ref="ref:1", now=now
            )
            is None
        )

    _, turn = await _turn(chat, "m-open")
    opened = await book.record(
        "TOY_PAY",
        {"note": "as said"},
        conversation_id=conversation_id,
        customer_ref="ref:1",
        turn=turn.id,
    )
    pending = await book.find_repeat(
        "TOY_PAY", conversation_id=conversation_id, customer_ref="ref:1", now=now
    )
    assert pending is not None
    assert pending.objective.id == opened.id
    assert pending.objective.details == {"note": "as said"}


async def test_a_replayed_batch_adopts_its_objective_and_starts_no_second_run(
    chat: ChatHarness, seeded_ids: IdGenerator
) -> None:
    book = _book(chat, seeded_ids)
    conversation_id, turn = await _turn(chat, "m-crash")
    first = await book.record(
        "TOY_PAY", {}, conversation_id=conversation_id, customer_ref=None, turn=turn.id
    )
    started = await book.start(first.id, "toy_pay@1", turn=turn, conversation_id=conversation_id)
    assert isinstance(started, Started)
    # The state save never happened; the batch is handled again with the same turn.
    again = await book.record(
        "TOY_PAY", {}, conversation_id=conversation_id, customer_ref=None, turn=turn.id
    )
    assert (again.id, again.live_run) == (first.id, started.traversal_id)
    replayed = await book.start(first.id, "toy_pay@1", turn=turn, conversation_id=conversation_id)
    assert replayed == started
    async with chat.uow_factory() as uow:
        runs = await uow.traversals.list_for_cases([first.id], limit=10)
    assert [r.id for r in runs] == [started.traversal_id]


async def test_a_replayed_batch_whose_run_already_ended_starts_no_second_run(
    chat: ChatHarness, seeded_ids: IdGenerator
) -> None:
    book = _book(chat, seeded_ids)
    conversation_id, turn = await _turn(chat, "m-ended")
    first = await book.record(
        "TOY_PAY", {}, conversation_id=conversation_id, customer_ref=None, turn=turn.id
    )
    started = await book.start(first.id, "toy_pay@1", turn=turn, conversation_id=conversation_id)
    assert isinstance(started, Started)
    # The first attempt's run ended before the crash; the replay must not run it again.
    assert await book.stop(first.id, reason="ended in the first attempt") is not None
    again = await book.record(
        "TOY_PAY", {}, conversation_id=conversation_id, customer_ref=None, turn=turn.id
    )
    assert again.id == first.id
    replayed = await book.start(first.id, "toy_pay@1", turn=turn, conversation_id=conversation_id)
    assert replayed == started
    async with chat.uow_factory() as uow:
        runs = await uow.traversals.list_for_cases([first.id], limit=10)
    assert [r.id for r in runs] == [started.traversal_id]


async def test_start_on_an_objective_with_a_live_run_answers_already_open(
    chat: ChatHarness, seeded_ids: IdGenerator
) -> None:
    book = _book(chat, seeded_ids)
    conversation_id, turn = await _turn(chat, "m-live")
    objective = await book.record(
        "TOY_PAY", {}, conversation_id=conversation_id, customer_ref=None, turn=turn.id
    )
    started = await book.start(
        objective.id, "toy_pay@1", turn=turn, conversation_id=conversation_id
    )
    assert isinstance(started, Started)
    _, later = await _turn(chat, "m-live-2")
    again = await book.start(objective.id, "toy_pay@1", turn=later, conversation_id=conversation_id)
    assert isinstance(again, AlreadyOpen)
    assert again.traversal_id == started.traversal_id


async def test_amend_merges_details_and_stop_cancels_the_live_run(
    chat: ChatHarness, seeded_ids: IdGenerator
) -> None:
    book = _book(chat, seeded_ids)
    conversation_id, turn = await _turn(chat, "m-amend")
    objective = await book.record(
        "TOY_PAY", {"a": "1"}, conversation_id=conversation_id, customer_ref=None, turn=turn.id
    )
    amended = await book.amend(objective.id, {"b": "2"})
    assert amended.details == {"a": "1", "b": "2"}
    assert await book.stop(objective.id, reason="customer request") is None
    started = await book.start(
        objective.id, "toy_pay@1", turn=turn, conversation_id=conversation_id
    )
    assert isinstance(started, Started)
    assert (await _case(chat, objective.id)).status is CaseStatus.WAITING
    assert await book.stop(objective.id, reason="customer request") is not None
    closed = await _case(chat, objective.id)
    assert (closed.status, closed.closed_at) == (CaseStatus.CLOSED, chat.clock.now())


async def test_load_and_related_run(chat: ChatHarness, seeded_ids: IdGenerator) -> None:
    book = _book(chat, seeded_ids)
    conversation_id, done, run = await _explained(chat, seeded_ids, ref=None)
    _, turn = await _turn(chat, "m-load")
    queued = await book.record(
        "TOY_PAY", {}, conversation_id=conversation_id, customer_ref=None, turn=turn.id
    )
    state = (await _state(chat, conversation_id)).state.model_copy(
        update={"objectives": ObjectiveAgenda(queued=(queued.id,))}
    )
    now = chat.clock.now()
    loaded = await book.load(state, conversation_id=conversation_id, customer_ref=None, now=now)
    assert (loaded.active, loaded.paused) == (None, ())
    assert [o.id for o in loaded.queued] == [queued.id]
    assert [(o.id, o.last_run_status, o.last_run_ended_at) for o in loaded.recent] == [
        (done.id, TraversalStatus.COMPLETED, now)
    ]
    assert (
        await book.related_run(
            queued.id,
            refers_to=done.id,
            conversation_id=conversation_id,
            customer_ref=None,
            now=now,
        )
        == run
    )
    assert (
        await book.related_run(
            queued.id,
            refers_to=None,
            conversation_id=conversation_id,
            customer_ref=None,
            now=now,
        )
        == run
    )
    assert (
        await book.related_run(
            queued.id,
            refers_to=None,
            conversation_id=conversation_id,
            customer_ref=None,
            now=now + timedelta(hours=25),
        )
        is None
    )


async def test_related_run_honours_the_referred_objective_and_never_the_own_one(
    chat: ChatHarness, seeded_ids: IdGenerator
) -> None:
    """A request that refers to an objective reads only that objective's
    last run; a run never offers to its own objective; nothing finished over 24 h ago."""
    book = _book(chat, seeded_ids)
    conversation_id, done, run = await _explained(chat, seeded_ids, ref=None)
    _, turn = await _turn(chat, "m-related")
    queued = await book.record(
        "TOY_PAY", {}, conversation_id=conversation_id, customer_ref=None, turn=turn.id
    )
    now = chat.clock.now()

    async def related(objective: CaseId, refers_to: CaseId | None, at: datetime) -> object:
        return await book.related_run(
            objective,
            refers_to=refers_to,
            conversation_id=conversation_id,
            customer_ref=None,
            now=at,
        )

    # The referred objective has no finished run: no other run stands in for it.
    assert await related(done.id, queued.id, now) is None
    # A run of the objective being started never offers to it.
    assert await related(done.id, None, now) is None
    # Pointing at the objective itself (starting it, a retry) counts as pointing at none:
    # the conversation's newest finished run within the window.
    assert await related(queued.id, queued.id, now) == run
    assert await related(queued.id, done.id, now + timedelta(hours=25)) is None
    # Another conversation's objective is not read, even when referred to.
    assert (
        await book.related_run(
            queued.id,
            refers_to=done.id,
            conversation_id=ConversationId(UUID(int=99)),
            customer_ref=None,
            now=now,
        )
        is None
    )
    assert await related(queued.id, done.id, now) == run


# --- today's dispatcher on objectives ----------------------------------------------------


async def test_a_second_request_opens_a_second_objective_and_pauses_the_first(
    chat: ChatHarness,
) -> None:
    pay = await chat.say(button=intent_payload("TOY_PAY"))
    explain = await chat.say(
        "explain it now",
        reading=Reading(requests=[Request(intent="TOY_EXPLAIN", when=When.NOW, confidence=0.9)]),
    )
    assert pay.understanding is not None
    assert explain.understanding is not None
    pay_run = await chat.traversal(pay.understanding.target_traversal_id)
    explain_run = await chat.traversal(explain.understanding.target_traversal_id)
    assert pay_run.case_id != explain_run.case_id
    first, second = await _case(chat, pay_run.case_id), await _case(chat, explain_run.case_id)
    assert (first.intent, second.intent) == ("TOY_PAY", "TOY_EXPLAIN")
    assert (first.status, second.status) == (CaseStatus.WAITING, CaseStatus.WAITING)
    state = (await _state(chat, pay.conversation_id)).state
    assert state.objectives == ObjectiveAgenda(active=second.case_id, paused=(first.case_id,))

    # Answering the second ends it: RESOLVED, off the agenda; the first is asked about.
    done = await chat.say("yes", reading=Reading())  # its label is read too
    assert done.understanding is not None
    assert (await _case(chat, explain_run.case_id)).status is CaseStatus.RESOLVED
    state = (await _state(chat, pay.conversation_id)).state
    assert state.objectives == ObjectiveAgenda(paused=(first.case_id,))
    assert state.asking is not None
    assert state.asking.objective == first.case_id
    await chat.say("yes")
    state = (await _state(chat, pay.conversation_id)).state
    assert state.objectives == ObjectiveAgenda(active=first.case_id)


async def test_a_question_view_carries_when_it_was_asked(chat: ChatHarness) -> None:
    asked_at = chat.clock.now()
    pay = await chat.say(button=intent_payload("TOY_PAY"))
    assert pay.understanding is not None
    chat.clock.advance(timedelta(minutes=2))
    async with chat.uow_factory() as uow:
        view = await load_one(
            uow,
            TraversalId(UUID(str(pay.understanding.target_traversal_id))),
            graphs=chat.engine.runtime.graphs,
        )
    assert view is not None
    assert view.pending_asked_at == asked_at


async def test_a_legacy_case_with_an_open_run_is_still_reachable(
    chat: ChatHarness, seeded_ids: IdGenerator
) -> None:
    """A case written before objectives (no intent) keeps its open runs
    reachable: asking for its workflow finds it (confirmed first)."""
    legacy = Case(
        case_id=CaseId(seeded_ids.new()),
        tenant_id=TENANT,
        status=CaseStatus.OPEN,
        owner=CaseOwner.AUTOMATION,
        priority=3,
        version=1,
        opened_at=chat.clock.now(),
        customer_ref="ref:1",
    )
    async with chat.uow_factory() as uow:
        await uow.cases.open(legacy)
        await uow.commit()
    started = await chat.engine.runtime.runtime.start_traversal(
        StartRequest(graph="toy_pay@1", case_id=legacy.case_id)
    )
    assert isinstance(started, Started)
    chat.customer_context.refs = ["ref:1"]
    await chat.start()
    asked = await chat.say(button=intent_payload("TOY_PAY"))
    assert asked.understanding is not None
    assert asked.understanding.action_kind == "ConfirmRepeat"
    reply = await chat.say("yes")
    assert reply.understanding is not None
    assert reply.understanding.target_traversal_id == str(started.traversal_id)
    assert await _case(chat, legacy.case_id) == legacy


async def test_related_run_never_reads_another_customers_run(
    chat: ChatHarness, seeded_ids: IdGenerator
) -> None:
    """Isolation: the related run, referred to or the window's newest, is a run of
    the confirmed customer or an untagged one; never another customer's, and with nobody
    confirmed only an untagged one."""
    book = _book(chat, seeded_ids)
    conversation_id, done, run = await _explained(chat, seeded_ids, ref="ref:1")
    _, turn = await _turn(chat, "m-isolation")
    queued = await book.record(
        "TOY_PAY", {}, conversation_id=conversation_id, customer_ref=None, turn=turn.id
    )
    now = chat.clock.now()

    async def related(refers_to: CaseId | None, customer: str | None) -> object:
        return await book.related_run(
            queued.id,
            refers_to=refers_to,
            conversation_id=conversation_id,
            customer_ref=customer,
            now=now,
        )

    assert await related(None, "ref:1") == run
    assert await related(done.id, "ref:1") == run
    assert await related(None, "ref:2") is None
    assert await related(done.id, "ref:2") is None
    assert await related(None, None) is None
    assert await related(done.id, None) is None
