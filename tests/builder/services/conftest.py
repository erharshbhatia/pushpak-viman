"""Builder service tests: memory repositories, the toy graphs, the test tenant.

`Builder` wires every service the way the API will: one memory container, one live
registry filled by the database-backed loader, the validation environment of the test tenant,
and a notifier that records what was committed when it was called.
"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path

import pytest

from engine.application.builder.catalog import CatalogService
from engine.application.builder.drafts import DraftService
from engine.application.builder.lifecycle import GraphLifecycle
from engine.application.builder.loader import GraphCatalogLoader
from engine.application.builder.publishing import PublishService
from engine.application.builder.usage import UsageService
from engine.application.builder.validation import CandidateValidator, ValidationService
from engine.bootstrap import Container, build_graph_loader, build_graph_validation_env
from engine.domain.case import Case, CaseId, CaseOwner, CaseStatus
from engine.domain.graph_check import CheckRun, CheckRunId, CheckRunStatus, candidate_checksum
from engine.domain.graph_record import GraphDraft, GraphKindName
from engine.domain.traversal import Frame, Traversal, TraversalId, TraversalStatus
from engine.domain.values import JsonValue
from engine.events.sources import load_event_sources
from engine.graph.extensions import GraphExtensions
from engine.graph.linter.context import ValidationEnv
from engine.graph.registry import GraphRegistry
from engine.nodes.core import core_executor_registry
from engine.persistence.ports.uow import UnitOfWorkFactory
from tests.builder.conftest import import_dir
from tests.reserve.extension import install

TENANT = "default"
ACTOR = "author"
SOURCES = Path(__file__).parents[2] / "reserve" / "event_sources.yaml"
SCENARIOS: tuple[JsonValue, ...] = (
    {"id": "S1", "title": "says hello", "script": [{"user": "hi"}]},
)


class RecordingNotifier:
    """`GraphChangeNotifier` that records, per call, what `probe` saw at that moment."""

    def __init__(self) -> None:
        self.calls = 0
        self.seen: list[object] = []
        self.probe: Callable[[], Awaitable[object]] | None = None

    async def notify(self) -> None:
        self.calls += 1
        if self.probe is not None:
            self.seen.append(await self.probe())

    async def listen(self) -> None:
        return None

    async def wait(self, *, timeout_s: float) -> bool:
        return False

    async def close(self) -> None:
        return None


@dataclass
class Builder:
    container: Container
    registry: GraphRegistry
    loader: GraphCatalogLoader
    env: ValidationEnv
    notifier: RecordingNotifier
    drafts: DraftService
    validation: ValidationService
    publishing: PublishService
    lifecycle: GraphLifecycle
    usage: UsageService
    catalog: CatalogService
    uow_factory: UnitOfWorkFactory = field(repr=False)

    def publisher(self, uow_factory: UnitOfWorkFactory) -> PublishService:
        """A publish service over another unit-of-work factory (to interleave publishers)."""
        return PublishService(
            uow_factory=uow_factory,
            validator=self.validation.validator,
            clock=self.container.clock,
            ids=self.container.ids,
            notifier=self.notifier,
            tenant_id=TENANT,
        )

    async def check(
        self, draft: GraphDraft, status: CheckRunStatus = CheckRunStatus.PASSED
    ) -> CheckRun:
        """Store a check run of `draft` as saved (what the check sweeper leaves behind)."""
        now = self.container.clock.now()
        final = status.is_final
        run = CheckRun(
            check_id=CheckRunId(self.container.ids.new()),
            tenant_id=TENANT,
            graph_id=draft.graph_id,
            draft_revision=draft.revision,
            candidate_checksum=candidate_checksum(draft.spec, draft.scenarios),
            status=status,
            requested_at=now,
            requested_by=ACTOR,
            lease_owner="worker" if status is CheckRunStatus.RUNNING else None,
            lease_expires_at=now + timedelta(minutes=1)
            if status is CheckRunStatus.RUNNING
            else None,
            started_at=now if status is not CheckRunStatus.PENDING else None,
            finished_at=now if final else None,
            report={"scenarios": []} if final else None,
        )
        async with self.uow_factory() as uow:
            await uow.graph_check_runs.create(run)
            await uow.commit()
        return run

    async def open_traversal(self, graph_id: str, version: int, *, frames: int = 1) -> None:
        """An open traversal pinned to `graph_id@version` (its root, or `frames` levels down
        a caller's stack when `frames` > 1 uses a `caller@1` root)."""
        clock, ids = self.container.clock, self.container.ids
        stack: tuple[Frame, ...] = (
            Frame(graph_id=graph_id, graph_version=version, cursor="start"),
        )
        root_id, root_version = graph_id, version
        if frames > 1:
            root_id, root_version = "toy_survey", 1
            stack = (Frame(graph_id=root_id, graph_version=1, cursor="rate"), *stack)
        async with self.uow_factory() as uow:
            case = await uow.cases.open(
                Case(
                    case_id=CaseId(ids.new()),
                    tenant_id=TENANT,
                    status=CaseStatus.OPEN,
                    owner=CaseOwner.AUTOMATION,
                    priority=3,
                    version=1,
                    opened_at=clock.now(),
                )
            )
            await uow.traversals.create(
                Traversal(
                    id=TraversalId(ids.new()),
                    tenant_id=TENANT,
                    case_id=case.case_id,
                    graph_id=root_id,
                    graph_version=root_version,
                    status=TraversalStatus.RUNNING,
                    frames=stack,
                    version=1,
                    created_at=clock.now(),
                    updated_at=clock.now(),
                )
            )
            await uow.commit()


def reserve_extensions() -> GraphExtensions:
    extensions = GraphExtensions()
    install(extensions)
    return extensions


@pytest.fixture
def reserve_env() -> ValidationEnv:
    return build_graph_validation_env(extension_hooks=[install])


@pytest.fixture
async def builder(container: Container, reserve_env: ValidationEnv) -> Builder:
    registry = GraphRegistry()
    notifier = RecordingNotifier()
    uow_factory = container.uow_factory
    validator = CandidateValidator(registry=registry, env=reserve_env, tenant_id=TENANT)
    lifecycle = GraphLifecycle(
        uow_factory=uow_factory,
        clock=container.clock,
        ids=container.ids,
        notifier=notifier,
        tenant_id=TENANT,
    )
    return Builder(
        container=container,
        registry=registry,
        loader=build_graph_loader(container, registry, extension_hooks=[install]),
        env=reserve_env,
        notifier=notifier,
        drafts=DraftService(
            uow_factory=uow_factory, clock=container.clock, ids=container.ids, tenant_id=TENANT
        ),
        validation=ValidationService(uow_factory=uow_factory, validator=validator),
        publishing=PublishService(
            uow_factory=uow_factory,
            validator=validator,
            clock=container.clock,
            ids=container.ids,
            notifier=notifier,
            tenant_id=TENANT,
        ),
        lifecycle=lifecycle,
        usage=UsageService(uow_factory=uow_factory, lifecycle=lifecycle, tenant_id=TENANT),
        catalog=CatalogService(
            extensions=reserve_extensions(),
            registry=registry,
            event_sources=load_event_sources(SOURCES, {}),
            runnable_node_types=core_executor_registry().node_types(),
            uow_factory=uow_factory,
            tenant_id=TENANT,
        ),
        uow_factory=uow_factory,
    )


@pytest.fixture
async def seeded(builder: Builder, toy_dir: Path, env: ValidationEnv) -> Builder:
    """`toy_survey@1` (active root) and `toy_rating@1` (subgraph) stored and loaded."""
    result = await import_dir(builder.container, toy_dir, env, activate=True)
    assert result.ok
    await builder.loader.load()
    builder.notifier.calls = 0
    return builder


async def with_scenarios(builder: Builder, draft: GraphDraft) -> GraphDraft:
    """Save `draft` unchanged but with `SCENARIOS` (the next revision)."""
    saved = await builder.drafts.save(
        draft.graph_id,
        spec=draft.spec,
        layout=draft.layout,
        scenarios=SCENARIOS,
        expected_revision=draft.revision,
        actor=ACTOR,
    )
    assert isinstance(saved, GraphDraft)
    return saved


async def draft_of(builder: Builder, graph_id: str, version: int) -> GraphDraft:
    """A draft copied from `graph_id@version`, saved with `SCENARIOS`."""
    created = await builder.drafts.create(
        graph_id, kind=_kind(builder, graph_id, version), from_version=version, actor=ACTOR
    )
    assert isinstance(created, GraphDraft), created
    return await with_scenarios(builder, created)


def _kind(builder: Builder, graph_id: str, version: int) -> GraphKindName:
    graph = builder.registry.require(f"{graph_id}@{version}")
    return GraphKindName.ROOT if graph.is_root else GraphKindName.SUBGRAPH
