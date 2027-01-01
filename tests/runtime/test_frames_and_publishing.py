"""Frame helpers (writes into `ctx`) and graph publishing (immutable versions)."""

from datetime import UTC, datetime

import pytest

from engine.domain.facts import Fact, FactSource, Provenance
from engine.graph.registry import GraphVersionConflict
from engine.runtime.durable.starting import publish_graph_tree
from engine.runtime.frames import apply_writes
from engine.runtime.graphs import published_graph
from tests.graph_fixtures import load_registry
from tests.runtime.conftest import HarnessFactory
from tests.runtime.harness import TOY

AT = datetime(2026, 9, 27, 9, 30, tzinfo=UTC)


def fact(value: object, source: FactSource = FactSource.COMPUTED) -> Fact:
    return Fact(value, Provenance(source=source, observed_at=AT))  # type: ignore[arg-type]


def test_writes_replace_slots_set_nested_fields_and_clear() -> None:
    ctx = {"a": fact({"x": 1, "y": {"z": 2}}), "b": fact(3)}
    updated = apply_writes(
        ctx,
        {"ctx.a.y.z": fact(9, FactSource.ENTERPRISE), "ctx.b": None, "ctx.c": fact("new")},
    )
    assert updated["a"].value == {"x": 1, "y": {"z": 9}}
    assert updated["a"].provenance.source is FactSource.ENTERPRISE
    assert "b" not in updated
    assert updated["c"].value == "new"
    assert ctx["a"].value == {"x": 1, "y": {"z": 2}}
    cleared = apply_writes(updated, {"ctx.a.x": None, "ctx.missing.q": None})
    assert cleared["a"].value == {"y": {"z": 9}}


def test_the_published_spec_checksum_is_stable() -> None:
    graph = load_registry(TOY).require("toy_survey@1")
    first = published_graph(graph, tenant_id="t", now=AT, published_by="me")
    second = published_graph(graph, tenant_id="t", now=AT, published_by="someone else")
    assert first.checksum == second.checksum
    assert first.spec["entry"] == "greet"


async def test_publishing_different_content_under_a_published_version_is_refused(
    make_harness: HarnessFactory,
) -> None:
    async with make_harness() as h:
        await h.start()
        graphs = h.bundle.graphs
        root = graphs.require("toy_survey@1")
        changed = type(root)(
            ref=root.ref,
            spec=root.spec.model_copy(update={"params": {"cooldown": "99s"}}),
            nodes=root.nodes,
        )
        async with h.container.uow_factory() as uow:
            with pytest.raises(GraphVersionConflict):
                await publish_graph_tree(
                    uow, graphs, changed, tenant_id="default", now=AT, published_by="x"
                )
