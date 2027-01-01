"""Read evidence on `tool_call` rows, `ScopedTools`, and correlation registration
with the event listener."""

from dataclasses import dataclass, field
from datetime import timedelta

import pytest

from engine.domain.clock import FrozenClock
from engine.domain.correlation import Correlation
from engine.domain.ids import UuidV7Generator
from engine.domain.tool_call import ToolCallStatus, ToolOpClass
from engine.domain.traversal import TraversalId
from engine.persistence.ports.uow import UnitOfWork
from engine.tools.correlation import CorrelationRegistrar
from engine.tools.errors import ToolError, ToolErrorCategory
from engine.tools.redaction import REDACTED, PiiRedactor, pii_fields
from engine.tools.results import ActStatus, CallScope, Failure, Success
from engine.tools.scoped import ScopedTools
from tests.persistence.contracts.builders import seed_traversal
from tests.tools.toy import item
from tests.tools.writes import NoteRequest, Writes, build_writes


@pytest.fixture
async def w(frozen_clock: FrozenClock, seeded_ids: UuidV7Generator) -> Writes:
    return await build_writes(frozen_clock, seeded_ids)


def scoped(w: Writes, ids: UuidV7Generator, *tools: str) -> ScopedTools:
    return ScopedTools(
        w.gateway,
        tools=frozenset(tools),
        scope=CallScope(traversal_id=w.traversal_id, node_id="fetch", visit_seq=2),
        ids=ids,
        act=w.act,
    )


async def test_a_read_leaves_one_settled_row_its_result_cites(
    w: Writes, seeded_ids: UuidV7Generator
) -> None:
    w.toy.will("items.get", item())
    result = await scoped(w, seeded_ids, "items.get").call("items.get", {"item_id": "i-1"})
    assert isinstance(result, Success)
    (row,) = await w.rows()
    assert row.tool_call_id == result.tool_call_id
    assert (row.op_class, row.status, row.idempotency_key) == (
        ToolOpClass.READ,
        ToolCallStatus.CONFIRMED,
        None,
    )
    assert (row.node_id, row.visit_seq, row.operation) == ("fetch", 2, "items.get")
    assert row.request == {"item_id": "i-1"}
    assert row.response == {"raw": True}


async def test_a_failed_read_is_recorded_as_failed(w: Writes, seeded_ids: UuidV7Generator) -> None:
    w.toy.will("items.get", ToolError(ToolErrorCategory.NOT_FOUND, business_reason="NOT_FOUND"))
    result = await scoped(w, seeded_ids, "items.get").call("items.get", {"item_id": "x"})
    assert isinstance(result, Failure)
    assert result.tool_call_id is not None
    (row,) = await w.rows()
    assert row.status is ToolCallStatus.FAILED
    assert row.error_category == "NOT_FOUND"
    assert row.business_reason == "NOT_FOUND"


async def test_calls_outside_a_visit_leave_no_row(w: Writes) -> None:
    w.toy.will("items.get", item())
    result = await w.gateway.call("items.get", {"item_id": "i-1"}, CallScope())
    assert isinstance(result, Success)
    assert result.tool_call_id is None
    assert await w.rows() == []


async def test_undeclared_tools_are_refused_for_reads_and_writes(
    w: Writes, seeded_ids: UuidV7Generator
) -> None:
    tools = scoped(w, seeded_ids, "items.list")
    read = await tools.call("items.get", {"item_id": "i-1"})
    write = await tools.act("items.create", {"item_id": "i", "quantity": 1}, idempotency_key="k")
    assert isinstance(read, Failure)
    assert read.category is ToolErrorCategory.NOT_READY
    assert write.status is ActStatus.FAILED
    assert write.category is ToolErrorCategory.NOT_READY
    assert w.toy.calls == []


async def test_writes_need_the_act_protocol(w: Writes) -> None:
    tools = ScopedTools(
        w.gateway, tools=frozenset({"items.create"}), scope=CallScope(traversal_id=w.traversal_id)
    )
    outcome = await tools.act("items.create", {"item_id": "i", "quantity": 1}, idempotency_key="k")
    assert outcome.status is ActStatus.FAILED
    assert w.toy.calls == []


def test_pii_fields_are_collected_from_nested_models() -> None:
    assert pii_fields(NoteRequest) == {"note"}
    assert pii_fields(list[NoteRequest] | None) == {"note"}
    redactor = PiiRedactor({"note"})
    assert redactor.redact({"a": [{"note": "x", "b": 1}], "note": None}) == {
        "a": [{"note": REDACTED, "b": 1}],
        "note": None,
    }


@dataclass
class RecordingListener:
    registered: list[Correlation] = field(default_factory=list)

    async def on_registered(self, uow: UnitOfWork, correlation: Correlation) -> None:
        self.registered.append(correlation)


async def test_correlation_registers_once_and_calls_the_listener_once(
    w: Writes, frozen_clock: FrozenClock
) -> None:
    listener = RecordingListener()
    registrar = CorrelationRegistrar(
        w.uow, clock=frozen_clock, tenant_id="default", ttl=timedelta(days=7), listener=listener
    )
    first = await registrar.register(
        source="provider", key="R-1", traversal_id=w.traversal_id, node_id="create"
    )
    again = await registrar.register(
        source="provider", key="R-1", traversal_id=w.traversal_id, node_id="create"
    )
    assert (first.created, again.created, again.conflict) == (True, False, False)
    (registered,) = listener.registered
    assert registered.expires_at == frozen_clock.now() + timedelta(days=7)
    async with w.uow() as uow:
        other = await seed_traversal(uow)
        await uow.commit()
    clash = await registrar.register(
        source="provider", key="R-1", traversal_id=TraversalId(other.id), node_id="create"
    )
    assert clash.conflict
    assert not clash.created
    async with w.uow() as uow:
        found = await uow.correlations.lookup("default", "provider", "R-1", now=frozen_clock.now())
    assert found is not None
    assert found.traversal_id == w.traversal_id
