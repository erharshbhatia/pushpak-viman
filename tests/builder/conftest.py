"""Stored-graph tests: memory repositories, the toy graphs, frozen time."""

import asyncio
import shutil
from collections.abc import AsyncIterator, Callable
from pathlib import Path

import pytest

from engine.application.builder.importing import ImportResult, plan_import
from engine.application.builder.lifecycle import GraphLifecycle
from engine.application.builder.loader import GraphCatalogLoader
from engine.bootstrap import (
    Container,
    build_container,
    build_graph_admin,
    build_graph_importer,
    build_graph_loader,
    build_graph_validation_env,
)
from engine.domain.case import Case, CaseId, CaseOwner, CaseStatus
from engine.domain.clock import FrozenClock
from engine.domain.graph_record import GraphKindName, GraphStatus, PublishedGraph
from engine.domain.ids import UuidV7Generator
from engine.domain.values import JsonValue
from engine.graph.linter.context import ValidationEnv
from engine.graph.registry import GraphRegistry
from engine.runtime.graphs import spec_checksum, spec_document
from tests.conftest import make_settings
from tests.graph_fixtures import load_registry

TOY = Path(__file__).parents[1] / "runtime" / "fixtures" / "toy"
"""`toy_survey@1` (root) calls `toy_rating@1` (subgraph); no connector hooks needed."""
ACTOR = "tester"


@pytest.fixture
def env() -> ValidationEnv:
    return build_graph_validation_env()


@pytest.fixture
async def container(
    frozen_clock: FrozenClock, seeded_ids: UuidV7Generator
) -> AsyncIterator[Container]:
    built = build_container(
        make_settings(),
        clock=frozen_clock,
        ids=seeded_ids,
        persistence="memory",
        configure_logs=False,
    )
    try:
        yield built
    finally:
        await built.aclose()


@pytest.fixture
def toy_dir(tmp_path: Path) -> Path:
    """A writable copy of the toy graphs, one directory per graph."""
    target = tmp_path / "graphs"
    shutil.copytree(TOY, target)
    return target


def bump_version(graphs: Path, graph_id: str, version: int, *, extra: str = "") -> Path:
    """Copy `graphs/<graph_id>` to `graphs/<graph_id>_v<version>` as that version. `extra`
    is appended to its title, so the content (and checksum) differs."""
    source = graphs / graph_id
    target = graphs / f"{graph_id}_v{version}"
    shutil.copytree(source, target)
    path = target / "graph.yaml"
    text = path.read_text().replace("version: 1", f"version: {version}", 1)
    if extra:
        text = text.replace("  title: ", f"  title: {extra} ", 1)
    path.write_text(text)
    return target


async def import_dir(
    container: Container, directory: Path, env: ValidationEnv, *, activate: bool = True
) -> ImportResult:
    plan = plan_import(directory, env)
    return await build_graph_importer(container).apply(plan, actor=ACTOR, activate=activate)


def loader_for(container: Container, registry: GraphRegistry | None = None) -> GraphCatalogLoader:
    target = registry if registry is not None else GraphRegistry()
    return build_graph_loader(container, target, extension_hooks=[])


def lifecycle(container: Container) -> GraphLifecycle:
    return build_graph_admin(container).lifecycle


async def until(condition: Callable[[], bool], *, attempts: int = 300) -> None:
    """Let background tasks run until `condition` holds (at most ~3 s)."""
    for _ in range(attempts):
        if condition():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("condition never held")


def toy_document(ref: str) -> dict[str, JsonValue]:
    """The stored spec document of a toy graph (`toy_survey@1`, `toy_rating@1`)."""
    return spec_document(load_registry(TOY).require(ref).spec)


async def store_document(
    container: Container,
    document: dict[str, JsonValue],
    *,
    status: GraphStatus = GraphStatus.PUBLISHED,
) -> PublishedGraph:
    """Store `document` as a published row, bypassing today's validator and dump (as a past
    engine, or a writer that ignored the rules, would have). Its checksum is over `document`
    as stored, as every engine computes it."""
    header = document["graph"]
    assert isinstance(header, dict)
    graph_id, version, kind = header["id"], header["version"], header["kind"]
    assert isinstance(graph_id, str)
    assert isinstance(version, int)
    assert isinstance(kind, str)
    row = PublishedGraph(
        tenant_id=container.settings.runtime.tenant_id,
        graph_id=graph_id,
        version=version,
        kind=GraphKindName(kind),
        status=status,
        checksum=spec_checksum(document),
        spec=document,
        published_at=container.clock.now(),
        published_by="past-engine",
    )
    async with container.uow_factory() as uow:
        await uow.graphs.publish(row)
        await uow.commit()
    return row


async def point(container: Container, graph_id: str, version: int) -> None:
    """Set an active pointer directly (bypassing `GraphLifecycle` and its rules)."""
    async with container.uow_factory() as uow:
        await uow.active_graphs.set(
            container.settings.runtime.tenant_id,
            graph_id,
            version,
            now=container.clock.now(),
            by="past-engine",
        )
        await uow.commit()


async def open_case(container: Container) -> CaseId:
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


def renamed(document: dict[str, JsonValue], graph_id: str, *, version: int = 1) -> None:
    """Give a copied document another graph id and version (in place)."""
    header = document["graph"]
    assert isinstance(header, dict)
    header["id"] = graph_id
    header["version"] = version
