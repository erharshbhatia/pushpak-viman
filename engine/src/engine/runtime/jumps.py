"""Where a jump back to a menu lands, and where the pending question is asked
afresh.

A jump never starts a part of a workflow directly: it lands only on a menu the run already
asked in this run. When the menu's frame is still on the stack the run moves back to the menu
itself; when the run has since returned from the subgraph that asked it, the run moves back to
the call of that subgraph in the nearest frame still on the stack, and walks forward from
there through every node again (sign-in, account choice and status checks run as authored).

Pure: works on the frames and the visit log only.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from engine.domain.outcome import NeedInput
from engine.domain.traversal import Frame
from engine.domain.visit import NodeVisit, VisitStatus

MENU_NODE_TYPE = "CHOOSE"
WRITE_NODE_TYPE = "ACT"


@dataclass(frozen=True, slots=True, kw_only=True)
class Landing:
    depth: int
    """The frame the run moves back to (frames above it are left)."""
    node_id: str
    """The menu itself, or the call of the subgraph that asked it."""
    fresh: frozenset[str] = frozenset()
    """The nodes of the landing frame visited from the landing on: moving back
    starts them afresh, so their counts of attempts start again (a question re-entered after
    the customer changed an earlier answer is asked with its first wording)."""


@dataclass(frozen=True, slots=True, kw_only=True)
class VisitedMenu:
    """A menu the run asked, as it was asked, and where a jump back to it lands."""

    graph_id: str
    graph_version: int
    node_id: str
    question: NeedInput
    landing: Landing
    chosen: str | None = None
    """The option the customer took there, when recorded."""

    @property
    def key(self) -> str:
        return f"{self.graph_id}/{self.node_id}"


def landing(frames: Sequence[Frame], visits: Sequence[NodeVisit], index: int) -> Landing | None:
    """Where a jump back to the menu asked at `visits[index]` lands, or None when no frame
    it ran in (or a caller of it) is still on the stack."""
    asked = visits[index]
    later = visits[index + 1 :]
    depth = min((v.frame_depth for v in later), default=asked.frame_depth)
    depth = min(depth, asked.frame_depth)
    if depth >= len(frames):
        return None
    graph_id = frames[depth].graph_id
    fresh = frozenset(
        v.node_id for v in visits[index:] if v.frame_depth == depth and v.graph_id == graph_id
    )
    if depth == asked.frame_depth:
        if graph_id != asked.graph_id:
            return None
        return Landing(depth=depth, node_id=asked.node_id, fresh=fresh)
    # The subgraph that asked it has returned: the first visit at `depth` afterwards is the
    # call that received its return.
    call = next((v for v in later if v.frame_depth == depth), None)
    if call is None or graph_id != call.graph_id:
        return None
    return Landing(depth=depth, node_id=call.node_id, fresh=fresh)


def visited_menus(frames: Sequence[Frame], visits: Sequence[NodeVisit]) -> tuple[VisitedMenu, ...]:
    """Every menu the run asked (the latest asking of each), with where a jump lands; the
    question on screen (the last visit) is not one."""
    found: dict[str, VisitedMenu] = {}
    ordered = sorted(visits, key=lambda v: v.visit_seq)
    for index, visit in enumerate(ordered[:-1]):
        if visit.node_type != MENU_NODE_TYPE or visit.status is not VisitStatus.YIELDED:
            continue
        raw = visit.result.get("question")
        if not isinstance(raw, dict):
            continue
        place = landing(frames, ordered, index)
        if place is None:
            continue
        chosen = next(
            (
                v.result.get("output")
                for v in ordered[index + 1 :]
                if v.node_id == visit.node_id
                and v.frame_depth == visit.frame_depth
                and v.status is VisitStatus.COMPLETED
            ),
            None,
        )
        menu = VisitedMenu(
            graph_id=visit.graph_id,
            graph_version=visit.graph_version,
            node_id=visit.node_id,
            question=NeedInput.model_validate(raw),
            landing=place,
            chosen=chosen if isinstance(chosen, str) else None,
        )
        found.pop(menu.key, None)
        found[menu.key] = menu
    return tuple(found.values())


def previous_question(frames: Sequence[Frame], visits: Sequence[NodeVisit]) -> VisitedMenu | None:
    """The question the run asked last before the
    pending one (the last visit), with where a move back to it lands; any question node, not
    only menus. None when there is none, when its frame (or a caller) left the stack, or when
    a write completed after it: going back never passes a completed write."""
    ordered = sorted(visits, key=lambda v: v.visit_seq)
    if not ordered:
        return None
    pending = ordered[-1]
    for index in range(len(ordered) - 2, -1, -1):
        visit = ordered[index]
        if visit.node_type == WRITE_NODE_TYPE and visit.status is VisitStatus.COMPLETED:
            return None
        raw = visit.result.get("question")
        if visit.status is not VisitStatus.YIELDED or not isinstance(raw, dict):
            continue
        if (visit.graph_id, visit.node_id) == (pending.graph_id, pending.node_id):
            continue
        place = landing(frames, ordered, index)
        if place is None:
            return None
        return VisitedMenu(
            graph_id=visit.graph_id,
            graph_version=visit.graph_version,
            node_id=visit.node_id,
            question=NeedInput.model_validate(raw),
            landing=place,
        )
    return None


def pending_question(frames: Sequence[Frame], visits: Sequence[NodeVisit]) -> VisitedMenu | None:
    """The question the run waits at (the last visit),
    with a landing on that question itself in its own frame, visited afresh: its count of
    attempts starts again, so the node asks as on its first visit (and offers a value placed
    for it, `engine.nodes.prefill.placed_prefill`). None when the run is not asking, or when
    the question's frame is not the top of the stack."""
    ordered = sorted(visits, key=lambda v: v.visit_seq)
    if not ordered:
        return None
    pending = ordered[-1]
    raw = pending.result.get("question")
    depth = pending.frame_depth
    if (
        pending.status is not VisitStatus.YIELDED
        or not isinstance(raw, dict)
        or depth != len(frames) - 1
        or frames[depth].graph_id != pending.graph_id
    ):
        return None
    return VisitedMenu(
        graph_id=pending.graph_id,
        graph_version=pending.graph_version,
        node_id=pending.node_id,
        question=NeedInput.model_validate(raw),
        landing=Landing(depth=depth, node_id=pending.node_id, fresh=frozenset({pending.node_id})),
    )
