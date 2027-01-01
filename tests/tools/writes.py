"""Test support for the ACT protocol, evidence, and executors over the toy connector: write
operations of every class, memory storage with a seeded traversal, and a provider call that
takes effect and then kills the process before the outcome is recorded (`CrashAfter`)."""

from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict, Field

from engine.domain.clock import FrozenClock
from engine.domain.ids import IdGenerator
from engine.domain.tool_call import ToolCallRecord
from engine.domain.traversal import TraversalId
from engine.graph.tools import OpClass, TargetEnvironment
from engine.persistence.memory.store import MemoryStore
from engine.persistence.memory.uow import MemoryUnitOfWork
from engine.persistence.ports.uow import UnitOfWork
from engine.tools.act_protocol import ActProtocol
from engine.tools.evidence_store import ToolCallEvidenceSink
from engine.tools.gateway import ToolGateway
from engine.tools.redaction import PiiRedactor
from engine.tools.results import CallScope
from engine.tools.sdk import PII, OperationContext, OperationOutcome, operation
from tests.persistence.contracts.builders import seed_traversal
from tests.tools.toy import CrashAfter, SimulatedCrash, Slow, ToyConnector

TENANT = "default"


class NoteRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    item_id: str
    note: str = Field(json_schema_extra=PII)


class WriteToy(ToyConnector):
    """The toy connector plus an idempotent write (no reconcile) and an unsafe write."""

    @operation(
        "items.reserve", op_class=OpClass.WRITE_IDEMPOTENT, request=NoteRequest, response=None
    )
    async def reserve(self, request: NoteRequest, context: OperationContext) -> OperationOutcome:
        return await self._next("items.reserve", request, context)

    @operation(
        "items.notify",
        op_class=OpClass.WRITE_UNSAFE,
        request=NoteRequest,
        response=None,
        timeout_s=0.2,
    )
    async def notify(self, request: NoteRequest, context: OperationContext) -> OperationOutcome:
        return await self._next("items.notify", request, context)


@dataclass
class Writes:
    toy: WriteToy
    gateway: ToolGateway
    act: ActProtocol
    store: MemoryStore
    traversal_id: TraversalId

    def uow(self) -> UnitOfWork:
        return MemoryUnitOfWork(self.store)

    def scope(self, key: str, *, node_id: str = "write") -> CallScope:
        return CallScope(
            traversal_id=self.traversal_id, node_id=node_id, visit_seq=3, idempotency_key=key
        )

    async def rows(self) -> list[ToolCallRecord]:
        async with self.uow() as uow:
            page = await uow.tool_calls.list_for_traversal(self.traversal_id, limit=100)
        return list(page.items)


async def build_writes(clock: FrozenClock, ids: IdGenerator) -> Writes:
    store = MemoryStore()
    async with MemoryUnitOfWork(store) as uow:
        traversal = await seed_traversal(uow)
        await uow.commit()
    toy = WriteToy()
    redactor = PiiRedactor.for_operations(WriteToy.operation_specs())

    def factory() -> UnitOfWork:
        return MemoryUnitOfWork(store)

    sink = ToolCallEvidenceSink(factory, ids=ids, tenant_id=TENANT, redactor=redactor)
    gateway = ToolGateway([toy], clock=clock, target=TargetEnvironment.LOCAL, evidence=sink)
    act = ActProtocol(gateway, factory, clock=clock, ids=ids, tenant_id=TENANT, redactor=redactor)
    return Writes(toy=toy, gateway=gateway, act=act, store=store, traversal_id=traversal.id)


__all__ = [
    "CrashAfter",
    "NoteRequest",
    "SimulatedCrash",
    "Slow",
    "WriteToy",
    "Writes",
    "build_writes",
]
