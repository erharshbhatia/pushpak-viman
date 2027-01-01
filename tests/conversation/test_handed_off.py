"""A workflow handed to the team, before and after a team member picks it up.

`toy_lookup` asks one question and then hands the case to the team (as a failed lookup does);
it also lets the customer ask for a person from that question (`on_human_request`). Until a
team member claims the task the objective is only "with the team": the bot keeps serving
other requests and posts what is about it to the task (phase 1). Once claimed, or when the
customer asked for the person, the person owns the whole chat (phase 2); after the release the
bot is back. Readings are constructed, on memory and on Postgres.
"""

import shutil
from collections.abc import AsyncIterator
from datetime import timedelta
from pathlib import Path
from uuid import UUID

import pytest
from sqlalchemy.ext.asyncio import create_async_engine

from engine.conversation.payloads import intent_payload
from engine.conversation.reading import Control, Reading, Request, When
from engine.conversation.session import ConversationSession
from engine.domain.clock import FrozenClock
from engine.domain.conversation import ConversationId, ConversationOwner
from engine.domain.human_task import HumanTask, HumanTaskId, HumanTaskStatus, ReleaseOutcome
from engine.domain.ids import IdGenerator
from engine.domain.traversal import TraversalId, TraversalStatus
from tests.conversation.harness import GRAPHS as SHARED_GRAPHS
from tests.conversation.harness import ChatHarness, chat_harness, texts
from tests.persistence.contracts.conftest import _truncate_engine_tables

HANDOFF_GRAPHS = Path(__file__).parent / "fixtures" / "handoff_graphs"
"""Only the graph these tests add (`toy_lookup`); kept out of the shared directory so the
shared catalog's intents stay as the other conversation tests expect."""
SHARED = ("toy_alarm", "toy_explain", "toy_handoff")
"""The shared fixture graphs this catalog also needs (not `toy_pay`)."""
HANDED = "I couldn't find it, so I've passed this to our team."
WITH_TEAM = "Our support engineers have your request"  # no workflow title
AGENT_OWNED = "A support engineer is handling this chat and will answer you here."


def _catalog(directory: Path) -> Path:
    """The graphs of this catalog in one directory: the shared copies plus our own."""
    for name in SHARED:
        shutil.copytree(SHARED_GRAPHS / name, directory / name)
    for own in HANDOFF_GRAPHS.iterdir():
        shutil.copytree(own, directory / own.name)
    return directory


@pytest.fixture(params=["memory", "postgres"])
async def chat(
    request: pytest.FixtureRequest,
    frozen_clock: FrozenClock,
    seeded_ids: IdGenerator,
    tmp_path: Path,
) -> AsyncIterator[ChatHarness]:
    graphs = _catalog(tmp_path / "graphs")
    if request.param == "memory":
        async with chat_harness(frozen_clock, seeded_ids, graphs_dir=graphs) as harness:
            yield harness
        return
    url: str = request.getfixturevalue("postgres_url")
    try:
        async with chat_harness(
            frozen_clock, seeded_ids, database_url=url, graphs_dir=graphs
        ) as harness:
            yield harness
    finally:
        engine = create_async_engine(url)
        try:
            await _truncate_engine_tables(engine)
        finally:
            await engine.dispose()


def wants(intent: str) -> Reading:
    return Reading(requests=[Request(intent=intent, when=When.NOW, confidence=1.0)])


async def _handed_off(chat: ChatHarness) -> tuple[str, HumanTask]:
    """The lookup reaches its HANDOFF; returns its run and the OPEN task nobody claimed."""
    await chat.start()
    asked = await chat.say(button=intent_payload("TOY_LOOKUP"))
    assert "Shall I look up your record?" in texts(asked.messages)
    handed = await chat.say("yes")
    assert HANDED in texts(handed.messages)
    assert handed.understanding is not None
    run = handed.understanding.target_traversal_id
    assert run is not None
    assert (await chat.traversal(run)).status is TraversalStatus.WAITING_HUMAN
    async with chat.uow_factory() as uow:
        task = await uow.human_tasks.get_active_for_traversal(TraversalId(UUID(run)))
    assert task is not None
    assert (task.status, task.assignee) == (HumanTaskStatus.OPEN, None)
    return run, task


async def _owner(chat: ChatHarness, conversation_id: UUID) -> ConversationOwner:
    async with chat.uow_factory() as uow:
        conversation = await uow.conversations.get(ConversationId(conversation_id))
    assert conversation is not None
    return conversation.owner


async def _notes(chat: ChatHarness, task: HumanTask) -> list[str]:
    async with chat.uow_factory() as uow:
        notes = await uow.human_tasks.list_notes(HumanTaskId(task.task_id), limit=20)
    return [note.body for note in notes if note.author == "customer"]


async def test_the_bot_serves_other_requests_until_the_task_is_claimed(chat: ChatHarness) -> None:
    """The stored chat: handoff, then an unrelated request. It starts its workflow (the task
    stays OPEN and gets nothing); a message about the lookup goes to the task with a truthful
    reply; once claimed, everything goes to the person; after the release the bot is back."""
    run, task = await _handed_off(chat)

    other = await chat.say("explain my usage", reading=wants("TOY_EXPLAIN"))
    assert other.understanding is not None
    assert (other.understanding.rule, other.understanding.target_graph) == (
        "request.start",
        "toy_explain",
    )
    assert "Is that clear?" in texts(other.messages)
    assert AGENT_OWNED not in texts(other.messages)
    assert await _owner(chat, other.conversation_id) is ConversationOwner.AUTOMATION
    done = await chat.say("yes", reading=Reading())  # its label is read too
    assert "Glad to help." in texts(done.messages)
    # The lookup is not the bot's to continue: it is not offered when the other one ends.
    assert "Toy lookup" not in texts(done.messages)
    assert (await chat.traversal(run)).status is TraversalStatus.WAITING_HUMAN
    assert await _notes(chat, task) == []

    about = await chat.say("any news on my record?", reading=wants("TOY_LOOKUP"))
    assert about.understanding is not None
    assert (about.understanding.rule, about.understanding.target_traversal_id) == (
        "handed_off.posted",
        run,
    )
    assert WITH_TEAM in texts(about.messages)
    assert "help with other things" in texts(about.messages)
    shown = {line.intent: line.status for line in chat.reader.requests[-1].input.objectives}
    assert shown["TOY_LOOKUP"] == "WITH_TEAM"
    assert await _notes(chat, task) == ["any news on my record?"]

    claimed = await chat.tasks.claim(task.task_id, agent="asha")
    assert isinstance(claimed, HumanTask)
    owned = await chat.say("explain my usage", reading=wants("TOY_EXPLAIN"))
    assert owned.understanding is not None
    assert owned.understanding.rule == "owner_agent"
    assert texts(owned.messages) == AGENT_OWNED
    assert await _owner(chat, owned.conversation_id) is ConversationOwner.AGENT
    assert await _notes(chat, task) == ["any news on my record?", "explain my usage"]

    released = await chat.tasks.release(task.task_id, ReleaseOutcome(code="RESOLVED"))
    assert isinstance(released, HumanTask)
    await chat.advance(timedelta(seconds=1))
    assert (await chat.traversal(run)).status is TraversalStatus.COMPLETED
    assert "Our team has finished with your record." in texts(await chat.delivered())
    back = await chat.say("explain my usage", reading=wants("TOY_EXPLAIN"))
    assert back.understanding is not None
    assert back.understanding.rule == "request.start"
    assert await _owner(chat, back.conversation_id) is ConversationOwner.AUTOMATION


async def test_a_handoff_the_customer_asked_for_is_the_persons_at_once(chat: ChatHarness) -> None:
    """The customer asked to leave the bot, so the person owns the chat
    before anyone claims the task."""
    await chat.start()
    await chat.say(button=intent_payload("TOY_LOOKUP"))
    handed = await chat.say("a person please", reading=Reading(control=Control.HUMAN))
    assert handed.understanding is not None
    assert handed.understanding.rule == "control.human_passed"
    assert HANDED in texts(handed.messages)
    assert await _owner(chat, handed.conversation_id) is ConversationOwner.AGENT
    owned = await chat.say("explain my usage", reading=wants("TOY_EXPLAIN"))
    assert owned.understanding is not None
    assert (owned.understanding.rule, texts(owned.messages)) == ("owner_agent", AGENT_OWNED)
    tapped = await chat.say(button=intent_payload("TOY_EXPLAIN"))
    assert tapped.understanding is not None
    assert tapped.understanding.rule == "form.owner_agent"


async def test_with_the_team_stop_and_a_request_for_a_person_go_to_the_task(
    chat: ChatHarness,
) -> None:
    """Phase 1, nothing else going on: `stop` does not cancel the run waiting for a person and
    a request for a person makes no second handoff; both reach the task, the replies say so,
    and the bot keeps the chat."""
    run, task = await _handed_off(chat)
    stopped = await chat.say("cancel it", reading=Reading(control=Control.STOP))
    assert stopped.understanding is not None
    assert stopped.understanding.rule == "handed_off.stop"
    assert "can't change it from here" in texts(stopped.messages)
    assert (await chat.traversal(run)).status is TraversalStatus.WAITING_HUMAN
    person = await chat.say("I want a human", reading=Reading(control=Control.HUMAN))
    assert person.understanding is not None
    assert person.understanding.rule == "handed_off.person"
    assert "already have your request" in texts(person.messages)
    tapped = await chat.say(button=intent_payload("TOY_LOOKUP"))
    assert tapped.understanding is not None
    assert tapped.understanding.rule == "handed_off.form"
    assert await _notes(chat, task) == ["cancel it", "I want a human", intent_payload("TOY_LOOKUP")]
    assert await _owner(chat, person.conversation_id) is ConversationOwner.AUTOMATION
    async with chat.uow_factory() as uow:
        assert (await uow.human_tasks.get(HumanTaskId(task.task_id))) == task


async def test_a_message_the_task_did_not_take_is_never_said_to_reach_a_person(
    chat: ChatHarness, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The task no longer takes customer messages (its person released it meanwhile): the
    reply never says the message reached a person or the team; it shows what is pending,
    or the menu, as any re-ask does."""
    run, task = await _handed_off(chat)

    async def not_posted(*_: object) -> bool:
        return False

    monkeypatch.setattr(ConversationSession, "post_to_agent", not_posted)
    about = await chat.say("any news on my record?", reading=wants("TOY_LOOKUP"))
    assert about.understanding is not None
    assert about.understanding.rule == "handed_off.posted"
    assert WITH_TEAM not in texts(about.messages)
    assert texts(about.messages)
    stopped = await chat.say("cancel it", reading=Reading(control=Control.STOP))
    assert stopped.understanding is not None
    assert stopped.understanding.rule == "handed_off.stop"
    assert "sent them your message" not in texts(stopped.messages)

    claimed = await chat.tasks.claim(task.task_id, agent="asha")
    assert isinstance(claimed, HumanTask)
    owned = await chat.say("explain my usage", reading=wants("TOY_EXPLAIN"))
    assert owned.understanding is not None
    assert owned.understanding.rule == "owner_agent"
    assert AGENT_OWNED not in texts(owned.messages)
    assert texts(owned.messages)
    assert await _notes(chat, task) == []
    assert (await chat.traversal(run)).status is TraversalStatus.WAITING_HUMAN
