"""`rengine chat --contact <mobile> [--new] [--fixture <scenario>]`: chat with the
orchestrator in the terminal.

The engine runs in this process: each line is a turn through `HandleTurn`; a background
worker loop fires timers and delivers signals (provider callbacks arrive through the engine
API's webhook intake) and every reply — from a turn or a background outcome — is printed
from the outbox (CLI channel delivery). Choices are numbered; type the number, the label, or
free text. `/new` starts a new conversation for the same contact, `/quit` leaves.
"""

import asyncio
from collections.abc import Awaitable, Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, field
from typing import Annotated, Protocol
from uuid import UUID

import typer

from engine.channels.cli import ChoicePayload, CliChannel, NextPage, resolve_input
from engine.channels.port import ChannelRendering
from engine.conversation.turn_gateway import InboundMessage
from engine.entrypoints.mock_control import MockControlError
from engine.models.port import ModelNotConfigured
from engine.response.composer_types import OutboundMessage

CHANNEL = "cli"
KEY_HELP = (
    "GOOGLE_API_KEY is not set: free-text turns need the real Gemini binding agent. "
    "Add GOOGLE_API_KEY=<key> to .env and restart. Numbered choices still work."
)


class ChatSession(Protocol):
    """What the chat loop needs from the wired engine (bootstrap provides it)."""

    async def start(self, *, user_key: str, new: bool) -> None: ...

    async def send(self, message: InboundMessage) -> None: ...

    async def deliver(self) -> int:
        """Print every pending reply of the CLI channel."""
        ...

    def new_message_id(self) -> str: ...


type ChatSink = Callable[[UUID, OutboundMessage, ChannelRendering], Awaitable[None]]
type ChatSessionFactory = Callable[[ChatSink, str | None], AbstractAsyncContextManager[ChatSession]]
"""(sink, fixture) → a running session (engine + background worker), closed on exit."""


@dataclass
class Screen:
    """Prints replies and remembers the last choice layout (typed numbers map to it)."""

    channel: CliChannel = field(default_factory=CliChannel)
    last: tuple[OutboundMessage, ChannelRendering] | None = None
    page: int = 0

    async def show(self, _: UUID, message: OutboundMessage, rendering: ChannelRendering) -> None:
        typer.echo(_indent(rendering.text))
        if rendering.layout.choices:
            self.last = (message, rendering)
            self.page = 0

    def next_page(self, page: int) -> None:
        if self.last is None:
            return
        message, _ = self.last
        rendering = self.channel.render(message, page=page)
        self.last, self.page = (message, rendering), page
        typer.echo(_indent(rendering.text))


def create_chat_app(factory: ChatSessionFactory | None) -> typer.Typer:
    app = typer.Typer()

    @app.callback(invoke_without_command=True)
    def chat(
        contact: Annotated[
            str, typer.Option("--contact", help="Customer mobile (the CLI user key).")
        ],
        new: Annotated[bool, typer.Option("--new", help="Start a new conversation.")] = False,
        fixture: Annotated[
            str | None, typer.Option("--fixture", help="Load a mock backend scenario first.")
        ] = None,
    ) -> None:
        """Chat with the orchestrator in the terminal."""
        if factory is None:
            typer.echo("chat is not wired", err=True)
            raise typer.Exit(2)
        try:
            asyncio.run(run_chat(factory, contact=contact, new=new, fixture=fixture))
        except MockControlError as error:
            typer.echo(str(error), err=True)
            raise typer.Exit(1) from None

    return app


async def run_chat(
    factory: ChatSessionFactory, *, contact: str, new: bool, fixture: str | None
) -> None:
    screen = Screen()
    async with factory(screen.show, fixture) as session:
        await session.start(user_key=contact, new=new)
        await session.deliver()
        typer.echo("(type /quit to leave, /new for a new conversation)")
        while True:
            line = (await asyncio.to_thread(_read_line)).strip()
            if line in ("/quit", "/exit"):
                return
            if not line:
                continue
            if line == "/new":
                await session.start(user_key=contact, new=True)
                await session.deliver()
                continue
            text: str | None = line
            button: str | None = None
            if screen.last is not None:
                chosen = resolve_input(screen.last[1], line)
                if isinstance(chosen, NextPage):
                    screen.next_page(chosen.page)
                    continue
                if isinstance(chosen, ChoicePayload):
                    text, button = None, chosen.payload
            message = InboundMessage(
                channel=CHANNEL,
                user_key=contact,
                channel_msg_id=session.new_message_id(),
                text=text,
                button=button,
            )
            try:
                await session.send(message)
            except ModelNotConfigured:
                typer.echo(KEY_HELP, err=True)
            await session.deliver()


def _read_line() -> str:
    try:
        return input("you> ")
    except EOFError:
        return "/quit"


def _indent(text: str) -> str:
    return "\n".join(
        f"bot> {line}" if i == 0 else f"     {line}" for i, line in enumerate(text.splitlines())
    )
