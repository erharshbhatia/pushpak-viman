"""`TraversalView`: the read model `GraphRuntime.get` returns."""

from engine.domain.traversal import Traversal
from engine.runtime.port import FrameView, TraversalView, WaitView


def traversal_view(traversal: Traversal) -> TraversalView:
    wait = traversal.wait
    return TraversalView(
        traversal_id=traversal.id,
        case_id=traversal.case_id,
        graph=f"{traversal.graph_id}@{traversal.graph_version}",
        status=traversal.status,
        frames=tuple(
            FrameView(graph=f"{f.graph_id}@{f.graph_version}", cursor=f.cursor)
            for f in traversal.frames
        ),
        version=traversal.version,
        created_at=traversal.created_at,
        updated_at=traversal.updated_at,
        pending_question=traversal.prompt.question if traversal.prompt is not None else None,
        wait=WaitView(
            node_id=wait.node_id,
            kind=wait.kind,
            event_source=wait.event_source,
            deadline_at=wait.deadline_at,
        )
        if wait is not None
        else None,
        outcome=traversal.outcome,
        completed_at=traversal.completed_at,
    )
