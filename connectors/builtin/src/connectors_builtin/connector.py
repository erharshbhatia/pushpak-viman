"""`BuiltinConnector`: the engine-hosted tools every graph may use (package `engine`,
graph-format §6.6). Bootstrap always adds it to the tool gateway (factory `from_deps`); its
operations match `engine.graph.tools.builtin_tools()`, which the validator reads, and take
their builder labels from there."""

from typing import ClassVar, TypedDict

from connectors_builtin.contact import Contacts
from connectors_builtin.counter import Counters
from connectors_builtin.models import (
    CounterIncrement,
    CounterSubject,
    CounterView,
    LinkCustomer,
    SetPhone,
)
from engine.channels.port import ContactPhonePublisher
from engine.domain.clock import Clock
from engine.graph.tools import BUILTIN_PACKAGE, OpClass, builtin_tools
from engine.persistence.ports.uow import UnitOfWorkFactory
from engine.tools.catalog import ConnectorDeps
from engine.tools.sdk import Connector, OperationContext, OperationOutcome, operation

_TIMEOUT_S = 5.0


class _Shown(TypedDict):
    title: str | None
    description: str | None
    group: str | None
    identity_inputs: tuple[str, ...]


def _shown(name: str) -> _Shown:
    """The builder labels of a built-in tool, as `builtin_tools()` declares them."""
    signature = next(s for s in builtin_tools() if s.name == name)
    return _Shown(
        title=signature.title,
        description=signature.description,
        group=signature.group,
        identity_inputs=signature.identity_inputs,
    )


class BuiltinConnector(Connector):
    package: ClassVar[str] = BUILTIN_PACKAGE

    def __init__(
        self,
        uow_factory: UnitOfWorkFactory,
        *,
        clock: Clock,
        tenant_id: str,
        phone_publisher: ContactPhonePublisher | None = None,
    ) -> None:
        self._counters = Counters(uow_factory, clock=clock, tenant_id=tenant_id)
        self._contacts = Contacts(
            uow_factory, clock=clock, tenant_id=tenant_id, phone_publisher=phone_publisher
        )

    @operation(
        "engine.counter.get",
        op_class=OpClass.READ,
        request=CounterSubject,
        response=CounterView,
        timeout_s=_TIMEOUT_S,
        **_shown("engine.counter.get"),
    )
    async def counter_get(
        self, request: CounterSubject, context: OperationContext
    ) -> OperationOutcome:
        return await self._counters.get(request)

    @operation(
        "engine.counter.increment",
        op_class=OpClass.WRITE_IDEMPOTENT,
        request=CounterIncrement,
        response=CounterView,
        timeout_s=_TIMEOUT_S,
        **_shown("engine.counter.increment"),
    )
    async def counter_increment(
        self, request: CounterIncrement, context: OperationContext
    ) -> OperationOutcome:
        return await self._counters.increment(request)

    @operation(
        "engine.counter.reset",
        op_class=OpClass.WRITE_IDEMPOTENT,
        request=CounterSubject,
        response=CounterView,
        timeout_s=_TIMEOUT_S,
        **_shown("engine.counter.reset"),
    )
    async def counter_reset(
        self, request: CounterSubject, context: OperationContext
    ) -> OperationOutcome:
        return await self._counters.reset(request)

    @operation(
        "engine.contact.link_customer",
        op_class=OpClass.WRITE_IDEMPOTENT,
        request=LinkCustomer,
        response=None,
        timeout_s=_TIMEOUT_S,
        per_visit_key=True,
        **_shown("engine.contact.link_customer"),
    )
    async def contact_link_customer(
        self, request: LinkCustomer, context: OperationContext
    ) -> OperationOutcome:
        return await self._contacts.link_customer(request, context)

    @operation(
        "engine.contact.set_phone",
        op_class=OpClass.WRITE_IDEMPOTENT,
        request=SetPhone,
        response=None,
        timeout_s=_TIMEOUT_S,
        **_shown("engine.contact.set_phone"),
    )
    async def contact_set_phone(
        self, request: SetPhone, context: OperationContext
    ) -> OperationOutcome:
        return await self._contacts.set_phone(request, context)


def from_deps(deps: ConnectorDeps) -> BuiltinConnector:
    """Connector factory (bootstrap always includes it); needs the container's unit of work."""
    if deps.uow_factory is None:
        raise ValueError("the built-in connector needs a unit-of-work factory")
    return BuiltinConnector(
        deps.uow_factory,
        clock=deps.clock,
        tenant_id=deps.tenant_id,
        phone_publisher=deps.contact_phone,
    )
