"""Adapt a configured READ operation to the generic customer-context port."""

from datetime import datetime, timedelta
from time import monotonic

from pydantic import BaseModel, ConfigDict, Field, JsonValue, ValidationError

from engine.domain.clock import Clock
from engine.domain.conversation import ContactInfo, ConversationId
from engine.domain.customer_context import CustomerContext, CustomerContextStatus, CustomerRef
from engine.graph.tools import OpClass
from engine.observability.logging import get_logger
from engine.observability.tracing import SpanKind, SpanSpec, Tracer
from engine.tools.gateway import ToolGateway
from engine.tools.prefetch import PrefetchSnapshots
from engine.tools.results import CallScope, Success

log = get_logger(__name__)


class CustomerContextReply(BaseModel):
    model_config = ConfigDict(extra="ignore", hide_input_in_errors=True)

    customer_refs: tuple[CustomerRef, ...]
    skipped_types: int = Field(default=0, ge=0)
    expires_at: datetime | None = None
    snapshot_sections: dict[str, JsonValue] | None = Field(default=None, repr=False)


class OperationCustomerContext:
    def __init__(
        self,
        name: str,
        gateway: ToolGateway,
        clock: Clock,
        tracer: Tracer,
        *,
        snapshots: PrefetchSnapshots | None = None,
        max_age_s: float = 3600,
    ) -> None:
        operation = gateway.operation(name)
        if operation is None or operation.spec.op_class is not OpClass.READ:
            raise ValueError(f"customer context operation {name!r} must be a registered READ")
        response = operation.spec.response
        if not (
            isinstance(response, type)
            and issubclass(response, BaseModel)
            and "customer_refs" in response.model_fields
        ):
            raise ValueError(f"customer context operation {name!r} must return customer_refs")
        self._name = name
        self._gateway = gateway
        self._clock = clock
        self._tracer = tracer
        self._snapshots = snapshots
        self._publishes_snapshot = "snapshot_sections" in response.model_fields
        request = operation.spec.request
        self._accepts_mobile = (
            isinstance(request, type)
            and issubclass(request, BaseModel)
            and "mobile" in request.model_fields
        )
        self._package = operation.package
        self._max_age = timedelta(seconds=max_age_s)

    async def fetch(
        self, contact: ContactInfo, *, conversation_id: ConversationId, deadline: datetime
    ) -> CustomerContext:
        started = monotonic()
        attributes = {"conversation_id": str(conversation_id)}
        with self._tracer.span(
            SpanSpec(kind=SpanKind.TOOL, name="customer_context", metadata=attributes)
        ) as span:
            reply = await self._read(contact, conversation_id, deadline)
            fetched_at = self._clock.now()
            if reply is not None and self._publishes_snapshot and self._snapshots is not None:
                try:
                    max_age = self._max_age
                    if reply.expires_at is not None:
                        max_age = min(max_age, reply.expires_at - fetched_at)
                    await self._snapshots.publish(
                        conversation_id,
                        self._package,
                        reply.snapshot_sections or {},
                        fetched_at=fetched_at,
                        max_age=max_age,
                    )
                except Exception as error:
                    log.warning("customer_context.snapshot_failed", error=type(error).__name__)
            refs = tuple(dict.fromkeys(reply.customer_refs)) if reply is not None else ()
            if reply is None:
                status = CustomerContextStatus.UNAVAILABLE
            elif refs:
                status = CustomerContextStatus.FOUND
            else:
                status = CustomerContextStatus.NONE
            metrics = {
                **attributes,
                "status": status.value,
                "ref_count": len(refs),
                "skipped_types": reply.skipped_types if reply is not None else 0,
                "latency_ms": round((monotonic() - started) * 1000),
            }
            span.update(metadata=metrics)
            log.info("customer_context.fetched", **metrics)
        return CustomerContext(
            status=status,
            customer_refs=refs,
            fetched_at=fetched_at,
            expires_at=reply.expires_at if reply is not None else None,
        )

    async def _read(
        self, contact: ContactInfo, conversation_id: ConversationId, deadline: datetime
    ) -> CustomerContextReply | None:
        try:
            channel = contact.routing_channel()
            arguments: dict[str, JsonValue] = {
                "channel": channel.value if channel is not None else contact.channel.upper(),
                "user_key": contact.user_key,
                "conversation_id": str(conversation_id),
            }
            if self._accepts_mobile and contact.phone is not None:
                arguments["mobile"] = contact.phone
            outcome = await self._gateway.call(
                self._name,
                arguments,
                CallScope(deadline=deadline, conversation_id=conversation_id),
            )
            if isinstance(outcome, Success):
                return CustomerContextReply.model_validate(outcome.data)
        except ValidationError:
            pass
        except Exception as error:
            log.warning("customer_context.operation_failed", error=type(error).__name__)
        return None
