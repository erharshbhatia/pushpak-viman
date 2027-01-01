"""The stored graphs an isolated world needs: shared by scenario checks and preview
sessions, so "the check passed" and "it worked in preview" mean the same world.

A world holds:
- the root graphs it routes to (the live active pointers, with the candidate's own graph id
  taken out or replaced by the caller);
- the graphs the conversation layer starts by pinned ref (emergency, handoff: settings);
- every subgraph version any of these call, transitively.

`collect_world` reads them in the caller's unit of work and writes nothing. Refs the caller
provides itself (a draft installed as `id@install_version`, a generated harness root) are
never read from the store. A ref that is not stored is reported in `missing`: the world's
loader then reports its caller as broken.

`leave_out_clashes` is the preview rule for intents: an active root that
declares one of the target's intents is left out of the world, so the target always wins.
"""

from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass

from engine.application.builder.activation import declared_intents
from engine.domain.graph_record import PublishedGraph
from engine.domain.values import JsonValue
from engine.graph.compiled import GraphRef
from engine.graph.positions import SourceMap
from engine.graph.spec.graph import parse_graph_spec
from engine.persistence.ports.results import Cursor
from engine.persistence.ports.uow import UnitOfWork

PAGE_SIZE = 100


@dataclass(frozen=True, slots=True, kw_only=True)
class WorldRows:
    """The stored rows a world needs (sorted by ref) and the refs that are not stored."""

    rows: tuple[PublishedGraph, ...]
    missing: tuple[GraphRef, ...] = ()


@dataclass(frozen=True, slots=True, kw_only=True)
class WorldPointers:
    """A world's active pointers, and what was left out to make them."""

    active: Mapping[str, int]
    notes: tuple[str, ...] = ()


async def live_active(uow: UnitOfWork, tenant_id: str) -> dict[str, int]:
    """Every live active pointer of `tenant_id` (graph id → version). Read-only."""
    pointers: dict[str, int] = {}
    after: Cursor | None = None
    while True:
        page = await uow.active_graphs.list_active(tenant_id, limit=PAGE_SIZE, after=after)
        pointers.update({p.graph_id: p.version for p in page.items})
        if page.next_cursor is None:
            return pointers
        after = page.next_cursor


async def collect_world(
    uow: UnitOfWork,
    tenant_id: str,
    *,
    active: Mapping[str, int],
    pinned: Sequence[GraphRef] = (),
    seeds: Iterable[GraphRef] = (),
    provided: Collection[GraphRef] = (),
) -> WorldRows:
    """The rows of the roots in `active`, the `pinned` graphs, the `seeds` (the subgraphs a
    provided candidate calls), and every subgraph version they call, transitively. Refs in
    `provided` are skipped: the caller supplies those rows. Read-only."""
    pending: list[GraphRef] = [
        *(GraphRef(graph_id, version) for graph_id, version in sorted(active.items())),
        *pinned,
        *sorted(seeds),
    ]
    rows: dict[GraphRef, PublishedGraph] = {}
    missing: set[GraphRef] = set()
    while pending:
        ref = pending.pop(0)
        if ref in provided or ref in rows or ref in missing:
            continue
        row = await uow.graphs.get(tenant_id, ref.id, ref.version)
        if row is None:
            missing.add(ref)
            continue
        rows[ref] = row
        pending.extend(sorted(subgraph_refs(row.spec)))
    return WorldRows(rows=tuple(rows[ref] for ref in sorted(rows)), missing=tuple(sorted(missing)))


async def leave_out_clashes(
    uow: UnitOfWork,
    tenant_id: str,
    *,
    active: Mapping[str, int],
    target: str,
    intents: Collection[str],
) -> WorldPointers:
    """`active` without the roots (other than `target`'s graph id) that declare one of
    `intents`, with a note naming each one left out. Read-only."""
    kept: dict[str, int] = {}
    notes: list[str] = []
    for graph_id, version in sorted(active.items()):
        if graph_id == target or not intents:
            kept[graph_id] = version
            continue
        row = await uow.graphs.get(tenant_id, graph_id, version)
        shared = sorted(set(declared_intents(row.spec)) & set(intents)) if row else []
        if shared:
            notes.append(
                f"{graph_id}@{version} left out of this world: it declares "
                f"{', '.join(shared)}, which the target serves"
            )
            continue
        kept[graph_id] = version
    return WorldPointers(active=kept, notes=tuple(notes))


def subgraph_refs(spec: Mapping[str, JsonValue]) -> frozenset[GraphRef]:
    """The `id@version`s the SUBGRAPH nodes of a stored or draft spec call; empty when the
    document does not parse (the world then reports it)."""
    parsed = parse_graph_spec(spec, SourceMap.empty("world"))
    if isinstance(parsed, list):
        return frozenset()
    refs: set[GraphRef] = set()
    for node in parsed.nodes.values():
        site = node.subgraph_ref()
        ref = GraphRef.parse(site.ref) if site is not None else None
        if ref is not None:
            refs.add(ref)
    return frozenset(refs)
