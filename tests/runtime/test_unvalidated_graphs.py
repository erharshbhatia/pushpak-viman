"""A graph that loaded despite lint errors stops cleanly at the broken node.

Stored versions always validated; only a draft run in a preview can carry these errors. Each
case used to raise inside the wake (a `KeyError` that left the traversal leased and retried
forever); now the traversal ends `FAILED` with a plain reason at the node where it broke.
"""

from collections.abc import AsyncIterator, Callable
from dataclasses import replace
from datetime import timedelta
from typing import Any

import pytest

from engine.bootstrap import (
    Container,
    RuntimeBundle,
    build_container,
    build_graph_validation_env,
    build_runtime,
)
from engine.domain.clock import FrozenClock
from engine.domain.ids import IdGenerator
from engine.domain.outcome import Completed
from engine.domain.traversal import TraversalStatus
from engine.domain.visit import VisitStatus
from engine.graph.positions import SourceMap
from engine.graph.registry import GraphRegistry
from engine.graph.spec.graph import parse_graph_spec
from engine.graph.validation import validate_spec
from engine.observability.tracing import SpanKind
from engine.runtime.graphs import spec_document
from engine.runtime.port import Started, StartRequest
from tests.builder.conftest import open_case
from tests.graph_fixtures import load_registry
from tests.runtime.harness import TOY, RecordingListener, runtime_settings
from tests.runtime.test_tracing_spans import RecordingTracer

BROKEN = "toy_survey@2"


def _variant(registry: GraphRegistry, change: Callable[[dict[str, Any]], None]) -> None:
    """Register `toy_survey@2`: version 1 changed by `change`, compiled without lint (as a
    preview world's tolerant loader registers a draft that has lint errors)."""
    document: dict[str, Any] = dict(spec_document(registry.require("toy_survey@1").spec))
    document["graph"] = {**document["graph"], "version": 2}
    change(document)
    parsed = parse_graph_spec(document, SourceMap.empty("broken"))
    assert not isinstance(parsed, list), parsed
    compiled, diagnostics = validate_spec(parsed, build_graph_validation_env())
    assert not compiled.issues
    assert any(d.is_error for d in diagnostics), "the variant must fail validation"
    registry.register(compiled)


@pytest.fixture
async def world(
    frozen_clock: FrozenClock, seeded_ids: IdGenerator
) -> AsyncIterator[tuple[Container, GraphRegistry]]:
    container = build_container(
        runtime_settings(),
        clock=frozen_clock,
        ids=seeded_ids,
        persistence="memory",
        configure_logs=False,
    )
    try:
        yield container, load_registry(TOY)
    finally:
        await container.aclose()


def _bundle(container: Container, registry: GraphRegistry) -> RuntimeBundle:
    return build_runtime(container, registry, listener=RecordingListener(), owner="w")


async def _start(container: Container, bundle: RuntimeBundle) -> Started:
    started = await bundle.runtime.start_traversal(
        StartRequest(graph=BROKEN, case_id=await open_case(container))
    )
    assert isinstance(started, Started), started
    return started


async def _failed_visit(container: Container, started: Started) -> tuple[str, str]:
    async with container.uow_factory() as uow:
        traversal = await uow.traversals.get(started.traversal_id)
        visits = await uow.node_visits.list_for_traversal(started.traversal_id, limit=100)
    assert traversal is not None
    assert traversal.status is TraversalStatus.FAILED
    last = visits.items[-1]
    assert last.status is VisitStatus.FAILED
    reason = last.result.get("reason")
    assert isinstance(reason, str)
    return last.node_id, reason


async def test_an_edge_to_a_missing_node_stops_at_its_source(
    world: tuple[Container, GraphRegistry],
) -> None:
    container, registry = world

    def dangle(document: dict[str, Any]) -> None:
        document["nodes"]["greet"]["edges"]["next"] = "nowhere"

    _variant(registry, dangle)
    started = await _start(container, _bundle(container, registry))

    assert isinstance(started.outcome, Completed)
    assert started.outcome.status == "FAILED"
    assert await _failed_visit(container, started) == (
        "greet",
        "edge 'next' of node 'greet' points to missing node 'nowhere'",
    )


async def test_an_expiry_target_that_is_missing_stops_at_the_question(
    world: tuple[Container, GraphRegistry],
) -> None:
    container, registry = world

    def expire_nowhere(document: dict[str, Any]) -> None:
        document["defaults"]["on_prompt_expired"] = "nowhere"

    _variant(registry, expire_nowhere)
    bundle = _bundle(container, registry)
    started = await _start(container, bundle)
    clock = container.clock
    assert isinstance(clock, FrozenClock)

    clock.advance(timedelta(hours=25))
    await bundle.sweepers.run_once()

    assert await _failed_visit(container, started) == (
        "ask_name",
        "defaults.on_prompt_expired names missing node 'nowhere'",
    )


async def test_a_decide_naming_a_missing_policy_stops_there(
    world: tuple[Container, GraphRegistry],
) -> None:
    container, registry = world

    def no_policy(document: dict[str, Any]) -> None:
        nodes = document["nodes"]
        nodes["greet"]["edges"]["next"] = "judge"
        nodes["judge"]["policy"] = "missing"

    _variant(registry, no_policy)
    started = await _start(container, _bundle(container, registry))

    assert await _failed_visit(container, started) == (
        "judge",
        "DECIDE node 'judge' names missing policy 'missing'",
    )


async def test_a_failed_visit_is_flagged_as_an_error_on_its_span(
    frozen_clock: FrozenClock, seeded_ids: IdGenerator
) -> None:
    """A failed visit returns a checkpoint instead of raising, so the walker flags the span."""
    tracer = RecordingTracer()
    container = build_container(
        runtime_settings(),
        clock=frozen_clock,
        ids=seeded_ids,
        persistence="memory",
        configure_logs=False,
    )
    container = replace(container, tracer=tracer)
    try:
        registry = load_registry(TOY)

        def dangle(document: dict[str, Any]) -> None:
            document["nodes"]["greet"]["edges"]["next"] = "nowhere"

        _variant(registry, dangle)
        await _start(container, _bundle(container, registry))
    finally:
        await container.aclose()

    updates = [visit.handle.updates[-1] for visit in tracer.of(SpanKind.VISIT)]
    assert [update["error"] for update in updates][-1] == "VISIT_FAILED"
    assert "missing node 'nowhere'" in str(updates[-1]["error_detail"])
    assert all(update["error"] is None for update in updates[:-1])
