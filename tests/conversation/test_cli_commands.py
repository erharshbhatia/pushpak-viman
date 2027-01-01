"""`rengine chat` loop and `rengine traversal show` rendering."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from uuid import UUID

from typer.testing import CliRunner

from engine.application.traversal_report import load_traversal_report
from engine.channels.cli import CliChannel
from engine.conversation.payloads import intent_payload
from engine.conversation.turn_gateway import InboundMessage
from engine.domain.traversal import TraversalId
from engine.entrypoints.chat_commands import ChatSession, ChatSink, create_chat_app
from engine.entrypoints.traversal_commands import render_report
from engine.response.composer_types import Choice, OutboundMessage
from tests.conversation.harness import ChatHarness

CONVERSATION = UUID(int=1)


@dataclass
class ScriptedSession:
    """Stands in for the wired engine: replies with a fixed menu and records what it got."""

    sink: ChatSink
    sent: list[InboundMessage] = field(default_factory=list)
    starts: list[bool] = field(default_factory=list)
    pending: list[OutboundMessage] = field(default_factory=list)

    async def start(self, *, user_key: str, new: bool) -> None:
        self.starts.append(new)
        self.pending.append(
            OutboundMessage(
                text="Here are the things I can do for you:",
                choices=(Choice(label="Pay", payload="re1c:intent:PAY"),),
            )
        )

    async def send(self, message: InboundMessage) -> None:
        self.sent.append(message)
        self.pending.append(OutboundMessage(text="ok"))

    async def deliver(self) -> int:
        count = len(self.pending)
        for message in self.pending:
            await self.sink(CONVERSATION, message, CliChannel().render(message))
        self.pending.clear()
        return count

    def new_message_id(self) -> str:
        return f"id-{len(self.sent)}"


def test_chat_maps_numbers_to_button_payloads_and_handles_commands() -> None:
    sessions: list[ScriptedSession] = []

    @asynccontextmanager
    async def factory(sink: ChatSink, fixture: str | None) -> AsyncIterator[ChatSession]:
        session = ScriptedSession(sink)
        sessions.append(session)
        yield session

    result = CliRunner().invoke(
        create_chat_app(factory), ["--contact", "5550000001"], input="1\nhello\n/new\n/quit\n"
    )
    assert result.exit_code == 0, result.output
    assert "bot> Here are the things I can do for you:" in result.output
    assert "1. Pay" in result.output
    session = sessions[0]
    assert session.sent[0].button == "re1c:intent:PAY"
    assert session.sent[0].text is None
    assert session.sent[1].text == "hello"
    assert session.starts == [False, True]


async def test_traversal_show_prints_the_visit_timeline(chat: ChatHarness) -> None:
    await chat.start()
    started = await chat.say(button=intent_payload("TOY_PAY"))
    await chat.say("UPI")
    assert started.understanding is not None
    assert started.understanding.target_traversal_id is not None
    report = await load_traversal_report(
        chat.uow_factory, TraversalId(UUID(started.understanding.target_traversal_id))
    )
    assert report is not None
    text = render_report(report)
    assert "toy_pay@1  AWAITING_INPUT" in text
    assert "toy_pay:pick_method [CHOOSE] COMPLETED --next--> confirm" in text
