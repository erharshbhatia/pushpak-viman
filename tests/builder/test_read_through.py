"""Read-through on a registry miss.

Two processes share one database; one has not reloaded since a version was stored. A
traversal started on the fresh one and woken on the lagging one must not fail: the lagging
runtime refreshes its graphs once and carries on. Without a refresher the wake stops before
any visit with a retryable `GraphsNotLoaded`, and the traversal is left as it was.
"""

from pathlib import Path

import pytest

from engine.application.builder.validation import CandidateValidator
from engine.bootstrap import Container, build_runtime
from engine.domain.traversal import TraversalId, TraversalStatus
from engine.domain.turn import Turn, TurnId
from engine.graph.linter.context import ValidationEnv
from engine.graph.registry import GraphRegistry
from engine.graph.tools import TargetEnvironment
from engine.runtime.port import GraphsNotLoaded, Started, StartRequest, TraversalBusy
from tests.builder.conftest import import_dir, loader_for, open_case, renamed, toy_document


async def _started_on_a_fresh_process(
    container: Container, toy_dir: Path, env: ValidationEnv
) -> TraversalId:
    await import_dir(container, toy_dir, env)
    fresh = loader_for(container)
    await fresh.load()
    runtime = build_runtime(container, fresh.registry, owner="fresh").runtime
    started = await runtime.start_traversal(
        StartRequest(graph="toy_survey@1", case_id=await open_case(container))
    )
    assert isinstance(started, Started)
    return started.traversal_id


def _turn(container: Container, text: str) -> Turn:
    return Turn(id=TurnId(container.ids.new()), text=text)


async def test_a_lagging_process_reads_through_and_enters_the_subgraph(
    container: Container, toy_dir: Path, env: ValidationEnv
) -> None:
    lagging = loader_for(container, GraphRegistry())  # loaded nothing: it lags
    traversal_id = await _started_on_a_fresh_process(container, toy_dir, env)
    runtime = build_runtime(
        container, lagging.registry, owner="lagging", graph_refresher=lagging
    ).runtime

    await runtime.deliver_turn(traversal_id, _turn(container, "Alice"))
    await runtime.deliver_turn(traversal_id, _turn(container, "yes"))

    async with container.uow_factory() as uow:
        traversal = await uow.traversals.get(traversal_id)
    assert traversal is not None
    assert traversal.status is TraversalStatus.AWAITING_INPUT
    assert [(f.graph_id, f.cursor) for f in traversal.frames] == [
        ("toy_survey", "rate"),
        ("toy_rating", "ask_rating"),
    ]


async def test_a_lagging_start_reads_through(
    container: Container, toy_dir: Path, env: ValidationEnv
) -> None:
    await import_dir(container, toy_dir, env)
    lagging = loader_for(container, GraphRegistry())
    runtime = build_runtime(
        container, lagging.registry, owner="lagging", graph_refresher=lagging
    ).runtime

    started = await runtime.start_traversal(
        StartRequest(graph="toy_survey@1", case_id=await open_case(container))
    )

    assert isinstance(started, Started)


async def test_without_a_refresher_the_wake_stops_retryably_and_changes_nothing(
    container: Container, toy_dir: Path, env: ValidationEnv
) -> None:
    traversal_id = await _started_on_a_fresh_process(container, toy_dir, env)
    async with container.uow_factory() as uow:
        before = await uow.traversals.get(traversal_id)
    runtime = build_runtime(container, GraphRegistry(), owner="lagging").runtime

    with pytest.raises(GraphsNotLoaded) as raised:
        await runtime.deliver_turn(traversal_id, _turn(container, "Alice"))

    assert isinstance(raised.value, TraversalBusy)  # the dispatch policy re-asks, then retries
    async with container.uow_factory() as uow:
        after = await uow.traversals.get(traversal_id)
    assert before is not None
    assert after is not None
    assert after.status is TraversalStatus.AWAITING_INPUT
    assert after.last_visit_seq == before.last_visit_seq
    assert after.lease_owner is None  # released: the next turn can take it


async def test_the_candidate_validator_reads_through_before_resolving_a_subgraph(
    container: Container, toy_dir: Path, env: ValidationEnv
) -> None:
    """T4 review 5: a subgraph another process stored a moment ago is not reported unknown
    (V012) by a validator whose registry lags."""
    await import_dir(container, toy_dir, env)
    lagging = loader_for(container, GraphRegistry())
    document = toy_document("toy_survey@1")
    renamed(document, "caller")
    document["intents"] = [{"id": "caller", "description": "c", "examples": {"en": ["c"]}}]
    stale = CandidateValidator(registry=lagging.registry, env=env, tenant_id="default")
    fresh = CandidateValidator(
        registry=lagging.registry, env=env, tenant_id="default", refresher=lagging
    )

    async with container.uow_factory() as uow:
        unknown = await stale.validate(uow, document, target=TargetEnvironment.LOCAL)
        resolved = await fresh.validate(uow, document, target=TargetEnvironment.LOCAL)

    assert "V012" in {d.code for d in unknown.errors}
    assert resolved.is_valid, [d.render() for d in resolved.errors]
