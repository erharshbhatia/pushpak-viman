"""Pauses: finding the signal a pause accepts, expiring a question, describing a pause."""

from collections.abc import Callable, Sequence
from dataclasses import replace
from typing import Literal

from engine.domain.outcome import Completed, TraversalOutcome
from engine.domain.signal import SignalKind, StoredSignal
from engine.domain.timer import TimerPurpose
from engine.domain.traversal import Frame, Traversal, TraversalStatus
from engine.domain.values import JsonValue
from engine.domain.visit import VisitStatus
from engine.graph.compiled import CompiledGraph
from engine.runtime.checkpoints import Checkpoint, Effects
from engine.runtime.matching import matches_timer, preferred_signal
from engine.runtime.visit_effects import VisitFrame, closing_wait, end_checkpoint, waiting_outcome

TERMINAL: dict[TraversalStatus, Literal["COMPLETED", "FAILED", "CANCELLED"]] = {
    TraversalStatus.COMPLETED: "COMPLETED",
    TraversalStatus.FAILED: "FAILED",
    TraversalStatus.CANCELLED: "CANCELLED",
}


def expiry_signal(traversal: Traversal, mailbox: Sequence[StoredSignal]) -> StoredSignal | None:
    """The `TIMER_FIRED` signal of the pending question's own expiry timer, if it arrived."""
    prompt = traversal.prompt
    if prompt is None or prompt.timer_id is None:
        return None
    timer_id = prompt.timer_id
    return next((s for s in mailbox if matches_timer(s, timer_id)), None)


def wait_signal(traversal: Traversal, mailbox: Sequence[StoredSignal]) -> StoredSignal | None:
    """The oldest pending signal the open wait accepts; for a human wait, its task's release
    wins over a simultaneous SLA timer (a released task never takes `sla_breach`)."""
    wait = traversal.wait
    if wait is None:
        return None
    return preferred_signal(mailbox, wait)


def expire_to_root(at: VisitFrame, signal: StoredSignal | None, root: CompiledGraph) -> Checkpoint:
    """Pop every frame above the root and continue at `defaults.on_prompt_expired`; without one the
    traversal fails `PROMPT_EXPIRED`. The open wait, if any, is closed: the traversal leaves the
    place it was waiting from."""
    return leave_to_root(
        at,
        root,
        target=root.on_prompt_expired,
        field="on_prompt_expired",
        result={"expired": True},
        signal=signal,
        missing_reason="PROMPT_EXPIRED",
    )


def human_request_to_root(at: VisitFrame, root: CompiledGraph) -> Checkpoint:
    """A customer asked for a person and the root graph allows it: pop every
    frame above the root and continue at `defaults.on_human_request`, closing the pending
    question (and its expiry timer) or the open wait, as an expiry does."""
    return leave_to_root(
        at,
        root,
        target=root.on_human_request,
        field="on_human_request",
        result={"human_request": True},
        signal=None,
        missing_reason="HUMAN_REQUEST_NOT_ALLOWED",
    )


def leave_to_root(
    at: VisitFrame,
    root: CompiledGraph,
    *,
    target: str | None,
    field: str,
    result: dict[str, JsonValue],
    signal: StoredSignal | None,
    missing_reason: str,
) -> Checkpoint:
    """Leave the current pause for the root graph's `target` node: every frame above the root
    is popped, the prompt and wait are closed (and their timers cancelled). Without a target
    the traversal fails with `missing_reason`."""
    return leave_to_frame(
        at,
        0,
        root,
        target=target,
        field=f"defaults.{field}",
        result=result,
        signal=signal,
        missing_reason=missing_reason,
    )


def jump_to_menu(
    at: VisitFrame,
    depth: int,
    graph: CompiledGraph,
    node_id: str,
    *,
    fresh: frozenset[str] = frozenset(),
) -> Checkpoint:
    """Leave the pending question for a menu the run asked before (or the call
    of the subgraph that asked it) in frame `depth` (`runtime.jumps.landing`). The menu, and
    every node of the frame in `fresh` (visited from the landing on), is visited
    afresh: its count of attempts in the frame starts again."""
    return leave_to_frame(
        at,
        depth,
        graph,
        target=node_id,
        field="jump",
        result={"jump": True},
        signal=None,
        missing_reason="JUMP_TARGET_MISSING",
        fresh=frozenset({node_id, *fresh}),
    )


def leave_to_frame(
    at: VisitFrame,
    depth: int,
    graph: CompiledGraph,
    *,
    target: str | None,
    field: str,
    result: dict[str, JsonValue],
    signal: StoredSignal | None,
    missing_reason: str,
    fresh: frozenset[str] = frozenset(),
) -> Checkpoint:
    """Leave the current pause for `target` in frame `depth` (whose graph is `graph`): every
    frame above it is popped, the prompt and wait are closed (and their timers cancelled).
    Without a target the traversal fails with `missing_reason`. `fresh`: the nodes whose
    attempt counts in the frame are reset."""
    traversal = at.traversal
    consumed = (signal,) if signal is not None else ()
    if target is None:
        return end_checkpoint(
            at,
            traversal,
            at.now,
            status=TraversalStatus.FAILED,
            reason=missing_reason,
            consume=consumed,
        )
    if target not in graph.nodes or depth >= len(traversal.frames):
        # Only an unvalidated root graph names a missing node here (V017, V038): a draft run
        # in a preview. Stop instead of moving the cursor off the graph.
        return end_checkpoint(
            at,
            traversal,
            at.now,
            status=TraversalStatus.FAILED,
            reason=f"{field} names missing node '{target}'",
            consume=consumed,
        )
    close, cancel = closing_wait(traversal)
    kept = traversal.frames[depth]
    attempts = {k: v for k, v in kept.attempts.items() if k not in fresh}
    landed = replace(kept, cursor=target, returned=None, attempts=attempts)
    updated = replace(
        traversal,
        frames=(*traversal.frames[:depth], landed),
        status=TraversalStatus.RUNNING,
        prompt=None,
        wait=None,
        last_visit_seq=at.visit_seq,
        updated_at=at.now,
    )
    visit = at.record(VisitStatus.COMPLETED, {**result, "resume_at": target})
    effects = Effects(
        close_wait=close,
        cancel=(*cancel, (at.node.id, TimerPurpose.PROMPT_EXPIRY)),
        consume=tuple(s.signal_id for s in consumed),
    )
    return Checkpoint(traversal=updated, visit=visit, effects=effects)


def paused_outcome(
    traversal: Traversal, graph_of: Callable[[Frame], CompiledGraph]
) -> TraversalOutcome:
    if traversal.status.is_terminal:
        return Completed(status=TERMINAL[traversal.status], outcome=traversal.outcome)
    if traversal.prompt is not None and traversal.status is TraversalStatus.AWAITING_INPUT:
        return traversal.prompt.question
    wait = traversal.wait
    if wait is not None and traversal.status.is_waiting:
        node = graph_of(traversal.frames[wait.frame_depth]).node(wait.node_id)
        return waiting_outcome(traversal, node.spec.description or "waiting")
    raise ValueError(f"traversal {traversal.id} is {traversal.status}, not paused")


def stale_timer_signals(
    traversal: Traversal, mailbox: Sequence[StoredSignal]
) -> tuple[StoredSignal, ...]:
    """`TIMER_FIRED` signals of timers no current pause scheduled. Timer ids are unique, so
    such a signal (its question was answered, its wait ended) can never match again."""
    current = {
        str(timer_id)
        for timer_id in (
            traversal.prompt.timer_id if traversal.prompt else None,
            traversal.wait.timer_id if traversal.wait else None,
        )
        if timer_id is not None
    }
    return tuple(
        s
        for s in mailbox
        if s.signal.kind is SignalKind.TIMER_FIRED
        and s.signal.payload.get("timer_id") not in current
    )
