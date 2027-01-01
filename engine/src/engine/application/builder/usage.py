"""Reading stored graphs for the builder: the graph list, one version, its usage, the versions
and drafts that pin it, the audit trail (the builder's `/graphs/*`). Activate and
retire are `GraphLifecycle`'s (`lifecycle.py`). Nothing here writes.
"""

from collections.abc import Mapping
from dataclasses import dataclass

from engine.application.builder.lifecycle import GraphLifecycle, VersionSummary
from engine.application.builder.results import Missing
from engine.application.builder.world import live_active
from engine.domain.graph_event import GraphEvent
from engine.domain.graph_record import GraphDraft, GraphKindName, GraphStatus, PublishedGraph
from engine.domain.values import JsonValue
from engine.graph.positions import SourceMap
from engine.graph.spec.graph import parse_graph_spec
from engine.persistence.ports.results import Cursor, Page
from engine.persistence.ports.uow import UnitOfWorkFactory

PAGE_SIZE = 100


@dataclass(frozen=True, slots=True, kw_only=True)
class GraphOverview:
    """One graph id: its stored versions, active version and working draft."""

    graph_id: str
    kind: GraphKindName
    title: str
    versions: tuple[VersionSummary, ...]
    """Empty for a graph id that has only a draft so far."""
    active: int | None
    draft_revision: int | None
    """The draft's revision, when the graph id has a draft."""

    @property
    def has_draft(self) -> bool:
        return self.draft_revision is not None


@dataclass(frozen=True, slots=True, kw_only=True)
class VersionUsage:
    ref: str
    kind: GraphKindName
    status: GraphStatus
    is_active: bool
    open_traversals: int
    """Open traversals pinned to the version, as their root graph or in a subgraph frame."""


@dataclass(frozen=True, slots=True, kw_only=True)
class VersionCaller:
    """A stored graph version whose `SUBGRAPH` nodes pin the subgraph version."""

    graph_id: str
    version: int
    status: GraphStatus
    is_active: bool
    nodes: tuple[str, ...]

    @property
    def ref(self) -> str:
        return f"{self.graph_id}@{self.version}"


@dataclass(frozen=True, slots=True, kw_only=True)
class DraftCaller:
    """A draft whose `SUBGRAPH` nodes pin the subgraph version (as saved)."""

    graph_id: str
    revision: int
    nodes: tuple[str, ...]


@dataclass(frozen=True, slots=True, kw_only=True)
class VersionCallers:
    """Who pins `ref`: what to update before changing the subgraph's interface."""

    ref: str
    callers: tuple[VersionCaller, ...]
    drafts: tuple[DraftCaller, ...]


class UsageService:
    def __init__(
        self, *, uow_factory: UnitOfWorkFactory, lifecycle: GraphLifecycle, tenant_id: str
    ) -> None:
        self._uow_factory = uow_factory
        self._lifecycle = lifecycle
        self._tenant_id = tenant_id

    async def list_graphs(self) -> list[GraphOverview]:
        """Every graph id with stored versions or a draft, by graph id."""
        summaries = {s.graph_id: s for s in await self._lifecycle.list_graphs()}
        drafts = {d.graph_id: d for d in await self._all_drafts()}
        overviews: list[GraphOverview] = []
        for graph_id in sorted(summaries.keys() | drafts.keys()):
            summary = summaries.get(graph_id)
            draft = drafts.get(graph_id)
            overviews.append(
                GraphOverview(
                    graph_id=graph_id,
                    kind=summary.kind if summary else _draft_kind(draft),
                    title=summary.title if summary else _draft_title(draft, graph_id),
                    versions=summary.versions if summary else (),
                    active=summary.active if summary else None,
                    draft_revision=draft.revision if draft else None,
                )
            )
        return overviews

    async def version(self, graph_id: str, version: int) -> PublishedGraph | Missing:
        """One stored version: spec, layout, scenarios, status, checksum, publisher."""
        async with self._uow_factory() as uow:
            row = await uow.graphs.get(self._tenant_id, graph_id, version)
        return row if row is not None else Missing(f"{graph_id}@{version} is not stored")

    async def usage(self, graph_id: str, version: int) -> VersionUsage | Missing:
        """How many open traversals are pinned to `graph_id@version`, and whether it is the
        active version (what retiring it would leave running)."""
        async with self._uow_factory() as uow:
            row = await uow.graphs.get(self._tenant_id, graph_id, version)
            if row is None:
                return Missing(f"{graph_id}@{version} is not stored")
            pointer = await uow.active_graphs.get(self._tenant_id, graph_id)
            pinned = await uow.traversals.count_open_pinned(self._tenant_id, graph_id, version)
        return VersionUsage(
            ref=f"{graph_id}@{version}",
            kind=row.kind,
            status=row.status,
            is_active=pointer is not None and pointer.version == version,
            open_traversals=pinned,
        )

    async def callers(self, graph_id: str, version: int) -> VersionCallers | Missing:
        """Every stored version (PUBLISHED and RETIRED) and every draft with a `SUBGRAPH` node
        pinning exactly `graph_id@version`, by ref; a draft that does not parse is skipped."""
        target = f"{graph_id}@{version}"
        callers: list[VersionCaller] = []
        drafts: list[DraftCaller] = []
        async with self._uow_factory() as uow:
            if await uow.graphs.get(self._tenant_id, graph_id, version) is None:
                return Missing(f"{target} is not stored")
            active = await live_active(uow, self._tenant_id)
            after: Cursor | None = None
            while True:
                page = await uow.graphs.list_resolvable(
                    self._tenant_id, limit=PAGE_SIZE, after=after
                )
                for row in page.items:
                    nodes = pinning_nodes(row.spec, target)
                    if nodes:
                        callers.append(
                            VersionCaller(
                                graph_id=row.graph_id,
                                version=row.version,
                                status=row.status,
                                is_active=active.get(row.graph_id) == row.version,
                                nodes=nodes,
                            )
                        )
                if page.next_cursor is None:
                    break
                after = page.next_cursor
            draft_after: Cursor | None = None
            while True:
                draft_page = await uow.graph_drafts.list_drafts(
                    self._tenant_id, limit=PAGE_SIZE, after=draft_after
                )
                for draft in draft_page.items:
                    nodes = pinning_nodes(draft.spec, target)
                    if nodes:
                        drafts.append(
                            DraftCaller(
                                graph_id=draft.graph_id, revision=draft.revision, nodes=nodes
                            )
                        )
                if draft_page.next_cursor is None:
                    break
                draft_after = draft_page.next_cursor
        return VersionCallers(ref=target, callers=tuple(callers), drafts=tuple(drafts))

    async def events(
        self, graph_id: str, *, limit: int, after: Cursor | None = None
    ) -> Page[GraphEvent]:
        """The audit trail of `graph_id`, newest first, at most `limit` per page."""
        async with self._uow_factory() as uow:
            return await uow.graph_events.list_for(
                self._tenant_id, graph_id, limit=limit, after=after
            )

    async def _all_drafts(self) -> list[GraphDraft]:
        drafts: list[GraphDraft] = []
        after: Cursor | None = None
        async with self._uow_factory() as uow:
            while True:
                page = await uow.graph_drafts.list_drafts(
                    self._tenant_id, limit=PAGE_SIZE, after=after
                )
                drafts.extend(page.items)
                if page.next_cursor is None:
                    return drafts
                after = page.next_cursor


def pinning_nodes(spec: Mapping[str, JsonValue], target: str) -> tuple[str, ...]:
    """The ids of the `SUBGRAPH` nodes of `spec` that pin `target` (`id@version`), in node
    order; empty when the document does not parse."""
    parsed = parse_graph_spec(spec, SourceMap.empty("callers"))
    if isinstance(parsed, list):
        return ()
    return tuple(
        node_id
        for node_id, node in parsed.nodes.items()
        if (site := node.subgraph_ref()) is not None and site.ref == target
    )


def _draft_kind(draft: GraphDraft | None) -> GraphKindName:
    return draft.kind if draft is not None else GraphKindName.ROOT


def _draft_title(draft: GraphDraft | None, graph_id: str) -> str:
    header = draft.spec.get("graph") if draft is not None else None
    title = header.get("title") if isinstance(header, dict) else None
    return title if isinstance(title, str) else graph_id
