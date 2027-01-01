import ast
from datetime import timedelta
from uuid import UUID

import pytest

from engine.conversation.customer_context import needs_fetch
from engine.conversation.payloads import intent_payload
from engine.conversation.reading import Reading, Request, When
from engine.conversation.turn_gateway import InboundMessage
from engine.domain.case import CaseId
from engine.domain.clock import FrozenClock
from engine.domain.conversation import ConversationId
from engine.domain.customer_context import CustomerContext, CustomerContextStatus
from engine.domain.human_task import HumanTaskId
from engine.domain.outcome import Handoff
from engine.runtime.port import Started, StartRequest
from engine.settings import CustomerContextSettings
from engine.tools.results import CallScope, Success
from tests.conversation.harness import CONTACT, REPO, ChatHarness
from tests.events.support import GRAPHS as EVENT_GRAPHS
from tests.graph_fixtures import load_registry


@pytest.mark.parametrize(
    ("status", "age_s", "channel", "expected"),
    [
        (None, 0, "whatsapp", True),
        (None, 0, "web", True),  # WEB is a default channel
        (None, 0, "voice", False),
        (CustomerContextStatus.FOUND, 3599, "whatsapp", False),
        (CustomerContextStatus.NONE, 3600, "whatsapp", True),
        (CustomerContextStatus.UNAVAILABLE, 59, "whatsapp", False),
        (CustomerContextStatus.UNAVAILABLE, 60, "whatsapp", True),
    ],
)
def test_context_freshness(
    frozen_clock: FrozenClock,
    status: CustomerContextStatus | None,
    age_s: int,
    channel: str,
    expected: bool,
) -> None:
    now = frozen_clock.now()
    held = (
        CustomerContext(status=status, fetched_at=now - timedelta(seconds=age_s))
        if status is not None
        else None
    )
    assert needs_fetch(held, channel, now, CustomerContextSettings(operation="lookup")) is expected
    assert not needs_fetch(held, channel, now, CustomerContextSettings())


def test_conversation_code_does_not_read_stored_links() -> None:
    for module in (REPO / "engine/src/engine/conversation").rglob("*.py"):
        tree = ast.parse(module.read_text())
        assert not any(
            isinstance(node, ast.Attribute) and node.attr == "linked_customers"
            for node in ast.walk(tree)
        ), module


async def test_first_request_waits_for_slow_refs_to_resume_the_customers_open_objective(
    chat: ChatHarness,
) -> None:
    """On another conversation, the same request of the same customer resumes their
    open objective; the first request waits longer for the customer's references to find it."""
    started = await chat.say(button=intent_payload("TOY_PAY"), contact="5550000002")
    assert started.understanding is not None
    old_case = (await chat.traversal(started.understanding.target_traversal_id)).case_id
    async with chat.uow_factory() as uow:
        await uow.cases.set_customer_if_unset(old_case, customer_ref="ref:1")
        await uow.commit()

    chat.customer_context.refs = ["ref:1"]
    chat.customer_context.delay_s = 0.6  # Outside the normal wait, inside the first-case deadline.
    asked = await chat.say(button=intent_payload("TOY_PAY"))
    assert asked.understanding is not None
    assert asked.understanding.rule == "form.intent"
    assert asked.understanding.action_kind == "ConfirmRepeat"
    resumed = await chat.say("yes")
    assert resumed.understanding is not None
    assert resumed.understanding.target_traversal_id == started.understanding.target_traversal_id
    assert resumed.conversation_id != started.conversation_id

    other = await chat.say(
        "explain it now",
        reading=Reading(requests=[Request(intent="TOY_EXPLAIN", when=When.NOW, confidence=0.9)]),
    )
    assert other.understanding is not None
    assert (await chat.traversal(other.understanding.target_traversal_id)).case_id != old_case


async def _handed_off_elsewhere(chat: ChatHarness) -> Started:
    """The customer's objective on another conversation waits for a person (its task OPEN)."""
    graph = load_registry(EVENT_GRAPHS).require("handoff_flow@1")
    runtime = chat.engine.runtime
    runtime.graphs.register(graph)
    started = await chat.say(button=intent_payload("TOY_EXPLAIN"), contact="5550000002")
    assert started.understanding is not None
    case_id = (await chat.traversal(started.understanding.target_traversal_id)).case_id
    async with chat.uow_factory() as uow:
        await uow.cases.set_customer_if_unset(case_id, customer_ref="ref:1")
        await uow.commit()
    handoff = await runtime.runtime.start_traversal(
        StartRequest(
            graph=str(graph.ref), case_id=case_id, origin_conversation_id=started.conversation_id
        )
    )
    assert isinstance(handoff, Started)
    assert isinstance(handoff.outcome, Handoff)
    assert handoff.outcome.human_task_id is not None
    return handoff


@pytest.mark.parametrize("starts_workflow", [False, True])
async def test_first_returning_message_reaches_agent_after_prefetch(
    chat: ChatHarness, starts_workflow: bool
) -> None:
    """The person owns the customer's chats once they picked the task up (before
    once, an unclaimed task did too; see the test below for that case)."""
    handoff = await _handed_off_elsewhere(chat)
    assert isinstance(handoff.outcome, Handoff)
    task_id = HumanTaskId(handoff.outcome.human_task_id or UUID(int=0))
    async with chat.uow_factory() as uow:
        task = await uow.human_tasks.get(task_id)
        assert task is not None
        await uow.human_tasks.claim(
            task_id, agent="asha", expected_version=task.version, now=chat.clock.now()
        )
        await uow.commit()

    chat.clock.advance(timedelta(seconds=1))
    chat.customer_context.refs = ["ref:1"]
    if starts_workflow:
        chat.customer_context.delay_s = 0.6
        button = intent_payload("TOY_PAY")
        reply = await chat.say(button=button)
        expected_body = button
    else:
        expected_body = "menu"
        reply = await chat.say(expected_body, reading=Reading())
    assert reply.understanding is not None
    assert reply.understanding.rule in {"form.owner_agent", "owner_agent"}
    assert reply.understanding.target_traversal_id == str(handoff.traversal_id)
    async with chat.uow_factory() as uow:
        notes = await uow.human_tasks.list_notes(task_id, limit=2)
    assert [(note.author, note.body) for note in notes] == [("customer", expected_body)]

    await chat.advance(timedelta(minutes=10))
    await chat.delivered()
    recipients = [
        item.conversation_id
        for item in chat.delivery_log
        if item.message.text == "Sorry, nobody is free right now."
    ]
    assert recipients == [reply.conversation_id]


async def test_confirmation_does_not_retag_another_accounts_case(chat: ChatHarness) -> None:
    chat.customer_context.refs = ["ref:1", "ref:2"]
    started = await chat.say(button=intent_payload("TOY_PAY"))
    assert started.understanding is not None
    case_id = (await chat.traversal(started.understanding.target_traversal_id)).case_id
    accepted = await chat.accept_only(
        InboundMessage(channel="cli", user_key=CONTACT, channel_msg_id="confirm", text="CARD")
    )
    async with chat.uow_factory() as uow:
        conversation = accepted.conversation
        initial = await uow.cases.get(case_id)
        assert initial is not None
        assert initial.customer_ref is None
    for ref in ("ref:1", "ref:2"):
        linked = await chat.engine.tools.gateway.call(
            "engine.contact.link_customer",
            {"contact": str(conversation.contact_id), "customer_ref": ref},
            CallScope(case_id=case_id, turn_id=accepted.turn.turn_id),
        )
        assert isinstance(linked, Success)
    async with chat.uow_factory() as uow:
        first = await uow.cases.get(case_id)
        assert first is not None
        # Tagged once (the second confirmation did not retag it).
        assert (first.customer_ref, first.version) == ("ref:1", initial.version + 1)
        state = await uow.conversation_states.load(ConversationId(conversation.conversation_id))
        assert state is not None
        assert state.state.confirmed_ref == "ref:2"
    await chat.say("CARD", msg_id="confirm")
    # The active objective is ref:1's: asking again records a new one for the confirmed
    # account (queued after the active one: a button never switches).
    queued = await chat.say(button=intent_payload("TOY_PAY"))
    assert queued.understanding is not None
    assert queued.understanding.action_kind == "Reask"
    async with chat.uow_factory() as uow:
        record = await uow.conversation_states.load(ConversationId(queued.conversation_id))
    assert record is not None
    # Kept beside the active one, in the background lane.
    background = record.state.objectives.background
    assert background is not None
    new_case_id = CaseId(background)
    assert new_case_id != case_id
    async with chat.uow_factory() as uow:
        new_case = await uow.cases.get(new_case_id)
        assert new_case is not None
        assert new_case.customer_ref == "ref:2"


async def test_new_workflow_does_not_inherit_first_of_multiple_prefetched_accounts(
    chat: ChatHarness,
) -> None:
    started = await chat.say(button=intent_payload("TOY_PAY"), contact="5550000002")
    assert started.understanding is not None
    existing = await chat.traversal(started.understanding.target_traversal_id)
    async with chat.uow_factory() as uow:
        await uow.cases.set_customer_if_unset(existing.case_id, customer_ref="ref:1")
        await uow.commit()

    chat.customer_context.refs = ["ref:1", "ref:2"]
    await chat.start()
    started = await chat.say(button=intent_payload("TOY_PAY"))
    assert started.understanding is not None
    current = await chat.traversal(started.understanding.target_traversal_id)
    assert current.case_id != existing.case_id

    accepted = await chat.accept_only(
        InboundMessage(channel="cli", user_key=CONTACT, channel_msg_id="confirm", text="CARD")
    )
    async with chat.uow_factory() as uow:
        case = await uow.cases.get(current.case_id)
        assert case is not None
        assert case.customer_ref is None
    result = await chat.engine.tools.gateway.call(
        "engine.contact.link_customer",
        {"contact": str(accepted.conversation.contact_id), "customer_ref": "ref:2"},
        CallScope(case_id=current.case_id, turn_id=accepted.turn.turn_id),
    )
    assert isinstance(result, Success)
    async with chat.uow_factory() as uow:
        case = await uow.cases.get(current.case_id)
        assert case is not None
        assert case.customer_ref == "ref:2"
        unchanged = await uow.cases.get(existing.case_id)
        assert unchanged is not None
        assert unchanged.customer_ref == "ref:1"


async def test_an_unclaimed_handoff_elsewhere_does_not_block_this_chat(chat: ChatHarness) -> None:
    """The customer's objective waiting for a person on another
    conversation, with nobody on it yet, does not take this chat away from the bot; nothing
    is posted to its task."""
    handoff = await _handed_off_elsewhere(chat)
    assert isinstance(handoff.outcome, Handoff)
    chat.clock.advance(timedelta(seconds=1))
    chat.customer_context.refs = ["ref:1"]
    reply = await chat.say(button=intent_payload("TOY_PAY"))
    assert reply.understanding is not None
    assert (reply.understanding.rule, reply.understanding.action_kind) == ("form.intent", "Start")
    async with chat.uow_factory() as uow:
        notes = await uow.human_tasks.list_notes(
            HumanTaskId(handoff.outcome.human_task_id or UUID(int=0)), limit=2
        )
        conversation = await uow.conversations.get(ConversationId(reply.conversation_id))
    assert notes == []
    assert conversation is not None
    assert conversation.owner.value == "AUTOMATION"
