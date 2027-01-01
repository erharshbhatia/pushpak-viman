"""Bounded path enumeration over a graph and its pinned frames."""

from collections import deque
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, replace
from hashlib import sha256

from engine.domain.coverage import CoverageCriterion, CoveragePath, EdgeDriver, EdgeRef, PathStep
from engine.graph.analysis.algorithms import cyclic_components
from engine.graph.analysis.constraints import edge_constraints
from engine.graph.analysis.dataflow import RouteEdge
from engine.graph.analysis.drivers import classify_edge
from engine.graph.compiled import CompiledGraph, CompiledNode, GraphRef

DEFAULT_MAX_PATHS = 50
MAX_PATHS = 1000
MAX_LOOP_UNROLL = 10


@dataclass(frozen=True, slots=True)
class _Frame:
    graph: CompiledGraph
    prefix: str
    node: str
    trail: tuple[str, ...] = ()
    loops: tuple[str, ...] = ()
    history: tuple[RouteEdge, ...] = ()


@dataclass(frozen=True, slots=True)
class _Walk:
    frames: tuple[_Frame, ...]
    nodes: tuple[str, ...] = ()
    steps: tuple[PathStep, ...] = ()
    returning: tuple[str, frozenset[str]] | None = None


def enumerate_paths(
    graph: CompiledGraph,
    criterion: CoverageCriterion = CoverageCriterion.EDGES,
    *,
    k: int = 1,
    max_paths: int = DEFAULT_MAX_PATHS,
    subgraphs: Mapping[GraphRef, CompiledGraph] | None = None,
) -> list[CoveragePath]:
    return plan_paths(graph, criterion, k=k, max_paths=max_paths, subgraphs=subgraphs)[0]


def plan_paths(
    graph: CompiledGraph,
    criterion: CoverageCriterion = CoverageCriterion.EDGES,
    *,
    k: int = 1,
    max_paths: int = DEFAULT_MAX_PATHS,
    subgraphs: Mapping[GraphRef, CompiledGraph] | None = None,
) -> tuple[list[CoveragePath], bool]:
    """List complete bounded routes; EDGES retains only routes that add an edge.

    SIMPLE_PATHS lists distinct bounded routes, without the edge-selection filter.
    A cycle closes when a node on the current frame's trail is re-entered.
    """
    if not 0 <= k <= MAX_LOOP_UNROLL or not 0 <= max_paths <= MAX_PATHS:
        raise ValueError("path or loop limit outside the supported range")
    if graph.entry not in graph.nodes:
        return [], False
    dependencies = subgraphs or {}
    edges, _, reverse = _topology(graph, dependencies)
    uncovered = set(edges)
    components = {g.ref: _components(g) for g in (*dependencies.values(), graph)}
    paths: list[CoveragePath] = []
    seen: set[str] = set()
    candidates: Iterable[tuple[_Walk, str | None]]
    if criterion is CoverageCriterion.EDGES:
        candidates = _edge_walks(graph, k, dependencies, components, uncovered, edges, reverse)
    else:
        candidates = _walks(graph, k, dependencies, components)
    for walk, outcome in candidates:
        ids = tuple(step.edge.id for step in walk.steps)
        path_id = sha256(repr((graph.id, ids, walk.nodes, outcome)).encode()).hexdigest()[:20]
        if path_id in seen:
            continue
        if len(paths) == max_paths:
            return paths, True
        seen.add(path_id)
        uncovered.difference_update(ids)
        intent = graph.spec.intents[0] if graph.spec.intents else None
        paths.append(
            CoveragePath(
                path_id, criterion, walk.steps, walk.nodes, outcome, intent.id if intent else None
            )
        )
        if criterion is CoverageCriterion.EDGES and not uncovered:
            break
    return paths, False


def coverage_inventory(
    graph: CompiledGraph, *, subgraphs: Mapping[GraphRef, CompiledGraph] | None = None
) -> tuple[set[str], set[str]]:
    """All structurally reachable edges and nodes, independent of the path cap."""
    edges, nodes, _ = _topology(graph, subgraphs or {})
    return set(edges), nodes


def _topology(
    graph: CompiledGraph, subgraphs: Mapping[GraphRef, CompiledGraph]
) -> tuple[dict[str, EdgeRef], set[str], dict[str, set[str]]]:
    edges: dict[str, EdgeRef] = {}
    nodes: set[str] = set()
    reverse: dict[str, set[str]] = {}
    callers: dict[str, set[str]] = {}
    sinks: dict[str, set[str]] = {}
    pending = [(graph, "", graph.entry, frozenset({graph.ref}))]
    visited: set[tuple[GraphRef, str, str, frozenset[GraphRef]]] = set()
    while pending:
        current, prefix, node_id, parents = pending.pop()
        key = (current.ref, prefix, node_id, parents)
        if key in visited or node_id not in current.nodes:
            continue
        visited.add(key)
        node = current.node(node_id)
        source = f"{prefix}{node_id}"
        nodes.add(source)
        reverse.setdefault(source, set())
        for label, target, _ in _targets(node):
            if target in current.nodes:
                edge = EdgeRef(source, f"{prefix}{target}", label)
                edges[edge.id] = edge
                reverse.setdefault(edge.target, set()).add(source)
                pending.append((current, prefix, target, parents))
        expiry = graph.on_prompt_expired
        if _uses_root_expiry(node) and expiry is not None and expiry in graph.nodes:
            edge = EdgeRef(source, expiry, "prompt_expiry")
            edges[edge.id] = edge
            reverse.setdefault(expiry, set()).add(source)
            pending.append((graph, "", expiry, frozenset({graph.ref})))
        child = _child(node, subgraphs)
        if child is not None and child.ref not in parents:
            child_prefix = f"{prefix}{child.id}/"
            reverse.setdefault(f"{child_prefix}{child.entry}", set()).add(source)
            callers.setdefault(child_prefix, set()).add(source)
            pending.append((child, child_prefix, child.entry, parents | {child.ref}))
        if node.spec.IS_SINK and prefix:
            sinks.setdefault(prefix, set()).add(source)
    for prefix, sources in callers.items():
        for source in sources:
            reverse[source].update(sinks.get(prefix, ()))
    return edges, nodes, reverse


def _edge_walks(
    root: CompiledGraph,
    k: int,
    subgraphs: Mapping[GraphRef, CompiledGraph],
    components: Mapping[GraphRef, Mapping[str, str]],
    uncovered: set[str],
    edges: Mapping[str, EdgeRef],
    reverse: Mapping[str, set[str]],
) -> Iterator[tuple[_Walk, str | None]]:
    if not edges:
        yield from _walks(root, k, subgraphs, components)
        return
    for edge_id, edge in sorted(edges.items()):
        if edge_id in uncovered:
            route = next(
                _walks(root, k, subgraphs, components, edge, _distances(edge.source, reverse)), None
            )
            if route is not None:
                yield route


def _distances(target: str, reverse: Mapping[str, set[str]]) -> dict[str, int]:
    distance = {target: 0}
    pending = deque([target])
    while pending:
        current = pending.popleft()
        for source in reverse.get(current, ()):
            if source not in distance:
                distance[source] = distance[current] + 1
                pending.append(source)
    return distance


def _walks(
    root: CompiledGraph,
    k: int,
    subgraphs: Mapping[GraphRef, CompiledGraph],
    components: Mapping[GraphRef, Mapping[str, str]],
    focus: EdgeRef | None = None,
    distance: Mapping[str, int] | None = None,
) -> Iterator[tuple[_Walk, str | None]]:
    distance = distance or {}
    searched: set[
        tuple[
            tuple[tuple[GraphRef, str, str, tuple[str, ...], tuple[str, ...]], ...],
            tuple[str, frozenset[str]] | None,
            bool,
        ]
    ] = set()
    pending = [_Walk((_Frame(root, "", root.entry),))]
    while pending:
        walk = pending.pop()
        frame = walk.frames[-1]
        node = frame.graph.node(frame.node)
        covered = focus is None or any(step.edge == focus for step in walk.steps)
        if focus is not None:
            if not covered and f"{frame.prefix}{frame.node}" not in distance:
                continue
            key = (
                tuple((f.graph.ref, f.prefix, f.node, f.trail, f.loops) for f in walk.frames),
                walk.returning,
                covered,
            )
            if key in searched:
                continue
            searched.add(key)
        if walk.returning is None:
            walk = replace(walk, nodes=(*walk.nodes, f"{frame.prefix}{frame.node}"))
            if node.spec.IS_SINK:
                completion = node.spec.completion()
                outcome = completion[0] if completion is not None else None
                if len(walk.frames) == 1 or outcome is None:
                    if covered:
                        yield walk, outcome
                else:
                    pending.append(replace(walk, frames=walk.frames[:-1], returning=completion))
                continue
            child = _child(node, subgraphs)
            if child is not None and all(child.ref != parent.graph.ref for parent in walk.frames):
                if child.entry in child.nodes:
                    pending.append(
                        replace(
                            walk,
                            frames=(
                                *walk.frames,
                                _Frame(child, f"{frame.prefix}{child.id}/", child.entry),
                            ),
                        )
                    )
                continue
        successors = _successors(walk, frame, node, root, components, k)
        if focus is not None:
            successors.sort(
                key=lambda candidate: (
                    not covered and candidate.steps[-1].edge != focus,
                    _drive_cost(candidate.steps[-1]),
                    distance.get(candidate.steps[-1].edge.target, len(distance))
                    if not covered
                    else 0,
                )
            )
        pending.extend(reversed(successors))


def _drive_cost(step: PathStep) -> tuple[bool, bool, bool, bool, bool, int]:
    return (
        step.driver is EdgeDriver.MODEL or step.edge.label == "attachment",
        step.driver is EdgeDriver.TOOL_ERROR,
        any(c.operator == "OPAQUE" for c in step.constraints),
        step.driver is EdgeDriver.BUTTON and step.button == "no",
        any(c.operator == "size==" and c.value == 0 for c in step.constraints),
        len(step.constraints),
    )


def _successors(
    walk: _Walk,
    frame: _Frame,
    node: CompiledNode,
    root: CompiledGraph,
    components: Mapping[GraphRef, Mapping[str, str]],
    k: int,
) -> list[_Walk]:
    successors = []
    for label, target, branch in _targets(node):
        if target not in frame.graph.nodes or (
            walk.returning is not None and label != walk.returning[0]
        ):
            continue
        moved = _move(frame, target, components[frame.graph.ref], k)
        if moved is None:
            continue
        returned_fields = walk.returning[1] if walk.returning is not None else None
        history = (*frame.history, RouteEdge(frame.node, label, returned_fields))
        edge = EdgeRef(f"{frame.prefix}{frame.node}", f"{frame.prefix}{target}", label)
        constraints = edge_constraints(frame.graph, node, label, branch, history)
        if frame.prefix:
            constraints = tuple(
                replace(c, writer_node=f"{frame.prefix}{c.writer_node}") if c.writer_node else c
                for c in constraints
            )
        successors.append(
            _Walk(
                (*walk.frames[:-1], replace(moved, history=history)),
                walk.nodes,
                (
                    *walk.steps,
                    replace(
                        classify_edge(node, edge, constraints=constraints),
                        constraints=constraints,
                        returned_fields=returned_fields,
                    ),
                ),
            )
        )
    expiry = root.on_prompt_expired
    if _uses_root_expiry(node) and expiry is not None and expiry in root.nodes:
        moved_root = _move(walk.frames[0], expiry, components[root.ref], k)
        if moved_root is not None:
            edge = EdgeRef(f"{frame.prefix}{frame.node}", expiry, "prompt_expiry")
            successors.append(
                _Walk((moved_root,), walk.nodes, (*walk.steps, classify_edge(node, edge)))
            )
    return successors


def _move(frame: _Frame, target: str, components: Mapping[str, str], k: int) -> _Frame | None:
    same_component = components.get(target, target) == components.get(frame.node, frame.node)
    trail = (*frame.trail, frame.node) if same_component else ()
    loops = frame.loops
    if target in trail:
        component = components.get(target, target)
        if loops.count(component) >= k:
            return None
        trail = trail[: trail.index(target)]
        loops = (*loops, component)
    return replace(frame, node=target, trail=trail, loops=loops)


def _components(graph: CompiledGraph) -> dict[str, str]:
    adjacency = {
        node_id: node.successors() & graph.nodes.keys() for node_id, node in graph.nodes.items()
    }
    expiry = graph.on_prompt_expired
    if expiry is not None and expiry in graph.nodes:
        for node_id, node in graph.nodes.items():
            if _uses_root_expiry(node) or node.spec.subgraph_ref() is not None:
                adjacency[node_id] |= {expiry}
    return {node: min(group) for group in cyclic_components(adjacency) for node in group}


def _targets(node: CompiledNode) -> Iterator[tuple[str, str, int]]:
    for label, edge in sorted(node.edges.items()):
        for index, branch in enumerate(edge.branches):
            yield label, branch.target, index


def _uses_root_expiry(node: CompiledNode) -> bool:
    return node.spec.ASKS_QUESTION and "timeout" not in node.edges


def _child(node: CompiledNode, subgraphs: Mapping[GraphRef, CompiledGraph]) -> CompiledGraph | None:
    site = node.spec.subgraph_ref()
    ref = GraphRef.parse(site.ref) if site is not None else None
    return subgraphs.get(ref) if ref is not None else None
