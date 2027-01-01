"""Repository-backed model-call audit: mapping, own unit of work, faults."""

from uuid import UUID

from engine.bootstrap import build_container, node_model_scope
from engine.domain.clock import FrozenClock
from engine.domain.ids import UuidV7Generator
from engine.domain.model_call import ModelPurpose
from engine.domain.traversal import TraversalId
from engine.models.audit import ModelCallRecord
from engine.models.audit_store import RepositoryModelCallRecorder, to_model_call
from engine.models.node_scope import VisitModels
from engine.models.port import ModelCallScope, Usage
from engine.models.tiers import Tier
from engine.persistence.memory.store import MemoryStore
from engine.persistence.memory.uow import MemoryUnitOfWork
from engine.persistence.ports.uow import UnitOfWork
from engine.runtime.services import VisitScope
from tests.conftest import make_settings
from tests.nodes.support import ROOT_HEADER, compile_graph

TRAVERSAL = TraversalId(UUID("0192f000-0000-7000-8000-0000000000aa"))


def record(**usage: int) -> ModelCallRecord:
    return ModelCallRecord(
        scope=ModelCallScope(
            tenant_id="t1",
            purpose=ModelPurpose.EXTRACT,
            prompt_ref="g@1:read",
            traversal_id=TRAVERSAL,
            visit_seq=4,
        ),
        tier=Tier.UNDERSTANDING,
        model_id="gemini-test-flash",
        usage=Usage(**usage),
        latency_ms=321,
        stop_reason="STOP",
        request={"prompt_ref": "g@1:read", "parts": [{"kind": "text", "chars": 12}]},
        response={"output_fields": ["confidence"], "attempts": 1},
    )


def test_usage_maps_to_the_audit_token_columns(
    frozen_clock: FrozenClock, seeded_ids: UuidV7Generator
) -> None:
    call = to_model_call(
        record(input_tokens=100, output_tokens=20, cached_tokens=64, thinking_tokens=9),
        ids=seeded_ids,
        clock=frozen_clock,
    )

    assert (call.input_tokens, call.output_tokens) == (100, 20)
    assert call.cache_read_tokens == 64
    assert call.cache_write_tokens == 0  # implicit caching writes nothing explicitly
    assert (call.traversal_id, call.visit_seq) == (TRAVERSAL, 4)
    assert call.purpose is ModelPurpose.EXTRACT
    assert call.tier == "understanding"
    assert call.model == "gemini-test-flash"
    assert call.created_at == frozen_clock.now()


async def test_each_record_is_committed_in_its_own_unit_of_work(
    frozen_clock: FrozenClock, seeded_ids: UuidV7Generator
) -> None:
    store = MemoryStore()
    recorder = RepositoryModelCallRecorder(
        uow_factory=lambda: MemoryUnitOfWork(store), ids=seeded_ids, clock=frozen_clock
    )

    await recorder.record(record(input_tokens=5))
    await recorder.record(record(input_tokens=6))

    async with MemoryUnitOfWork(store) as uow:
        page = await uow.model_calls.list_for_traversal(TRAVERSAL, limit=10)
    assert [call.input_tokens for call in page.items] == [5, 6]


def broken_storage() -> UnitOfWork:
    raise ConnectionError("database unavailable")


async def test_a_storage_fault_is_logged_not_raised(
    frozen_clock: FrozenClock, seeded_ids: UuidV7Generator
) -> None:
    recorder = RepositoryModelCallRecorder(
        uow_factory=broken_storage, ids=seeded_ids, clock=frozen_clock
    )

    await recorder.record(record())  # the model result must still reach the caller


def test_the_container_records_to_model_call_by_default() -> None:
    container = build_container(make_settings(), persistence="memory", configure_logs=False)
    assert isinstance(container.models.recorder, RepositoryModelCallRecorder)


def test_node_model_scope_builds_visit_scoped_access_without_a_key() -> None:
    container = build_container(make_settings(), persistence="memory", configure_logs=False)
    graph = compile_graph(
        ROOT_HEADER + "entry: done\nnodes:\n  done: {type: COMPLETE, outcome: DONE}\n"
    )
    scope = node_model_scope(container)(
        VisitScope(traversal_id=TRAVERSAL, visit_seq=2, graph=graph, node=graph.node("done"))
    )
    assert isinstance(scope, VisitModels)
    assert scope.tiers == {"understanding", "binding", "vision", "reasoning", "speaking"}
