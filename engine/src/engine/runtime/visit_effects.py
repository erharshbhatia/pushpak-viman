"""Turning one `NodeResult` into a `Checkpoint`: the frame-stack, status, wait, prompt, and
timer consequences of each result kind. Pure: no storage, no clock (time is passed in)."""

from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Literal

from engine.domain.decision import Decision
from engine.domain.facts import Fact
from engine.domain.human_task import HumanTask, HumanTaskStatus
from engine.domain.ids import IdGenerator
from engine.domain.outcome import Completed, Handoff, NeedInput, Waiting
from engine.domain.signal import StoredSignal
from engine.domain.timer import Timer, TimerPurpose
from engine.domain.traversal import (
    Frame,
    OpenWait,
    PendingPrompt,
    SubgraphReturn,
    Traversal,
    TraversalStatus,
)
from engine.domain.values import JsonValue, encode_value
from engine.domain.visit import NodeVisit, VisitStatus
from engine.domain.wait import TraversalWait, WaitKind
from engine.graph.compiled import CompiledGraph, CompiledNode
from engine.nodes.results import DecisionDraft, WaitRequest
from engine.runtime.checkpoints import Checkpoint, Effects
from engine.runtime.frames import apply_writes, encode_writes

WAIT_STATUS = {
    WaitKind.EVENT: TraversalStatus.WAITING_EVENT,
    WaitKind.TIMER: TraversalStatus.WAITING_TIMER,
    WaitKind.HUMAN: TraversalStatus.WAITING_HUMAN,
}
WAIT_TIMER_PURPOSE = {
    WaitKind.EVENT: TimerPurpose.TIMEOUT,
    WaitKind.TIMER: TimerPurpose.WAIT,
    WaitKind.HUMAN: TimerPurpose.SLA,
}


@dataclass(frozen=True, slots=True, kw_only=True)
class VisitFrame:
    """Where a visit happens: the traversal before it, the node, and the visit's number."""

    traversal: Traversal
    graph: CompiledGraph
    node: CompiledNode
    visit_seq: int
    started_at: datetime
    now: datetime

    @property
    def depth(self) -> int:
        return self.traversal.depth

    def record(
        self,
        status: VisitStatus,
        result: dict[str, JsonValue],
        *,
        edge_label: str | None = None,
        to_node_id: str | None = None,
    ) -> NodeVisit:
        return NodeVisit(
            traversal_id=self.traversal.id,
            visit_seq=self.visit_seq,
            tenant_id=self.traversal.tenant_id,
            frame_depth=self.depth,
            graph_id=self.graph.id,
            graph_version=self.graph.version,
            node_id=self.node.id,
            node_type=self.node.node_type,
            status=status,
            edge_label=edge_label,
            to_node_id=to_node_id,
            result=result,
            started_at=self.started_at,
            ended_at=self.now,
        )

    def decision(self, draft: DecisionDraft, ids: IdGenerator) -> Decision:
        return Decision(
            decision_id=ids.new(),
            tenant_id=self.traversal.tenant_id,
            traversal_id=self.traversal.id,
            visit_seq=self.visit_seq,
            node_id=self.node.id,
            graph_id=self.graph.id,
            graph_version=self.graph.version,
            policy_id=draft.policy_id,
            matched_rule=draft.matched_rule,
            is_unknown=draft.is_unknown,
            inputs=draft.inputs,
            outcome=draft.outcome,
            reason_codes=draft.reason_codes,
            decided_at=self.now,
        )


def closing_wait(traversal: Traversal) -> tuple[bool, tuple[tuple[str, TimerPurpose], ...]]:
    """Effects that close the open wait (row and live timer), if there is one."""
    wait = traversal.wait
    if wait is None:
        return False, ()
    return True, ((wait.node_id, WAIT_TIMER_PURPOSE[wait.kind]),)


def opened_wait(
    at: VisitFrame, request: WaitRequest, ids: IdGenerator
) -> tuple[OpenWait, TraversalWait, tuple[Timer, ...]]:
    """A new wait for the node: the traversal's copy, the row, and its timer."""
    traversal = at.traversal
    deadline = at.now + request.duration if request.duration is not None else None
    timers: tuple[Timer, ...] = ()
    timer_id = None
    if request.timer_purpose is not None and deadline is not None:
        timer_id = ids.new()
        timers = (
            Timer(
                timer_id=timer_id,
                tenant_id=traversal.tenant_id,
                traversal_id=traversal.id,
                node_id=at.node.id,
                purpose=request.timer_purpose,
                due_at=deadline,
            ),
        )
    draft = request.human_task
    wait = OpenWait(
        node_id=at.node.id,
        frame_depth=at.depth,
        kind=request.kind,
        opened_visit_seq=at.visit_seq,
        event_source=request.event_source,
        event_key=request.event_key,
        hint_sources=request.hint_sources,
        deadline_at=deadline,
        timer_id=timer_id,
        human_task_id=draft.task_id if draft is not None else None,
        reason_codes=draft.reason_codes if draft is not None else (),
    )
    row = TraversalWait(
        traversal_id=traversal.id,
        tenant_id=traversal.tenant_id,
        node_id=at.node.id,
        kind=request.kind,
        opened_at=at.now,
        event_source=request.event_source,
        event_key=request.event_key,
        hint_sources=request.hint_sources,
        deadline_at=deadline,
    )
    return wait, row, timers


def opened_task(at: VisitFrame, request: WaitRequest) -> HumanTask | None:
    """The human task a `HANDOFF` wait creates: the draft plus where it belongs."""
    draft = request.human_task
    if draft is None:
        return None
    traversal = at.traversal
    return HumanTask(
        task_id=draft.task_id,
        tenant_id=traversal.tenant_id,
        case_id=traversal.case_id,
        traversal_id=traversal.id,
        conversation_id=traversal.origin_conversation_id,
        queue=draft.queue,
        status=HumanTaskStatus.OPEN,
        reason_codes=draft.reason_codes,
        package=draft.package,
        sla_due_at=draft.sla_due_at,
        version=1,
        created_at=at.now,
    )


def waiting_outcome(traversal: Traversal, reason: str) -> Waiting | Handoff:
    """The paused outcome of an open wait: `Handoff` while a human owns it."""
    wait = traversal.wait
    if wait is None:
        raise ValueError("traversal has no open wait")
    if wait.kind is WaitKind.HUMAN:
        return Handoff(
            node_id=wait.node_id,
            human_task_id=wait.human_task_id,
            reason_codes=wait.reason_codes,
        )
    return Waiting(
        node_id=wait.node_id, wait_kind=wait.kind, reason=reason, expected_by=wait.deadline_at
    )


def ask_checkpoint(
    at: VisitFrame,
    question: NeedInput,
    *,
    attempt: int | None,
    state: dict[str, JsonValue],
    ttl: timedelta,
    ids: IdGenerator,
    audit: Mapping[str, JsonValue] | None = None,
    writes: Mapping[str, Fact | None] | None = None,
) -> Checkpoint:
    """The node asked: pause `AWAITING_INPUT` and schedule the question's expiry.
    `writes` (rare: a carried value the customer chose to change) update the frame's `ctx`."""
    traversal = at.traversal
    expires_at = at.now + ttl
    timer_id = ids.new()
    asked = question.model_copy(update={"expires_at": expires_at})
    frame = traversal.top
    if attempt is not None:
        frame = replace(frame, attempts={**frame.attempts, at.node.id: attempt})
    if writes:
        frame = replace(frame, ctx=apply_writes(frame.ctx, writes))
    timer = Timer(
        timer_id=timer_id,
        tenant_id=traversal.tenant_id,
        traversal_id=traversal.id,
        node_id=at.node.id,
        purpose=TimerPurpose.PROMPT_EXPIRY,
        due_at=expires_at,
    )
    prompt = PendingPrompt(
        node_id=at.node.id,
        frame_depth=at.depth,
        question=asked,
        timer_id=timer_id,
        state=state,
        asked_at=at.now,  # An answer must be newer than its question.
    )
    replaced = traversal.prompt is not None
    effects = Effects(
        cancel=((at.node.id, TimerPurpose.PROMPT_EXPIRY),) if replaced else (),
        schedule=(timer,),
    )
    updated = replace(
        traversal,
        frames=(*traversal.frames[:-1], frame),
        status=TraversalStatus.AWAITING_INPUT,
        prompt=prompt,
        last_visit_seq=at.visit_seq,
        updated_at=at.now,
    )
    result: dict[str, JsonValue] = {"question": asked.model_dump(mode="json")}
    if audit:
        result["audit"] = dict(audit)
    if writes:
        result["writes"] = encode_writes(writes)
    visit = at.record(VisitStatus.YIELDED, result)
    return Checkpoint(traversal=updated, visit=visit, effects=effects, stop=asked)


def enter_checkpoint(at: VisitFrame, subgraph: CompiledGraph, frame: Frame) -> Checkpoint:
    traversal = at.traversal
    updated = replace(
        traversal,
        frames=(*traversal.frames, frame),
        status=TraversalStatus.RUNNING,
        last_visit_seq=at.visit_seq,
        updated_at=at.now,
    )
    visit = at.record(VisitStatus.COMPLETED, {"entered": str(subgraph.ref)})
    return Checkpoint(traversal=updated, visit=visit, effects=Effects())


def return_checkpoint(at: VisitFrame, returned: SubgraphReturn) -> Checkpoint:
    """A subgraph's `COMPLETE`: pop its frame and hand the outcome to the caller's frame."""
    traversal = at.traversal
    parent = replace(traversal.frames[-2], returned=returned)
    close, cancel = closing_wait(traversal) if _wait_in_top(traversal) else (False, ())
    updated = replace(
        traversal,
        frames=(*traversal.frames[:-2], parent),
        status=TraversalStatus.RUNNING,
        wait=None if close else traversal.wait,
        last_visit_seq=at.visit_seq,
        updated_at=at.now,
    )
    output = {name: encode_value(fact.value) for name, fact in returned.output.items()}
    visit = at.record(VisitStatus.COMPLETED, {"outcome": returned.outcome, "output": output})
    return Checkpoint(
        traversal=updated, visit=visit, effects=Effects(close_wait=close, cancel=cancel)
    )


def end_checkpoint(
    at: VisitFrame | None,
    traversal: Traversal,
    now: datetime,
    *,
    status: TraversalStatus,
    outcome: str | None = None,
    chat_status: str | None = None,
    reason: str | None = None,
    consume: tuple[StoredSignal, ...] = (),
    audit: Mapping[str, JsonValue] | None = None,
) -> Checkpoint:
    """The traversal ends (root `COMPLETE`, `FAIL`, or a runtime failure): close its wait
    and every timer."""
    updated = replace(
        traversal,
        status=status,
        outcome=outcome,
        wait=None,
        prompt=None,
        completed_at=now,
        updated_at=now,
        last_visit_seq=at.visit_seq if at is not None else traversal.last_visit_seq,
    )
    visit = None
    if at is not None:
        visit_status = VisitStatus.COMPLETED if outcome is not None else VisitStatus.FAILED
        result: dict[str, JsonValue] = {"outcome": outcome, "reason": reason}
        if audit:
            result["audit"] = dict(audit)
        visit = at.record(visit_status, result)
    effects = Effects(
        close_wait=traversal.wait is not None,
        cancel_all_timers=True,
        consume=tuple(signal.signal_id for signal in consume),
    )
    terminal: Literal["COMPLETED", "FAILED"] = (
        "COMPLETED" if status is TraversalStatus.COMPLETED else "FAILED"
    )
    stop = Completed(status=terminal, outcome=outcome, chat_status=chat_status, reason=reason)
    return Checkpoint(traversal=updated, visit=visit, effects=effects, stop=stop)


def _wait_in_top(traversal: Traversal) -> bool:
    return traversal.wait is not None and traversal.wait.frame_depth >= traversal.depth
