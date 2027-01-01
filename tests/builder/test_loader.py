"""`GraphCatalogLoader` and `GraphReloader`: the database-backed registry."""

import asyncio
import copy
from collections.abc import Callable
from pathlib import Path

from engine.application.builder.lifecycle import Retired
from engine.application.builder.loader import GraphReloader
from engine.bootstrap import Container, build_runtime
from engine.domain.case import Case, CaseId, CaseOwner, CaseStatus
from engine.domain.traversal import TraversalStatus
from engine.domain.turn import Turn, TurnId
from engine.domain.values import JsonValue
from engine.graph.compiled import GraphRef
from engine.graph.linter.context import ValidationEnv
from engine.graph.registry import GraphRegistry
from engine.persistence.memory.graph_notifier import MemoryGraphChangeNotifier
from engine.persistence.ports.uow import UnitOfWork
from engine.routing.catalog import ActiveCatalog
from engine.runtime.graphs import published_graph, spec_checksum
from engine.runtime.port import Started, StartRequest
from tests.builder.conftest import ACTOR, bump_version, import_dir, lifecycle, loader_for, until
from tests.graph_fixtures import load_registry

SURVEY_1 = GraphRef("toy_survey", 1)
SURVEY_2 = GraphRef("toy_survey", 2)
RATING_1 = GraphRef("toy_rating", 1)


async def _store_variant(
    container: Container,
    toy_dir: Path,
    *,
    version: int,
    change: Callable[[dict[str, JsonValue]], None],
) -> None:
    """Store `toy_survey@<version>` whose spec is the valid one changed by `change`, as if a
    past engine had published it (bypassing today's validator)."""
    graph = load_registry(toy_dir).require(SURVEY_1)
    tenant_id = container.settings.runtime.tenant_id
    row = published_graph(graph, tenant_id=tenant_id, now=container.clock.now(), published_by="x")
    spec = copy.deepcopy(dict(row.spec))
    header = spec["graph"]
    assert isinstance(header, dict)
    header["version"] = version
    change(spec)
    stored = type(row)(
        tenant_id=row.tenant_id,
        graph_id=row.graph_id,
        version=version,
        kind=row.kind,
        status=row.status,
        checksum=spec_checksum(spec),
        spec=spec,
        published_at=row.published_at,
        published_by=row.published_by,
    )
    async with container.uow_factory() as uow:
        await uow.graphs.publish(stored)
        await uow.commit()


def _node(spec: dict[str, JsonValue], node_id: str) -> dict[str, JsonValue]:
    nodes = spec["nodes"]
    assert isinstance(nodes, dict)
    node = nodes[node_id]
    assert isinstance(node, dict)
    return node


async def test_preload_registers_every_stored_version_and_the_active_map(
    container: Container, toy_dir: Path, env: ValidationEnv
) -> None:
    await import_dir(container, toy_dir, env)
    loader = loader_for(container)

    report = await loader.load()

    registry = loader.registry
    assert sorted(report.added) == ["toy_rating@1", "toy_survey@1"]
    assert registry.require(SURVEY_1).is_root
    assert registry.require(RATING_1) is not None
    assert registry.active("toy_survey") == SURVEY_1
    assert registry.active("toy_rating") is None
    assert [g.ref for g in registry.active_roots()] == [SURVEY_1]
    assert report.active == ("toy_survey@1",)


async def test_an_empty_database_starts_with_no_graphs(container: Container) -> None:
    loader = loader_for(container)

    report = await loader.load()

    assert report.graphs == 0
    assert report.added == ()
    assert len(loader.registry) == 0
    assert loader.registry.active_roots() == []


async def test_lint_drift_is_registered_because_traversals_may_be_pinned(
    container: Container, toy_dir: Path, env: ValidationEnv
) -> None:
    await import_dir(container, toy_dir, env)

    def dangle(spec: dict[str, JsonValue]) -> None:
        _node(spec, "greet")["edges"] = {"next": "nowhere"}  # V002 under today's linter

    await _store_variant(container, toy_dir, version=2, change=dangle)
    loader = loader_for(container)

    report = await loader.load()

    assert report.lint_drift == ("toy_survey@2",)
    assert loader.registry.get(SURVEY_2) is not None
    assert report.broken == ()


async def test_a_spec_that_does_not_compile_is_left_out_and_reported_once(
    container: Container, toy_dir: Path, env: ValidationEnv
) -> None:
    await import_dir(container, toy_dir, env)

    def bad_expression(spec: dict[str, JsonValue]) -> None:
        _node(spec, "likes_yes")["set"] = {"ctx.likes": "(("}  # V005: does not compile

    await _store_variant(container, toy_dir, version=2, change=bad_expression)
    loader = loader_for(container)

    first = await loader.load()
    second = await loader.load()

    assert first.broken == ("toy_survey@2",)
    assert loader.registry.get(SURVEY_2) is None
    assert loader.registry.get(SURVEY_1) is not None
    assert second.broken == ()
    assert second.added == ()


async def test_a_spec_that_does_not_parse_is_left_out(
    container: Container, toy_dir: Path, env: ValidationEnv
) -> None:
    await import_dir(container, toy_dir, env)

    def unknown_type(spec: dict[str, JsonValue]) -> None:
        _node(spec, "greet")["type"] = "NOT_A_NODE_TYPE"

    await _store_variant(container, toy_dir, version=2, change=unknown_type)
    loader = loader_for(container)

    report = await loader.load()

    assert report.broken == ("toy_survey@2",)
    assert loader.registry.get(SURVEY_2) is None


async def test_reload_compiles_only_new_versions_and_keeps_the_old_objects(
    container: Container, toy_dir: Path, env: ValidationEnv
) -> None:
    await import_dir(container, toy_dir, env)
    loader = loader_for(container)
    await loader.load()
    before = loader.registry.require(SURVEY_1)
    bump_version(toy_dir, "toy_survey", 2, extra="New")
    await import_dir(container, toy_dir, env)

    report = await loader.load()

    assert report.added == ("toy_survey@2",)
    assert loader.registry.require(SURVEY_1) is before
    assert loader.registry.active("toy_survey") == SURVEY_1


async def test_reload_swaps_the_active_map_and_routing_follows_it(
    container: Container, toy_dir: Path, env: ValidationEnv
) -> None:
    """The catalog offers the active version, not the highest one."""
    bump_version(toy_dir, "toy_survey", 2, extra="New")
    await import_dir(container, toy_dir, env)
    loader = loader_for(container)
    await loader.load()
    catalog = ActiveCatalog(loader.registry)
    entry = catalog.current().get("toy_survey")
    assert entry is not None
    assert entry.graph == "toy_survey@1"  # the highest version is @2

    await lifecycle(container).activate(SURVEY_2, actor=ACTOR)
    await loader.load()

    moved = catalog.current().get("toy_survey")
    assert moved is not None
    assert (moved.graph, moved.title) == ("toy_survey@2", "New Two-question survey")
    assert loader.registry.active("toy_survey") == SURVEY_2


async def test_a_retired_version_stays_resolvable(
    container: Container, toy_dir: Path, env: ValidationEnv
) -> None:
    bump_version(toy_dir, "toy_survey", 2, extra="New")
    await import_dir(container, toy_dir, env)
    await lifecycle(container).activate(SURVEY_2, actor=ACTOR)
    await lifecycle(container).retire(SURVEY_1, actor=ACTOR)

    loader = loader_for(container)
    await loader.load()

    assert loader.registry.require(SURVEY_1).version == 1
    assert [g.ref for g in loader.registry.active_roots()] == [SURVEY_2]


async def test_a_traversal_pinned_to_a_retired_version_resumes_after_a_restart(
    container: Container, toy_dir: Path, env: ValidationEnv
) -> None:
    """A retired version is still loaded, so its traversals
    finish on it, while new traversals start on the active version."""
    bump_version(toy_dir, "toy_survey", 2, extra="New")
    await import_dir(container, toy_dir, env)
    before_restart = loader_for(container)
    await before_restart.load()
    runtime = build_runtime(container, before_restart.registry, owner="worker-a").runtime
    started = await runtime.start_traversal(
        StartRequest(graph="toy_survey@1", case_id=await _open_case(container))
    )
    assert isinstance(started, Started)
    await lifecycle(container).activate(SURVEY_2, actor=ACTOR)
    assert isinstance(await lifecycle(container).retire(SURVEY_1, actor=ACTOR), Retired)

    after_restart = loader_for(container)
    await after_restart.load()
    resumed = build_runtime(container, after_restart.registry, owner="worker-b").runtime
    await resumed.deliver_turn(
        started.traversal_id, Turn(id=TurnId(container.ids.new()), text="Alice")
    )

    async with container.uow_factory() as uow:
        traversal = await uow.traversals.get(started.traversal_id)
    assert traversal is not None
    assert (traversal.graph_id, traversal.graph_version) == ("toy_survey", 1)
    assert traversal.status is TraversalStatus.AWAITING_INPUT
    assert traversal.frames[-1].cursor == "ask_likes"
    assert after_restart.registry.active("toy_survey") == SURVEY_2


async def _open_case(container: Container) -> CaseId:
    case_id = CaseId(container.ids.new())
    async with container.uow_factory() as uow:
        await uow.cases.open(
            Case(
                case_id=case_id,
                tenant_id=container.settings.runtime.tenant_id,
                status=CaseStatus.OPEN,
                owner=CaseOwner.AUTOMATION,
                priority=3,
                version=1,
                opened_at=container.clock.now(),
            )
        )
        await uow.commit()
    return case_id


async def test_reloader_reloads_when_notified(
    container: Container, toy_dir: Path, env: ValidationEnv
) -> None:
    loader = loader_for(container)
    await loader.load()
    reloader = GraphReloader(loader, container.graph_notifier, poll_interval_s=60)
    task = asyncio.create_task(reloader.run())
    try:
        await asyncio.sleep(0)
        await import_dir(container, toy_dir, env)  # the importer notifies after its commits
        await until(lambda: SURVEY_1 in loader.registry)
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
    assert task.cancelled()


async def test_reloader_polls_without_a_notification(
    container: Container, toy_dir: Path, env: ValidationEnv
) -> None:
    loader = loader_for(container)
    silent = MemoryGraphChangeNotifier()  # nobody notifies this one
    task = asyncio.create_task(GraphReloader(loader, silent, poll_interval_s=0.02).run())
    try:
        await import_dir(container, toy_dir, env)
        await until(lambda: loader.registry.active("toy_survey") == SURVEY_1)
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


async def test_reloader_survives_a_failing_load(
    container: Container, toy_dir: Path, env: ValidationEnv
) -> None:
    failures = {"left": 2}

    def flaky() -> UnitOfWork:
        if failures["left"] > 0:
            failures["left"] -= 1
            raise ConnectionError("database unavailable")
        return container.uow_factory()

    registry = GraphRegistry()
    loader = loader_for(container, registry)
    loader._uow_factory = flaky  # the database is down for the first two reloads
    await import_dir(container, toy_dir, env)
    task = asyncio.create_task(
        GraphReloader(loader, MemoryGraphChangeNotifier(), poll_interval_s=0.01).run()
    )
    try:
        await until(lambda: SURVEY_1 in registry)
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
    assert failures["left"] == 0
