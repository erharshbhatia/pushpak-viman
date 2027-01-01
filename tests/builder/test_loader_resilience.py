"""The loader under engine upgrades, partial stores and races.

- rows an older engine stored (without a since-added defaulted field) load, start traversals
  and re-import UNCHANGED: the stored checksum is never compared with a re-dump (H1);
- a root is never registered without every subgraph it reaches (H2);
- a pointer to a version this load has not read keeps the previous active version;
- a reload reads refs and fetches full rows only for new versions;
- the reloader survives a notifier that cannot even close (L2).
"""

import asyncio
import copy
from pathlib import Path
from types import TracebackType
from typing import Self, cast

from engine.application.builder.importing import ImportStatus
from engine.application.builder.loader import GraphReloader
from engine.bootstrap import Container, build_runtime
from engine.domain.graph_record import GraphVersionRef
from engine.domain.values import JsonValue
from engine.graph.compiled import GraphRef
from engine.graph.linter.context import ValidationEnv
from engine.persistence.memory.graph_notifier import MemoryGraphChangeNotifier
from engine.persistence.ports.graph import GraphRepository
from engine.persistence.ports.results import Cursor, Page
from engine.persistence.ports.uow import UnitOfWork, UnitOfWorkFactory
from engine.runtime.graphs import spec_checksum
from engine.runtime.port import Started, StartRequest
from tests.builder.conftest import (
    import_dir,
    loader_for,
    open_case,
    point,
    renamed,
    store_document,
    toy_document,
    until,
)

SURVEY_1 = GraphRef("toy_survey", 1)
SURVEY_2 = GraphRef("toy_survey", 2)


def _as_an_older_engine_dumped(document: dict[str, JsonValue]) -> dict[str, JsonValue]:
    """`document` as an engine without the defaulted `timeout` node field and `prompts`
    section would have dumped it: those keys absent."""
    older = copy.deepcopy(document)
    older.pop("prompts", None)
    nodes = older["nodes"]
    assert isinstance(nodes, dict)
    for node in nodes.values():
        assert isinstance(node, dict)
        node.pop("timeout", None)
    return older


def _version(document: dict[str, JsonValue], version: int) -> dict[str, JsonValue]:
    changed = copy.deepcopy(document)
    renamed(changed, str(cast(dict[str, JsonValue], changed["graph"])["id"]), version=version)
    return changed


def _call(document: dict[str, JsonValue], subgraph: str) -> None:
    nodes = document["nodes"]
    assert isinstance(nodes, dict)
    rate = nodes["rate"]
    assert isinstance(rate, dict)
    rate["graph"] = subgraph


async def test_rows_an_older_engine_stored_load_start_and_reimport_unchanged(
    container: Container, toy_dir: Path, env: ValidationEnv
) -> None:
    """H1: a release that adds a defaulted field must not break stored graphs."""
    for ref in ("toy_rating@1", "toy_survey@1"):
        document = _as_an_older_engine_dumped(toy_document(ref))
        assert spec_checksum(document) != spec_checksum(toy_document(ref))
        await store_document(container, document)
    await point(container, "toy_survey", 1)
    loader = loader_for(container)

    report = await loader.load()

    assert report.broken == ()
    assert loader.registry.active("toy_survey") == SURVEY_1
    runtime = build_runtime(container, loader.registry, owner="worker").runtime
    started = await runtime.start_traversal(
        StartRequest(graph="toy_survey@1", case_id=await open_case(container))
    )
    assert isinstance(started, Started)
    again = await import_dir(container, toy_dir, env)
    assert [o.status for o in again.outcomes] == [ImportStatus.UNCHANGED] * 2
    assert again.ok


async def test_a_root_whose_subgraph_does_not_compile_is_not_registered(
    container: Container, toy_dir: Path, env: ValidationEnv
) -> None:
    """H2: the subgraph's summary resolved while compiling the caller, yet the subgraph was
    left out; the caller must be left out too, and not be active."""
    await import_dir(container, toy_dir, env)
    rating = _version(toy_document("toy_rating@1"), 2)
    nodes = rating["nodes"]
    assert isinstance(nodes, dict)
    ask = nodes["ask_rating"]
    assert isinstance(ask, dict)
    ask["save_as"] = "(("  # does not compile
    await store_document(container, rating)
    survey = _version(toy_document("toy_survey@1"), 2)
    _call(survey, "toy_rating@2")
    await store_document(container, survey)
    await point(container, "toy_survey", 2)
    loader = loader_for(container)

    report = await loader.load()

    assert report.broken == ("toy_rating@2",)
    assert report.missing_subgraph == ("toy_survey@2",)
    assert SURVEY_2 not in loader.registry
    assert loader.registry.active("toy_survey") is None
    assert SURVEY_1 in loader.registry


async def test_a_root_whose_subgraph_does_not_parse_is_not_lint_drift(
    container: Container, toy_dir: Path, env: ValidationEnv
) -> None:
    """H2: the unresolved subgraph (V012) is never tolerated as lint drift."""
    await import_dir(container, toy_dir, env)
    rating = _version(toy_document("toy_rating@1"), 2)
    rating["nodes"] = {"broken": {"type": "NOT_A_NODE_TYPE"}}
    await store_document(container, rating)
    survey = _version(toy_document("toy_survey@1"), 2)
    _call(survey, "toy_rating@2")
    await store_document(container, survey)
    loader = loader_for(container)

    first = await loader.load()
    second = await loader.load()

    assert first.broken == ("toy_rating@2",)
    assert first.lint_drift == ()
    assert first.missing_subgraph == ("toy_survey@2",)
    assert SURVEY_2 not in loader.registry
    assert second.missing_subgraph == ("toy_survey@2",)  # retried on every load
    assert second.added == ()


async def test_a_pointer_to_a_version_not_read_yet_keeps_the_previous_active_version(
    container: Container, toy_dir: Path, env: ValidationEnv
) -> None:
    """Routing never drops a graph id because its new version is not loaded yet."""
    await import_dir(container, toy_dir, env)
    loader = loader_for(container)
    await loader.load()
    await store_document(container, _version(toy_document("toy_survey@1"), 2))
    await point(container, "toy_survey", 2)
    lagging = _HidingFactory(container.uow_factory, hidden={SURVEY_2})
    loader._uow_factory = lagging  # this load's row listing misses survey@2

    pending = await loader.load()

    assert pending.active == ("toy_survey@1",)
    assert loader.registry.active("toy_survey") == SURVEY_1
    loader._uow_factory = container.uow_factory
    caught_up = await loader.load()
    assert caught_up.active == ("toy_survey@2",)


async def test_the_loader_reads_pointers_before_rows_and_fetches_only_new_versions(
    container: Container, toy_dir: Path, env: ValidationEnv
) -> None:
    """Pointers first (a pointer's row is committed before it); a poll reads refs
    and `get`s only the versions the registry lacks, never every full spec."""
    await import_dir(container, toy_dir, env)
    recording = _HidingFactory(container.uow_factory, hidden=set())
    loader = loader_for(container)
    loader._uow_factory = recording

    await loader.load()
    first = list(recording.calls)
    recording.calls.clear()
    await loader.load()
    idle = list(recording.calls)
    recording.calls.clear()
    await store_document(container, _version(toy_document("toy_survey@1"), 2))
    await loader.load()

    assert first[0] == "list_active"
    assert first.index("list_active") < first.index("list_resolvable_refs")
    assert "list_resolvable" not in first
    assert sorted(c for c in first if c.startswith("get:")) == [
        "get:toy_rating@1",
        "get:toy_survey@1",
    ]
    assert [c for c in idle if c.startswith("get:")] == []
    assert [c for c in recording.calls if c.startswith("get:")] == ["get:toy_survey@2"]


async def test_the_reloader_survives_a_notifier_that_cannot_close(
    container: Container, toy_dir: Path, env: ValidationEnv
) -> None:
    """L2: a failing `close` in the error path must not end the background task."""
    loader = loader_for(container)
    notifier = _BrokenNotifier()
    task = asyncio.create_task(GraphReloader(loader, notifier, poll_interval_s=0.01).run())
    try:
        await until(lambda: notifier.closes >= 2)
        assert not task.done()
        notifier.healthy = True
        await import_dir(container, toy_dir, env)
        await until(lambda: SURVEY_1 in loader.registry)
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


class _BrokenNotifier(MemoryGraphChangeNotifier):
    def __init__(self) -> None:
        super().__init__()
        self.healthy = False
        self.closes = 0

    async def wait(self, *, timeout_s: float) -> bool:
        if not self.healthy:
            raise ConnectionError("listener dropped")
        return await super().wait(timeout_s=timeout_s)

    async def close(self) -> None:
        self.closes += 1
        raise ConnectionError("cannot close a dropped listener")


class _RecordingGraphs:
    """`GraphRepository` that records calls and hides some versions from listings."""

    def __init__(self, inner: GraphRepository, owner: "_HidingFactory") -> None:
        self._inner = inner
        self._owner = owner

    def __getattr__(self, name: str) -> object:
        self._owner.calls.append(name)
        return getattr(self._inner, name)

    async def list_resolvable_refs(
        self, tenant_id: str, *, limit: int, after: Cursor | None = None
    ) -> Page[GraphVersionRef]:
        self._owner.calls.append("list_resolvable_refs")
        page = await self._inner.list_resolvable_refs(tenant_id, limit=limit, after=after)
        items = tuple(
            r for r in page.items if GraphRef(r.graph_id, r.version) not in self._owner.hidden
        )
        return Page(items=items, next_cursor=page.next_cursor)

    async def get(self, tenant_id: str, graph_id: str, version: int) -> object:
        self._owner.calls.append(f"get:{graph_id}@{version}")
        return await self._inner.get(tenant_id, graph_id, version)


class _RecordingUnitOfWork:
    def __init__(self, inner: UnitOfWork, owner: "_HidingFactory") -> None:
        self._inner = inner
        self._owner = owner

    async def __aenter__(self) -> Self:
        await self._inner.__aenter__()
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        await self._inner.__aexit__(exc_type, exc, tb)

    def __getattr__(self, name: str) -> object:
        return getattr(self._inner, name)

    @property
    def graphs(self) -> GraphRepository:
        return cast(GraphRepository, _RecordingGraphs(self._inner.graphs, self._owner))

    @property
    def active_graphs(self) -> object:
        self._owner.calls.append("list_active")
        return self._inner.active_graphs


class _HidingFactory:
    def __init__(self, inner: UnitOfWorkFactory, *, hidden: set[GraphRef]) -> None:
        self._inner = inner
        self.hidden = hidden
        self.calls: list[str] = []

    def __call__(self) -> UnitOfWork:
        return cast(UnitOfWork, _RecordingUnitOfWork(self._inner(), self))
