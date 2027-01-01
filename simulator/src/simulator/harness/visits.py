"""Frame paths and resume edges from a traversal's frame stack and visit log.

A frame path names a node by the graph ids of the frames below the root, then the node id
(`identify_account/confirm_one`; a root node is just `confirm_pay`), graph-format §12.
"""

from collections.abc import Sequence

from engine.domain.coverage import EdgeRef
from engine.domain.traversal import Frame
from engine.domain.visit import NodeVisit, VisitStatus
from simulator.probe import PromptExpiry

_PAUSES = frozenset({VisitStatus.YIELDED, VisitStatus.WAITING})


def cursor_path(frames: Sequence[Frame]) -> str:
    """The cursor of a frame stack as a frame path."""
    return "/".join([*(frame.graph_id for frame in frames[1:]), frames[-1].cursor])


def visit_paths(visits: Sequence[NodeVisit]) -> list[str]:
    """Frame path of every visit, in visit order.

    A visit records only its own depth and graph, so the graphs of the frames below it are
    rebuilt from the visits before it: a visit at depth d runs in frame d, whose callers are
    the frames the latest shallower visits ran in."""
    stack: list[str] = []
    paths: list[str] = []
    for visit in visits:
        depth = visit.frame_depth
        del stack[depth:]
        stack.extend([""] * (depth - len(stack)))
        stack.append(visit.graph_id)
        paths.append("/".join([*stack[1:], visit.node_id]))
    return paths


def visit_edges(
    visits: Sequence[NodeVisit], *, graph_id: str | None = None, version: int | None = None
) -> list[str]:
    edges: list[str] = []
    candidate_depth: int | None = None
    for path, visit in zip(visit_paths(visits), visits, strict=True):
        if graph_id is not None:
            depth = visit.frame_depth
            if candidate_depth is None or depth <= candidate_depth:
                matched = visit.graph_id == graph_id and (
                    version is None or visit.graph_version == version
                )
                candidate_depth = depth if matched else None
            if candidate_depth is None:
                continue
            path = path.split("/", candidate_depth)[-1]
        if visit.edge_label is not None and visit.to_node_id is not None:
            prefix, separator, _ = path.rpartition("/")
            edges.append(EdgeRef(path, prefix + separator + visit.to_node_id, visit.edge_label).id)
        elif (candidate_depth is None or candidate_depth == 0) and (
            target := _expiry_destination(visit)
        ) is not None:
            edges.append(EdgeRef(path, target, "prompt_expiry").id)
    return edges


def _expiry_destination(visit: NodeVisit) -> str | None:
    target = visit.result.get("resume_at")
    return target if visit.result.get("expired") is True and isinstance(target, str) else None


def resume_edge(visits: Sequence[NodeVisit]) -> str | PromptExpiry | None:
    """Label of the edge by which the traversal last left a pause (`turn`, `timeout`,
    `hint.<source>`, an answer's label): the latest completed visit that directly follows a
    pause of the same node. This is the edge a scenario means by `last_edge`: the walk after
    it (to the next pause) follows ordinary `next` edges that carry no information."""
    edge: str | PromptExpiry | None = None
    previous: NodeVisit | None = None
    for visit in visits:
        if (target := _expiry_destination(visit)) is not None:
            edge = PromptExpiry(target)
        elif (
            previous is not None
            and previous.status in _PAUSES
            and visit.status is VisitStatus.COMPLETED
            and (visit.node_id, visit.frame_depth, visit.graph_id)
            == (previous.node_id, previous.frame_depth, previous.graph_id)
        ):
            edge = visit.edge_label
        previous = visit
    return edge
