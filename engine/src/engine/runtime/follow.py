"""Following an edge and pausing at a wait: the two moves that touch waits and prompts.

Rules:
- leaving the node whose question was pending clears the question and cancels its expiry;
- leaving a wait node by a closing edge (`next`, `timeout`) closes the wait and its timer;
  a `turn` or hint edge (`keeps_wait`) leaves the wait open, so walking back into the node
  for the same key resumes it with the same deadline and buffered signals;
- entering a different wait node, or walking back into the same one for another key, closes any wait
  still open from an earlier detour and opens a new one.
"""

from collections.abc import Callable
from dataclasses import replace

from engine.domain.ids import IdGenerator
from engine.domain.outcome import RenderedMessage
from engine.domain.signal import StoredSignal
from engine.domain.timer import Timer, TimerPurpose
from engine.domain.traversal import Frame, OpenWait, TraversalStatus
from engine.domain.values import JsonValue, encode_value
from engine.domain.visit import VisitStatus
from engine.domain.wait import TraversalWait
from engine.expr.port import CompiledExpr, ExpressionEvaluationError
from engine.expr.unknown import Unknown, Value
from engine.nodes.context import NodeContext
from engine.nodes.results import Follow, WaitRequest
from engine.runtime.checkpoints import Checkpoint, Effects
from engine.runtime.frames import apply_writes, choose_target, encode_writes
from engine.runtime.visit_effects import (
    WAIT_STATUS,
    VisitFrame,
    closing_wait,
    end_checkpoint,
    opened_task,
    opened_wait,
    waiting_outcome,
)

UNKNOWN_LABEL = "unknown"


def follow_checkpoint(
    at: VisitFrame,
    result: Follow,
    *,
    ids: IdGenerator,
    context: Callable[[Frame], NodeContext],
    answered: bool = False,
    resumed: OpenWait | None = None,
    signal: StoredSignal | None = None,
    new_wait: WaitRequest | None = None,
    superseded: OpenWait | None = None,
) -> Checkpoint:
    traversal = at.traversal
    consumed = (signal,) if signal is not None else ()
    frame = replace(
        traversal.top, ctx=apply_writes(traversal.top.ctx, result.writes), returned=None
    )
    try:
        chosen = _target(at, result, context(frame))
    except ExpressionEvaluationError as error:
        chosen = f"edge guard failed at node '{at.node.id}': {error}"
    if isinstance(chosen, str):
        return end_checkpoint(
            at,
            traversal,
            at.now,
            status=TraversalStatus.FAILED,
            reason=chosen,
            consume=consumed,
            audit=result.audit,
        )
    label, target = chosen
    cancel: list[tuple[str, TimerPurpose]] = []
    close_wait = False
    wait = traversal.wait
    prompt = traversal.prompt
    if prompt is not None and prompt.node_id == at.node.id and prompt.frame_depth == at.depth:
        cancel.append((at.node.id, TimerPurpose.PROMPT_EXPIRY))
        prompt = None
    if superseded is not None or (resumed is not None and not result.keeps_wait):
        close_wait, closing = closing_wait(traversal)
        cancel.extend(closing)
        wait = None
    open_row: TraversalWait | None = None
    schedule: tuple[Timer, ...] = ()
    if new_wait is not None and result.keeps_wait:
        wait, open_row, schedule = opened_wait(at, new_wait, ids)
    updated = replace(
        traversal,
        frames=(*traversal.frames[:-1], replace(frame, cursor=target)),
        status=TraversalStatus.RUNNING,
        wait=wait,
        prompt=prompt,
        last_visit_seq=at.visit_seq,
        updated_at=at.now,
    )
    effects = Effects(
        close_wait=close_wait,
        open_wait=open_row,
        cancel=tuple(cancel),
        schedule=schedule,
        consume=tuple(s.signal_id for s in consumed),
        decisions=(at.decision(result.decision, ids),) if result.decision is not None else (),
    )
    visit = at.record(VisitStatus.COMPLETED, _result(result), edge_label=label, to_node_id=target)
    return Checkpoint(
        traversal=updated,
        visit=visit,
        effects=effects,
        messages=result.messages,
        consumed_answer=answered,
    )


def wait_checkpoint(
    at: VisitFrame,
    request: WaitRequest,
    resumed: OpenWait | None,
    superseded: OpenWait | None,
    ids: IdGenerator,
    messages: tuple[RenderedMessage, ...] = (),
) -> Checkpoint:
    """Pause at a wait node: resume the node's open wait, or open a new one (closing a wait
    left open by an earlier detour). A new wait sends `messages` and creates the request's
    human task, if any; a resumed one does neither."""
    traversal = at.traversal
    if resumed is not None:
        updated = replace(
            traversal,
            status=WAIT_STATUS[resumed.kind],
            last_visit_seq=at.visit_seq,
            updated_at=at.now,
        )
        visit = at.record(VisitStatus.WAITING, {"resumed": True})
        return Checkpoint(
            traversal=updated,
            visit=visit,
            effects=Effects(),
            stop=waiting_outcome(updated, request.reason),
        )
    close_wait, cancel = closing_wait(traversal) if superseded is not None else (False, ())
    wait, row, timers = opened_wait(at, request, ids)
    updated = replace(
        traversal,
        status=WAIT_STATUS[request.kind],
        wait=wait,
        last_visit_seq=at.visit_seq,
        updated_at=at.now,
    )
    audit: dict[str, JsonValue] = {"wait": request.kind.value, **request.audit}
    visit = at.record(VisitStatus.WAITING, audit)
    effects = Effects(
        close_wait=close_wait,
        open_wait=row,
        cancel=cancel,
        schedule=timers,
        create_task=opened_task(at, request),
    )
    return Checkpoint(
        traversal=updated,
        visit=visit,
        effects=effects,
        messages=messages,
        stop=waiting_outcome(updated, request.reason),
    )


def _target(at: VisitFrame, result: Follow, ctx: NodeContext) -> tuple[str, str] | str:
    """`(label, target)` of the edge to follow, or why no edge can be followed. A guard that
    is `UNKNOWN` routes to the node's `unknown` edge; without one the traversal fails."""

    def evaluate(guard: CompiledExpr) -> Value | Unknown:
        return ctx.evaluate_expr(guard, local={"result": result.output})

    edge = at.node.edges.get(result.label)
    if edge is None:
        return f"node '{at.node.id}' has no '{result.label}' edge"
    target = choose_target(edge, evaluate)
    label = result.label
    if isinstance(target, Unknown):
        fallback = at.node.edges.get(UNKNOWN_LABEL)
        if fallback is None or label == UNKNOWN_LABEL:
            return f"a guard on edge '{label}' of node '{at.node.id}' is UNKNOWN"
        target, label = choose_target(fallback, evaluate), UNKNOWN_LABEL
    if not isinstance(target, str):
        return f"no branch of edge '{label}' of node '{at.node.id}' matched"
    if target not in at.graph.nodes:
        # Only an unvalidated graph has such an edge (V002): a draft run in a preview. The traversal
        # stops here instead of moving its cursor off the graph.
        return f"edge '{label}' of node '{at.node.id}' points to missing node '{target}'"
    return label, target


def _result(result: Follow) -> dict[str, JsonValue]:
    data: dict[str, JsonValue] = {"writes": encode_writes(result.writes)}
    if result.output is not None:
        data["output"] = encode_value(result.output)
    if result.messages:
        data["messages"] = [m.model_dump(mode="json") for m in result.messages]
    if result.audit:
        data["audit"] = dict(result.audit)
    return data
