"""Select the welcome from current identity evidence and the message catalog."""

import asyncio
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from contextvars import ContextVar
from datetime import timedelta

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StrictBool, ValidationError

from engine.conversation.messages import ConversationMessages
from engine.conversation.plan import Plan, PostToAgent, PostToTeam, StartEmergency
from engine.domain.clock import Clock
from engine.domain.contact import ContactChannel
from engine.domain.conversation import ContactInfo, ConversationId
from engine.graph.tools import OpClass
from engine.observability.logging import get_logger
from engine.observability.tracing import NoOpTracer, SpanHandle, SpanKind, SpanSpec, Tracer
from engine.tools.gateway import ToolGateway
from engine.tools.results import CallScope, Success
from engine.tools.sdk import Connector, Freshness

log = get_logger(__name__)
IDENTITY_TIMEOUT_S = 0.4
WHATSAPP_IDENTITY_TIMEOUT_S = 1.5


def allows_welcome(plan: Plan) -> bool:
    return not isinstance(plan.action, StartEmergency | PostToAgent | PostToTeam)


def select_greeting_identity(connectors: Sequence[Connector], gateway: ToolGateway) -> str | None:
    operations = []
    for connector in connectors:
        name = connector.greeting_identity_operation()
        if name is None:
            continue
        operation = gateway.operation(name)
        if (
            operation is None
            or operation.package != connector.package
            or operation.spec.op_class is not OpClass.READ
            or operation.spec.freshness is not Freshness.REALTIME
            or operation.spec.graph_visible
        ):
            log.warning("greeting.identity_provider_invalid", package=connector.package)
            continue
        operations.append(name)
    if len(operations) > 1:
        log.warning("greeting.identity_provider_ambiguous", count=len(operations))
    return operations[0] if len(operations) == 1 else None


class GreetingIdentity(BaseModel):
    model_config = ConfigDict(extra="ignore", hide_input_in_errors=True)

    authenticated: StrictBool
    expires_at: AwareDatetime | None = None
    customer_name: str | None = Field(default=None, repr=False)
    account_kind: str | None = None


class Greetings:
    def __init__(
        self,
        *,
        clock: Clock,
        text: ConversationMessages,
        identity_operation: str | None,
        gateway: ToolGateway,
        tracer: Tracer | None = None,
    ) -> None:
        self._tracer: Tracer = tracer if tracer is not None else NoOpTracer()
        self._clock = clock
        self._text = text
        self._identity_operation = identity_operation
        self._gateway = gateway
        self._first: ContextVar[tuple[ConversationId, GreetingIdentity | None] | None] = ContextVar(
            "first_reply_greeting", default=None
        )

    async def opening_text(self, conversation_id: ConversationId, contact: ContactInfo) -> str:
        return self._render(await self._read(conversation_id, contact))

    @asynccontextmanager
    async def first_reply(
        self, conversation_id: ConversationId, contact: ContactInfo, *, due: bool
    ) -> AsyncIterator[None]:
        candidate = (conversation_id, await self._read(conversation_id, contact)) if due else None
        token = self._first.set(candidate)
        try:
            yield
        finally:
            self._first.reset(token)

    def prefix_for(self, conversation_id: ConversationId) -> str | None:
        candidate = self._first.get()
        if candidate is None or candidate[0] != conversation_id:
            return None
        return self._render(candidate[1])

    def _render(self, identity: GreetingIdentity | None) -> str:
        if identity is not None:
            if identity.account_kind == "BUSINESS":
                return self._text.greeting_business
            if (
                identity.authenticated
                and identity.expires_at is not None
                and self._clock.now() < identity.expires_at
                and (name := (identity.customer_name or "").strip())
            ):
                return self._text.greeting_named.replace("{name}", name)
        return self._text.greeting

    async def _read(
        self, conversation_id: ConversationId, contact: ContactInfo
    ) -> GreetingIdentity | None:
        operation = self._identity_operation
        if operation is None:
            return None
        timeout_s = (
            WHATSAPP_IDENTITY_TIMEOUT_S
            if contact.routing_channel() is ContactChannel.WHATSAPP
            else IDENTITY_TIMEOUT_S
        )
        spec = SpanSpec(
            kind=SpanKind.TOOL,
            name=operation,
            metadata={"mode": "read", "purpose": "greeting_identity"},
        )
        with self._tracer.span(spec) as span:
            return await self._call(operation, conversation_id, contact, timeout_s, span)

    async def _call(
        self,
        operation: str,
        conversation_id: ConversationId,
        contact: ContactInfo,
        timeout_s: float,
        span: SpanHandle,
    ) -> GreetingIdentity | None:
        """The identity, or None when the read failed, timed out or answered something else:
        the plain welcome is used then. The span says which (a category, never the answer)."""
        try:
            async with asyncio.timeout(timeout_s):
                outcome = await self._gateway.call(
                    operation,
                    {"conversation_id": str(conversation_id)},
                    CallScope(
                        conversation_id=conversation_id,
                        contact=contact,
                        caller_address=contact.verified_address,
                        deadline=self._clock.now() + timedelta(seconds=timeout_s),
                    ),
                )
            if isinstance(outcome, Success):
                identity = GreetingIdentity.model_validate(outcome.data)
                span.update(metadata={"authenticated": identity.authenticated})
                return identity
            span.update(error=outcome.category.value)
        except ValidationError:
            log.warning("greeting.identity_invalid")
            span.update(error="IDENTITY_INVALID")
        except Exception as error:
            log.warning("greeting.identity_unavailable", error=type(error).__name__)
            span.update(error=type(error).__name__)
        return None
