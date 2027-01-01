"""`UsageService` (graph list, version, usage, audit trail) and the retire rule of
`GraphLifecycle` as the builder API uses them."""

from datetime import timedelta
from types import TracebackType
from typing import Self, cast

from engine.application.builder.lifecycle import GraphLifecycle, Retired
from engine.application.builder.results import Missing, Refused
from engine.application.builder.usage import VersionUsage
from engine.domain.clock import FrozenClock
from engine.domain.graph_event import GraphEventKind
from engine.domain.graph_record import ActiveVersion, GraphKindName, GraphStatus, PublishedGraph
from engine.graph.compiled import GraphRef
from engine.persistence.ports.graph_active import ActiveGraphRepository
from engine.persistence.ports.uow import UnitOfWork, UnitOfWorkFactory
from tests.builder.services.conftest import ACTOR, TENANT, Builder


async def test_usage_counts_open_traversals_pinned_as_root_and_in_subgraph_frames(
    seeded: Builder,
) -> None:
    await seeded.open_traversal("toy_survey", 1)
    await seeded.open_traversal("toy_rating", 1, frames=2)

    survey = await seeded.usage.usage("toy_survey", 1)
    rating = await seeded.usage.usage("toy_rating", 1)

    assert survey == VersionUsage(
        ref="toy_survey@1",
        kind=GraphKindName.ROOT,
        status=GraphStatus.PUBLISHED,
        is_active=True,
        open_traversals=2,  # its own traversal and the one whose root frame it is
    )
    assert rating == VersionUsage(
        ref="toy_rating@1",
        kind=GraphKindName.SUBGRAPH,
        status=GraphStatus.PUBLISHED,
        is_active=False,
        open_traversals=1,
    )
    assert isinstance(await seeded.usage.usage("toy_survey", 9), Missing)


async def test_a_version_reads_back_as_stored(seeded: Builder) -> None:
    row = await seeded.usage.version("toy_survey", 1)

    assert isinstance(row, PublishedGraph)
    assert row.published_by == "import:tester"
    assert isinstance(await seeded.usage.version("toy_survey", 2), Missing)


async def test_the_graph_list_shows_versions_active_version_and_drafts(seeded: Builder) -> None:
    await seeded.drafts.create("toy_survey", kind=GraphKindName.ROOT, from_version=1, actor=ACTOR)
    await seeded.drafts.create("brand_new", kind=GraphKindName.SUBGRAPH, actor=ACTOR)

    overviews = {o.graph_id: o for o in await seeded.usage.list_graphs()}

    assert list(overviews) == ["brand_new", "toy_rating", "toy_survey"]
    survey, rating, new = overviews["toy_survey"], overviews["toy_rating"], overviews["brand_new"]
    assert survey.active == 1
    assert survey.has_draft
    assert survey.draft_revision == 1
    assert [v.version for v in survey.versions] == [1]
    assert rating.active is None
    assert not rating.has_draft
    assert new.kind is GraphKindName.SUBGRAPH
    assert new.versions == ()
    assert new.title == "Brand new"


async def test_events_are_paged_newest_first(seeded: Builder, frozen_clock: FrozenClock) -> None:
    await seeded.drafts.create("toy_survey", kind=GraphKindName.ROOT, from_version=1, actor=ACTOR)
    frozen_clock.advance(timedelta(seconds=1))
    await seeded.drafts.delete("toy_survey", actor=ACTOR)

    first = await seeded.usage.events("toy_survey", limit=2)
    rest = await seeded.usage.events("toy_survey", limit=2, after=first.next_cursor)

    assert [e.kind for e in first.items] == [
        GraphEventKind.DRAFT_DELETED,
        GraphEventKind.DRAFT_CREATED,
    ]
    assert [e.kind for e in rest.items] == [GraphEventKind.ACTIVATED, GraphEventKind.IMPORTED]


async def test_retiring_the_active_version_is_refused(seeded: Builder) -> None:
    result = await seeded.lifecycle.retire(GraphRef("toy_survey", 1), actor=ACTOR)

    assert isinstance(result, Refused)
    assert "active version" in result.reason
    assert seeded.notifier.calls == 0


async def test_retiring_reports_pinned_traversals_and_keeps_them_resolvable(
    seeded: Builder,
) -> None:
    await seeded.open_traversal("toy_rating", 1, frames=2)

    result = await seeded.lifecycle.retire(GraphRef("toy_rating", 1), actor=ACTOR)

    assert result == Retired(ref="toy_rating@1", open_traversals=1)
    usage = await seeded.usage.usage("toy_rating", 1)
    assert isinstance(usage, VersionUsage)
    assert usage.status is GraphStatus.RETIRED
    await seeded.loader.load()
    assert seeded.registry.get("toy_rating@1") is not None
    assert seeded.notifier.calls == 1


async def test_retire_rechecks_the_pointer_after_retiring_and_rolls_back(seeded: Builder) -> None:
    """A concurrent activation of the version, visible only once `retire` waited for its
    share lock, refuses the retire; the memory twin cannot interleave that, so the
    pointer read after `retire` is made to show it."""
    lifecycle = GraphLifecycle(
        uow_factory=_ActivatedDuringRetire(seeded.uow_factory, GraphRef("toy_survey", 2)),
        clock=seeded.container.clock,
        ids=seeded.container.ids,
        notifier=seeded.notifier,
        tenant_id=TENANT,
    )
    await _store_version(seeded, "toy_survey", 2)

    result = await lifecycle.retire(GraphRef("toy_survey", 2), actor=ACTOR)

    assert isinstance(result, Refused)
    assert "activated meanwhile" in result.reason
    usage = await seeded.usage.usage("toy_survey", 2)
    assert isinstance(usage, VersionUsage)
    assert usage.status is GraphStatus.PUBLISHED
    assert seeded.notifier.calls == 0


async def _store_version(builder: Builder, graph_id: str, version: int) -> None:
    async with builder.uow_factory() as uow:
        stored = await uow.graphs.get(TENANT, graph_id, 1)
        assert stored is not None
        header = stored.spec["graph"]
        assert isinstance(header, dict)
        spec = {**stored.spec, "graph": {**header, "version": version}}
        await uow.graphs.publish(
            PublishedGraph(
                tenant_id=TENANT,
                graph_id=graph_id,
                version=version,
                kind=stored.kind,
                status=GraphStatus.PUBLISHED,
                checksum=f"{stored.checksum}-{version}",
                spec=spec,
                published_at=stored.published_at,
                published_by=ACTOR,
            )
        )
        await uow.commit()


class _PointerAfterRetire:
    """`ActiveGraphRepository` whose reads after the first show `ref` as active."""

    def __init__(self, inner: ActiveGraphRepository, ref: GraphRef, reads: list[int]) -> None:
        self._inner = inner
        self._ref = ref
        self._reads = reads

    def __getattr__(self, name: str) -> object:
        return getattr(self._inner, name)

    async def get(self, tenant_id: str, graph_id: str) -> ActiveVersion | None:
        self._reads.append(1)
        current = await self._inner.get(tenant_id, graph_id)
        if len(self._reads) < 2 or current is None:
            return current
        return ActiveVersion(
            tenant_id=tenant_id,
            graph_id=graph_id,
            version=self._ref.version,
            activated_at=current.activated_at,
            activated_by="someone else",
        )


class _ActivatedDuringRetireUow:
    def __init__(self, inner: UnitOfWork, ref: GraphRef) -> None:
        self._inner = inner
        self._ref = ref
        self._reads: list[int] = []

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
    def active_graphs(self) -> ActiveGraphRepository:
        return cast(
            ActiveGraphRepository,
            _PointerAfterRetire(self._inner.active_graphs, self._ref, self._reads),
        )


class _ActivatedDuringRetire:
    def __init__(self, inner: UnitOfWorkFactory, ref: GraphRef) -> None:
        self._inner = inner
        self._ref = ref

    def __call__(self) -> UnitOfWork:
        return cast(UnitOfWork, _ActivatedDuringRetireUow(self._inner(), self._ref))
