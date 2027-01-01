"""Shared in-memory test chat, feed, and trace handling.

InteractiveTestWorld runs turns through the production conversation layer
and settles each action before returning. SimulatorPreviewWorld adds the mock
controls: a frozen clock and signed simulated events. Explicit connected tests use only the
shared chat interface; their separate adapter supplies real time and configured backend tools.
"""

from datetime import datetime, timedelta
from typing import Protocol
from uuid import UUID

from engine.application.builder.ports import RESERVED_MESSAGE_PREFIX, FailedVisit, WorldRefused
from engine.application.builder.preview_failures import failed_visit
from engine.application.builder.results import RefusalCode
from engine.application.conversation_feed import Feed, read_feed
from engine.application.traversal_report import TraversalReport, load_traversal_report
from engine.application.web_chat import TurnSent
from engine.bootstrap import ConversationEngine
from engine.channels.port import Delivered, DeliveryResult
from engine.conversation.payloads import intent_payload
from engine.conversation.turn_gateway import InboundMessage
from engine.domain.clock import Clock
from engine.domain.contact import contact_channel_of
from engine.domain.conversation import ConversationId
from engine.domain.outcome import Completed
from engine.domain.traversal import TraversalId
from engine.domain.wait import WaitKind
from engine.persistence.ports.uow import UnitOfWorkFactory
from engine.response.composer_types import OutboundMessage
from engine.response.outbox import OutboxDelivery
from engine.routing.router import is_eligible
from simulator.driver import ResolvedEvent
from simulator.harness.models import ModelUse
from simulator.harness.probe import all_visits
from simulator.harness.settle import ExtraDuty
from simulator.harness.tracker import TraversalTracker
from simulator.harness.world import Contact, World

START_MESSAGE = RESERVED_MESSAGE_PREFIX + "start-{n}"
MAX_CORRELATIONS = 50
"""Registrations read per waiting traversal when choosing an event's default key."""


class FeedDelivery:
    """`ChannelDelivery` for a preview world's channel: the author reads the feed, so
    delivering an outbox row only marks it delivered (as the `web` channel does)."""

    def __init__(self, channel: str) -> None:
        self._channel = channel

    @property
    def name(self) -> str:
        return self._channel

    async def deliver(self, conversation_id: UUID, message: OutboundMessage) -> DeliveryResult:
        return Delivered()


class InteractiveState(Protocol):
    """Memory state shared by mock previews and explicit connected test chats."""

    @property
    def clock(self) -> Clock: ...
    @property
    def uow_factory(self) -> UnitOfWorkFactory: ...
    @property
    def contact(self) -> Contact: ...
    @property
    def model_use(self) -> ModelUse: ...
    @property
    def tracker(self) -> TraversalTracker: ...
    async def settle(self) -> None: ...
    async def aclose(self) -> None: ...


def outbox_duty(world: InteractiveState, channel: str) -> ExtraDuty:
    """The settle duty that delivers the world's due outbox rows for `channel`."""
    delivery = OutboxDelivery(
        uow_factory=world.uow_factory, clock=world.clock, channel=FeedDelivery(channel)
    )
    return delivery.deliver_pending


class InteractiveTestWorld:
    """Shared chat/feed/trace implementation, without mock controls. `PreviewSessions`
    serializes the actions on one world (one writer)."""

    def __init__(
        self,
        world: InteractiveState,
        *,
        engine: ConversationEngine,
        feed_limit: int,
        start_intent: str | None = None,
    ) -> None:
        self._world = world
        self._engine = engine
        self._feed_limit = feed_limit
        self._start_intent = start_intent
        self._conversation: ConversationId | None = None
        self._starts = 0

    # --- PreviewWorld ---------------------------------------------------------------------

    @property
    def clock_at(self) -> datetime:
        return self._world.clock.now()

    @property
    def user_key(self) -> str:
        return self._world.contact.user_key

    @property
    def channel(self) -> str:
        return self._world.contact.channel

    @property
    def model_calls(self) -> int:
        return self._world.model_use.calls

    async def start(self) -> Feed | WorldRefused:
        """Open the conversation; with a start intent, send its menu choice (Layer 1) when
        the menu offers it, else the intent's first example text (the binding agent)."""
        feed = await self.open_conversation(new=False)
        if self._start_intent is None:
            return feed
        message = self._start_message(self._start_intent)
        if isinstance(message, WorldRefused):
            return message
        text, button = message
        self._starts += 1
        sent = await self.send(
            message_id=START_MESSAGE.format(n=self._starts), text=text, button=button, after=None
        )
        return sent.feed

    async def open_conversation(self, *, new: bool) -> Feed:
        started = await self._engine.start_conversation(
            channel=self.channel, user_key=self.user_key, new=new
        )
        self._conversation = ConversationId(started.conversation_id)
        await self._world.settle()
        return await self._feed(after=None)

    async def send(
        self, *, message_id: str, text: str | None, button: str | None, after: UUID | None
    ) -> TurnSent:
        reply = await self._engine.handle_turn(
            InboundMessage(
                channel=self.channel,
                user_key=self.user_key,
                channel_msg_id=message_id,
                text=text,
                button=button,
            )
        )
        self._conversation = ConversationId(reply.conversation_id)
        await self._world.settle()
        return TurnSent(
            feed=await self._feed(after=after), duplicate=reply.duplicate, queued=reply.queued
        )

    async def messages(self, *, after: UUID | None) -> Feed:
        await self._world.settle()
        return await self._feed(after=after)

    async def traversal_report(self, traversal_id: TraversalId) -> TraversalReport | None:
        graphs = self._engine.runtime.graphs
        return await load_traversal_report(self._world.uow_factory, traversal_id, graphs)

    async def failures(self) -> tuple[FailedVisit, ...]:
        found: list[FailedVisit] = []
        async with self._world.uow_factory() as uow:
            for traversal_id in self._world.tracker.touched:
                traversal = await uow.traversals.get(traversal_id)
                if traversal is None:
                    continue
                # The loop limit fails a traversal between visits: its outcome has the reason.
                outcome = self._world.tracker.outcomes.get(traversal_id)
                reason = outcome.reason if isinstance(outcome, Completed) else None
                failed = failed_visit(traversal, await all_visits(uow, traversal_id), reason=reason)
                if failed is not None:
                    found.append(failed)
        return tuple(sorted(found, key=lambda f: f.at))

    async def aclose(self) -> None:
        await self._world.aclose()

    # --- helpers --------------------------------------------------------------------------

    def _start_message(self, intent: str) -> tuple[str | None, str | None] | WorldRefused:
        router = self._engine.router
        entry = router.catalog.get(intent)
        if entry is None:
            return WorldRefused(f"no root graph in this world serves the intent {intent!r}")
        contact_channel = contact_channel_of(self.channel)
        if not is_eligible(entry, contact_channel):
            return WorldRefused(
                f"{entry.graph} does not serve the {self.channel} channel "
                f"(requires.channels: {', '.join(sorted(entry.channels))})"
            )
        if any(offered.intent == intent for offered in router.menu(channel=contact_channel)):
            return None, intent_payload(intent)
        if not entry.examples:
            return WorldRefused(f"{intent} is not in the menu and has no example to send")
        return entry.examples[0], None

    async def _feed(self, *, after: UUID | None) -> Feed:
        if self._conversation is None:
            raise RuntimeError("the preview world has no conversation yet; call start()")
        return await read_feed(
            self._world.uow_factory, self._conversation, after=after, limit=self._feed_limit
        )


class SimulatorPreviewWorld(InteractiveTestWorld):
    """A mock-only interactive world, including simulated event/time controls."""

    _world: World

    def __init__(
        self,
        world: World,
        *,
        engine: ConversationEngine,
        feed_limit: int,
        start_intent: str | None = None,
    ) -> None:
        super().__init__(world, engine=engine, feed_limit=feed_limit, start_intent=start_intent)

    async def post_event(
        self, *, source: str, key: str | None, status: str, after: UUID | None
    ) -> Feed | WorldRefused:
        reference = (
            key or await self.awaited_key(source) or await self._world.mock.latest_key(source)
        )
        if reference is None:
            return WorldRefused(
                f"the mock has no record to send a {source} event for", RefusalCode.REFUSED
            )
        failed = await self._world.mock.post_event(ResolvedEvent(source, reference, status))
        await self._world.settle()
        if failed is not None:
            return WorldRefused(failed.reason, RefusalCode.REFUSED)
        return await self._feed(after=after)

    async def advance(self, by: timedelta, *, after: UUID | None) -> Feed:
        # One clock: the mock's clock is the world's FrozenClock plus its own offset.
        self._world.clock.advance(by)
        await self._world.settle()
        return await self._feed(after=after)

    async def awaited_key(self, source: str) -> str | None:
        """The key the conversation is waiting on for `source`: the latest live
        registration of the most recently touched traversal whose open wait takes events
        from `source` (as its event or one of its hints). A registration under the wait's
        own source wins over others the traversal made. None: nothing waits for it."""
        async with self._world.uow_factory() as uow:
            for traversal_id in reversed(self._world.tracker.touched):
                traversal = await uow.traversals.get(traversal_id)
                wait = traversal.wait if traversal is not None else None
                if wait is None or wait.kind is not WaitKind.EVENT:
                    continue
                if source != wait.event_source and source not in wait.hint_sources:
                    continue
                if wait.event_key is not None:
                    return wait.event_key
                registered = await uow.correlations.list_for_traversal(
                    traversal_id, now=self._world.clock.now(), limit=MAX_CORRELATIONS
                )
                own = [c for c in registered if c.source == wait.event_source] or registered
                if own:
                    return own[-1].correlation_key
        return None
