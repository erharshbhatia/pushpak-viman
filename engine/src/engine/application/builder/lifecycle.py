"""Stored graph versions: list them, move or remove the active pointer, retire.

Rules:
- only a PUBLISHED root graph version can be activated; subgraphs have no active pointer
  (callers pin `id@version`, V012) and a retired version can never be active again;
- activating never makes two active roots declare the same intent: checked from the database
  under the tenant's activation lock (`activation.py`), because routing indexes intents
  across the active roots;
- a root graph may have no active version: taking it offline removes the pointer, so routing
  stops offering its intents, while open traversals finish on their pinned versions and every
  version stays stored, ready to be activated again;
- the active version cannot be retired, nor a version the conversation layer starts by its
  pinned ref (the emergency and handoff graphs in settings); retiring keeps the version
  resolvable, so traversals pinned to it finish on it.

Refusals are values (`Refused`, shared with the builder services in `results.py`), not
exceptions. Every change writes a `graph_event` in the same unit of work and, after the
commit, announces the change to every process (a hint: a failed announcement is logged).
"""

from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime

from engine.application.builder.activation import (
    declared_intents,
    lock_active_set,
    lock_and_check_intents,
)
from engine.application.builder.announce import announce_change
from engine.application.builder.results import Missing, RefusalCode, Refused
from engine.domain.clock import Clock
from engine.domain.graph_event import GraphEvent, GraphEventKind
from engine.domain.graph_record import ActiveVersion, GraphKindName, GraphStatus, PublishedGraph
from engine.domain.ids import IdGenerator
from engine.domain.values import JsonValue
from engine.graph.compiled import GraphRef
from engine.persistence.ports.errors import ConcurrencyConflict
from engine.persistence.ports.graph_notifier import GraphChangeNotifier
from engine.persistence.ports.results import Cursor
from engine.persistence.ports.uow import UnitOfWork, UnitOfWorkFactory

__all__ = [
    "Activated",
    "Deactivated",
    "GraphLifecycle",
    "GraphSummary",
    "Missing",
    "Refused",
    "Retired",
    "VersionSummary",
]

PAGE_SIZE = 100


@dataclass(frozen=True, slots=True, kw_only=True)
class VersionSummary:
    version: int
    status: GraphStatus
    published_at: datetime
    published_by: str
    note: str | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class GraphSummary:
    graph_id: str
    kind: GraphKindName
    title: str
    versions: tuple[VersionSummary, ...]
    active: int | None


@dataclass(frozen=True, slots=True, kw_only=True)
class Activated:
    ref: str
    previous: int | None
    changed: bool
    """False when the version was already active (nothing written)."""


@dataclass(frozen=True, slots=True, kw_only=True)
class Deactivated:
    graph_id: str
    previous: int | None
    """The version that was active; None when the graph was already offline."""
    changed: bool
    """False when the graph had no active version (nothing written)."""
    open_traversals: int
    """Open traversals pinned to `previous`; they finish on it."""
    notes: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True, kw_only=True)
class Retired:
    ref: str
    open_traversals: int
    """Open traversals still pinned to the version; they finish on it."""


class GraphLifecycle:
    def __init__(
        self,
        *,
        uow_factory: UnitOfWorkFactory,
        clock: Clock,
        ids: IdGenerator,
        notifier: GraphChangeNotifier,
        tenant_id: str,
        pinned: Collection[GraphRef] = (),
    ) -> None:
        """`pinned` are the versions the conversation layer starts by ref (the emergency and
        handoff graphs in settings): they can never be retired."""
        self._uow_factory = uow_factory
        self._clock = clock
        self._ids = ids
        self._notifier = notifier
        self._tenant_id = tenant_id
        self._pinned = frozenset(pinned)

    async def list_graphs(self) -> list[GraphSummary]:
        """Every stored graph id with its versions and active version, by graph id."""
        async with self._uow_factory() as uow:
            rows = await self._all_versions(uow)
            pointers = {p.graph_id: p for p in await self._all_active(uow)}
        by_id: dict[str, list[PublishedGraph]] = {}
        for row in rows:
            by_id.setdefault(row.graph_id, []).append(row)
        return [
            _summary(graph_id, versions, pointers.get(graph_id))
            for graph_id, versions in sorted(by_id.items())
        ]

    async def activate(self, ref: GraphRef, *, actor: str) -> Activated | Refused | Missing:
        """Point new traversals of `ref.id` at `ref.version`. Refused (`INTENT_CLASH`) when
        another graph's active version declares one of its intents."""
        async with self._uow_factory() as uow:
            row = await uow.graphs.get(self._tenant_id, ref.id, ref.version)
            if row is None:
                return Missing(f"{ref} is not stored")
            refused = _activation_refusal(ref, row)
            if refused is not None:
                return refused
            # Under the tenant's activation lock: the pointer and the intents read below
            # cannot change until this unit of work ends.
            refused = await lock_and_check_intents(
                uow,
                self._tenant_id,
                ref=str(ref),
                graph_id=ref.id,
                intents=declared_intents(row.spec),
            )
            if refused is not None:
                return refused
            current = await uow.active_graphs.get(self._tenant_id, ref.id)
            previous = current.version if current is not None else None
            if previous == ref.version:
                return Activated(ref=str(ref), previous=previous, changed=False)
            try:
                await uow.active_graphs.set(
                    self._tenant_id, ref.id, ref.version, now=self._clock.now(), by=actor
                )
            except ConcurrencyConflict:
                return Refused(f"{ref} was retired meanwhile; retired versions stay inactive")
            await self._event(uow, ref, GraphEventKind.ACTIVATED, actor, previous=previous)
            await uow.commit()
        await announce_change(self._notifier)
        return Activated(ref=str(ref), previous=previous, changed=True)

    async def deactivate(self, graph_id: str, *, actor: str) -> Deactivated | Refused | Missing:
        """Take `graph_id` offline: remove its active pointer, so routing stops
        offering its intents. Nothing else changes: its versions stay stored and activatable,
        and open traversals finish on their pinned versions. Idempotent: a graph that is
        already offline answers `changed=False`. Refused for a subgraph (it never has an
        active version: callers pin `id@version`)."""
        async with self._uow_factory() as uow:
            kind = await self._stored_kind(uow, graph_id)
            if kind is None:
                return Missing(f"{graph_id} has no stored version")
            if kind is not GraphKindName.ROOT:
                return Refused(
                    f"{graph_id} is a subgraph; subgraphs have no active version to take "
                    "offline (callers pin id@version)",
                    RefusalCode.NOT_ACTIVATABLE,
                )
            # The activation lock serializes this with every other pointer move of the tenant.
            locked = await lock_active_set(uow, self._tenant_id)
            if locked is not None:
                return locked
            removed = await uow.active_graphs.clear(self._tenant_id, graph_id)
            if removed is None:
                return Deactivated(
                    graph_id=graph_id, previous=None, changed=False, open_traversals=0
                )
            ref = GraphRef(graph_id, removed.version)
            pinned = await uow.traversals.count_open_pinned(self._tenant_id, ref.id, ref.version)
            await self._event(uow, ref, GraphEventKind.DEACTIVATED, actor, open_traversals=pinned)
            await uow.commit()
        await announce_change(self._notifier)
        return Deactivated(
            graph_id=graph_id,
            previous=ref.version,
            changed=True,
            open_traversals=pinned,
            notes=self._offline_notes(graph_id),
        )

    async def retire(self, ref: GraphRef, *, actor: str) -> Retired | Refused | Missing:
        """Retire `ref`: it can never be activated again; pinned traversals finish on it."""
        if ref in self._pinned:
            return Refused(
                f"{ref} is pinned in settings as a special graph (RE_CONVERSATION__"
                "EMERGENCY_GRAPH / HANDOFF_GRAPH); pin another version there first",
                RefusalCode.PINNED_IN_SETTINGS,
            )
        async with self._uow_factory() as uow:
            row = await uow.graphs.get(self._tenant_id, ref.id, ref.version)
            if row is None:
                return Missing(f"{ref} is not stored")
            if row.status is GraphStatus.RETIRED:
                return Refused(f"{ref} is already retired")
            current = await uow.active_graphs.get(self._tenant_id, ref.id)
            if current is not None and current.version == ref.version:
                return Refused(
                    f"{ref} is the active version; activate another version of {ref.id} first"
                )
            pinned = await uow.traversals.count_open_pinned(self._tenant_id, ref.id, ref.version)
            try:
                await uow.graphs.retire(
                    self._tenant_id, ref.id, ref.version, now=self._clock.now(), by=actor
                )
            except ConcurrencyConflict:
                return Refused(f"{ref} is already retired")
            # Read the pointer again after `retire`: it waited for any concurrent `set` of this
            # version (share lock), so a pointer committed meanwhile is visible now. Returning
            # without a commit rolls the retire back.
            current = await uow.active_graphs.get(self._tenant_id, ref.id)
            if current is not None and current.version == ref.version:
                return Refused(f"{ref} was activated meanwhile; it stays published")
            await self._event(uow, ref, GraphEventKind.RETIRED, actor, open_traversals=pinned)
            await uow.commit()
        await announce_change(self._notifier)
        return Retired(ref=str(ref), open_traversals=pinned)

    async def _stored_kind(self, uow: UnitOfWork, graph_id: str) -> GraphKindName | None:
        """The kind of `graph_id`'s latest stored version; None when none is stored."""
        latest = await uow.graphs.next_version(self._tenant_id, graph_id) - 1
        if latest < 1:
            return None
        row = await uow.graphs.get(self._tenant_id, graph_id, latest)
        return row.kind if row is not None else None

    def _offline_notes(self, graph_id: str) -> tuple[str, ...]:
        pinned = sorted(str(ref) for ref in self._pinned if ref.id == graph_id)
        if not pinned:
            return ()
        return (
            f"{', '.join(pinned)} is pinned in settings as a special graph (RE_CONVERSATION__"
            "EMERGENCY_GRAPH / HANDOFF_GRAPH): the conversation layer still starts it by ref; "
            "only routing by intent stops",
        )

    async def _all_versions(self, uow: UnitOfWork) -> list[PublishedGraph]:
        rows: list[PublishedGraph] = []
        after: Cursor | None = None
        while True:
            page = await uow.graphs.list_resolvable(self._tenant_id, limit=PAGE_SIZE, after=after)
            rows.extend(page.items)
            if page.next_cursor is None:
                return rows
            after = page.next_cursor

    async def _all_active(self, uow: UnitOfWork) -> list[ActiveVersion]:
        pointers: list[ActiveVersion] = []
        after: Cursor | None = None
        while True:
            page = await uow.active_graphs.list_active(
                self._tenant_id, limit=PAGE_SIZE, after=after
            )
            pointers.extend(page.items)
            if page.next_cursor is None:
                return pointers
            after = page.next_cursor

    async def _event(
        self,
        uow: UnitOfWork,
        ref: GraphRef,
        kind: GraphEventKind,
        actor: str,
        **details: JsonValue,
    ) -> None:
        await uow.graph_events.append(
            GraphEvent(
                event_id=self._ids.new(),
                tenant_id=self._tenant_id,
                graph_id=ref.id,
                version=ref.version,
                kind=kind,
                actor=actor,
                at=self._clock.now(),
                details=details,
            )
        )


def _activation_refusal(ref: GraphRef, row: PublishedGraph) -> Refused | None:
    if row.kind is not GraphKindName.ROOT:
        return Refused(
            f"{ref} is a subgraph; subgraphs have no active version (callers pin id@version)"
        )
    if row.status is not GraphStatus.PUBLISHED:
        return Refused(f"{ref} is retired; a retired version can never be active again")
    return None


def _summary(
    graph_id: str, versions: list[PublishedGraph], active: ActiveVersion | None
) -> GraphSummary:
    latest = max(versions, key=lambda row: row.version)
    header = latest.spec.get("graph")
    title = header.get("title") if isinstance(header, dict) else None
    return GraphSummary(
        graph_id=graph_id,
        kind=latest.kind,
        title=title if isinstance(title, str) else graph_id,
        versions=tuple(
            VersionSummary(
                version=row.version,
                status=row.status,
                published_at=row.published_at,
                published_by=row.published_by,
                note=row.note,
            )
            for row in sorted(versions, key=lambda row: row.version)
        ),
        active=active.version if active is not None else None,
    )
