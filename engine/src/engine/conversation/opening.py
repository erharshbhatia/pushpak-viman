"""`StartConversation`: open (or reopen) a contact's conversation and greet.

A conversation with a pending question asks it again (its own yes/no question, else the
active objective's); otherwise a greeting. A customer's open objectives elsewhere are not
offered on their own: asking for one confirms it first.
"""

from dataclasses import dataclass
from uuid import UUID

from engine.conversation.greeting import Greetings
from engine.conversation.replies import Replies
from engine.conversation.session import ConversationSession
from engine.conversation.turn_gateway import TurnGateway
from engine.domain.conversation import ConversationId
from engine.observability.trace_ids import trace_scope
from engine.observability.tracing import NoOpTracer, SpanKind, SpanSpec, Tracer
from engine.response.composer_types import OutboundMessage


@dataclass(frozen=True, slots=True, kw_only=True)
class ConversationStarted:
    conversation_id: UUID
    messages: tuple[OutboundMessage, ...]
    queued: bool = False
    """Another worker holds the lease (the greeting was skipped)."""


class StartConversation:
    def __init__(
        self,
        *,
        gateway: TurnGateway,
        session: ConversationSession,
        replies: Replies,
        greetings: Greetings,
        owner: str,
        tracer: Tracer | None = None,
    ) -> None:
        self._tracer: Tracer = tracer if tracer is not None else NoOpTracer()
        self._gateway = gateway
        self._session = session
        self._replies = replies
        self._greetings = greetings
        self._owner = owner

    async def __call__(
        self, *, channel: str, user_key: str, new: bool = False
    ) -> ConversationStarted:
        conversation = await self._gateway.open_conversation(
            channel=channel, user_key=user_key, new=new
        )
        opened_id = conversation.conversation_id
        # The root span of the start: what it reads (the customer context, the
        # greeting identity) nests here, with the session and user a turn's trace carries.
        spec = SpanSpec(
            kind=SpanKind.OPENING,
            name="conversation_start",
            session_id=str(opened_id),
            user_key=user_key,
            tags=(f"channel:{channel}",),
            metadata={"new": new},
        )
        with trace_scope(conversation_id=opened_id), self._tracer.span(spec) as span:
            started = await self._open(opened_id)
            span.update(
                output=" | ".join(m.context_text for m in started.messages if m.context_text)
                or None,
                metadata={"queued": started.queued, "messages": len(started.messages)},
            )
            return started

    async def _open(self, opened_id: ConversationId) -> ConversationStarted:
        token = self._gateway.lease_token(self._owner)
        record = await self._gateway.acquire(opened_id, owner=token)
        if record is None:
            return ConversationStarted(conversation_id=opened_id, messages=(), queued=True)
        try:
            context = await self._session.load(record, opening=True)
            state = context.state
            messages: list[OutboundMessage] = []
            active = context.objectives.active
            run = context.open.get(active.live_run) if active and active.live_run else None
            if state.asking is not None:
                messages.append(self._replies.ask(state.asking))
            elif run is not None:
                messages.append(self._replies.reprompt(run, back=False))
            if not messages and not context.has_outbound:
                welcome = await self._greetings.opening_text(opened_id, state.contact)
                messages.append(
                    self._replies.plain(welcome).model_copy(update={"welcome_length": len(welcome)})
                )
            messages = await self._session.save_opening(
                record,
                state,
                channel=context.channel,
                messages=messages,
                lease_owner=token,
                customer_context=context.customer_fetch.ready(),
            )
        finally:
            await self._gateway.release(opened_id, owner=token)
        return ConversationStarted(conversation_id=opened_id, messages=tuple(messages))
