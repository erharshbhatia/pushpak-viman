"""Starting a traversal: the new row, and checking the stored graph versions it will run."""

from collections.abc import Mapping
from datetime import datetime

from engine.domain.facts import Fact
from engine.domain.traversal import Frame, Traversal, TraversalId, TraversalStatus
from engine.graph.compiled import CompiledGraph
from engine.graph.positions import SourceMap
from engine.graph.registry import GraphVersionConflict
from engine.graph.spec.graph import parse_graph_spec
from engine.persistence.ports.results import Existing
from engine.persistence.ports.uow import UnitOfWork
from engine.runtime.graphs import GraphSource, published_graph, spec_fingerprint
from engine.runtime.port import StartRequest
from engine.runtime.start_inputs import (
    StartInputProblem,
    StartInputRejected,
    check_start_input,
)


def new_traversal(
    graph: CompiledGraph,
    request: StartRequest,
    *,
    traversal_id: TraversalId,
    now: datetime,
    tenant_id: str,
    owner: str,
    lease_until: datetime,
) -> Traversal:
    """A `RUNNING` traversal at the graph's entry node, leased to `owner`.

    A root graph takes `inputs` as initial `ctx` facts. A subgraph may be started directly
    (e.g. a handoff graph the conversation manager starts on a human request): `inputs` are
    its interface inputs, and its `COMPLETE` outcome becomes the traversal's outcome. It has
    no `defaults`, so its questions expire after the runtime default and, without a
    `timeout` edge of their own, fail the traversal `PROMPT_EXPIRED`.

    A root graph's inputs are start inputs: each must land in a slot the graph
    accepts (any declared slot when it declares no `accepts`) and pass `check_start_input`;
    otherwise `StartInputRejected` is raised and nothing is written."""
    ctx, inputs = (
        (_start_inputs(graph, request.inputs, now=now), {})
        if graph.is_root
        else ({}, _interface(graph, request.inputs))
    )
    frame = Frame(
        graph_id=graph.id, graph_version=graph.version, cursor=graph.entry, ctx=ctx, inputs=inputs
    )
    return Traversal(
        id=traversal_id,
        tenant_id=tenant_id,
        case_id=request.case_id,
        graph_id=graph.id,
        graph_version=graph.version,
        status=TraversalStatus.RUNNING,
        frames=(frame,),
        version=1,
        created_at=now,
        updated_at=now,
        origin_conversation_id=request.origin_conversation_id,
        lease_owner=owner,
        lease_expires_at=lease_until,
        active_turn=request.turn,
        last_input_turn_id=request.turn.id if request.turn is not None else None,
    )


def _start_inputs(
    graph: CompiledGraph, inputs: Mapping[str, Fact], *, now: datetime
) -> dict[str, Fact]:
    spec = graph.spec
    allowed = set(spec.accepted_slots().values()) if spec.accepts else set(spec.context)
    checked: dict[str, Fact] = {}
    problems: dict[str, StartInputProblem] = {}
    for slot_name, fact in inputs.items():
        slot = spec.context.get(slot_name)
        if slot is None or slot_name not in allowed:
            problems[slot_name] = StartInputProblem.NOT_ACCEPTED
            continue
        entered = check_start_input(slot, fact, types=graph.local_types, now=now)
        if isinstance(entered, StartInputProblem):
            problems[slot_name] = entered
        else:
            checked[slot_name] = entered
    if problems:
        raise StartInputRejected(str(graph.ref), problems)
    return checked


def _interface(graph: CompiledGraph, inputs: Mapping[str, Fact]) -> dict[str, Fact]:
    declared = graph.spec.interface.inputs if graph.spec.interface is not None else {}
    unknown = sorted(set(inputs) - set(declared))
    missing = sorted(n for n, field in declared.items() if field.required and n not in inputs)
    if unknown or missing:
        raise ValueError(f"{graph.ref} inputs: unknown {unknown}, missing {missing}")
    return dict(inputs)


async def publish_graph_tree(
    uow: UnitOfWork,
    graphs: GraphSource,
    root: CompiledGraph,
    *,
    tenant_id: str,
    now: datetime,
    published_by: str,
) -> None:
    """Check that the root graph and every subgraph it reaches are stored published versions
    with this content, inserting any that are missing (the `traversal` row's foreign key).

    A graph loaded from the database carries its row's checksum: it only has to
    find that row with that checksum, and its spec is never dumped again, so an engine release
    that adds a defaulted field cannot make every start fail. A graph a test or tool registered
    directly is inserted, or compared by `spec_fingerprint` with the stored row. Different
    content under a stored `id@version` raises `GraphVersionConflict` and nothing is written:
    published versions are immutable."""
    seen: set[str] = set()
    pending = [root]
    while pending:
        graph = pending.pop()
        if str(graph.ref) in seen:
            continue
        seen.add(str(graph.ref))
        stored = graphs.stored_checksum(graph.ref)
        if stored is not None:
            await _require_stored(uow, graph, tenant_id=tenant_id, checksum=stored)
        else:
            await _publish_direct(
                uow, graph, tenant_id=tenant_id, now=now, published_by=published_by
            )
        pending.extend(graphs.require(ref) for ref in graph.subgraph_refs())


async def _require_stored(
    uow: UnitOfWork, graph: CompiledGraph, *, tenant_id: str, checksum: str
) -> None:
    row = await uow.graphs.get(tenant_id, graph.id, graph.version)
    if row is None:
        raise GraphVersionConflict(
            f"{graph.ref} was loaded from the database but is not stored for tenant {tenant_id}"
        )
    if row.checksum != checksum:
        raise GraphVersionConflict(
            f"{graph.ref} is stored with checksum {row.checksum[:12]}, not the loaded "
            f"{checksum[:12]}; published versions never change"
        )


async def _publish_direct(
    uow: UnitOfWork, graph: CompiledGraph, *, tenant_id: str, now: datetime, published_by: str
) -> None:
    row = published_graph(graph, tenant_id=tenant_id, now=now, published_by=published_by)
    result = await uow.graphs.publish(row)
    if not isinstance(result, Existing) or result.value.checksum == row.checksum:
        return
    stored = parse_graph_spec(result.value.spec, SourceMap.empty(f"db:{graph.ref}"))
    if isinstance(stored, list) or spec_fingerprint(stored) != spec_fingerprint(graph.spec):
        raise GraphVersionConflict(
            f"{graph.ref} was published with different content; bump the version"
        )
