"""`HANDOFF`: hand the case to a person and pause until release (graph-format §6.4).

First visit: snapshot the handoff package, render the customer message, and return a `HUMAN`
wait with an `SLA` timer and a task draft; the walker creates the `human_task` in the same
checkpoint. The traversal is then `WAITING_HUMAN` and its outcome is `Handoff`
(the conversation layer switches the owner to `AGENT`). The task's release (`AGENT_RELEASE`
for this task) follows `release`; the SLA timer follows `sla_breach` (the task is cancelled
with the wait). Customer turns meanwhile go to the agent, never to this node.
"""

from datetime import timedelta
from typing import ClassVar

from engine.domain.human_task import HumanTaskDraft, HumanTaskId
from engine.domain.outcome import RenderedMessage
from engine.domain.signal import SignalKind, StoredSignal
from engine.domain.timer import TimerPurpose
from engine.domain.wait import WaitKind
from engine.expr.unknown import Unknown, Value
from engine.graph.spec.nodes.base import NodeSpecBase
from engine.graph.spec.nodes.handoff import HandoffSpec
from engine.humans.package import HandoffPosition, handoff_snapshot
from engine.nodes.base import register_node, spec_as
from engine.nodes.context import NodeContext
from engine.nodes.ports import RenderError
from engine.nodes.results import Fail, Follow, NodeResult, Wait, WaitRequest
from engine.nodes.values import as_duration

DEFAULT_SLA = timedelta(minutes=15)
"""When the node sets no `sla` (graph-format §6.4)."""
UNSPECIFIED_REASON = "UNSPECIFIED"


@register_node
class HandoffExecutor:
    spec: ClassVar[type[NodeSpecBase]] = HandoffSpec

    async def execute(self, spec: NodeSpecBase, ctx: NodeContext) -> NodeResult:
        node = spec_as(spec, HandoffSpec)
        if ctx.signal is not None:
            return _accept(ctx.signal)
        problems: list[str] = []
        reason_codes = _reason_codes(ctx.evaluate("reason_codes"), problems)
        sla = DEFAULT_SLA
        if node.sla is not None:
            evaluated = as_duration(ctx.evaluate("sla"))
            if evaluated is None:
                problems.append("sla is not a duration; the default SLA was used")
            else:
                sla = evaluated
        summary = _rendered(ctx, node.summary, problems)
        messages: tuple[RenderedMessage, ...] = ()
        if node.customer_message is not None:
            message = ctx.render(node.customer_message)
            if isinstance(message, RenderError):
                problems.append(f"customer_message: {message.message}")
            else:
                if node.voice_transfer_to is not None:
                    message = message.model_copy(
                        update={
                            "voice_transfer_to": node.voice_transfer_to,
                            "voice_transfer_turn_id": ctx.turn.id if ctx.turn is not None else None,
                        }
                    )
                messages = (message,)
        draft = HumanTaskDraft(
            task_id=HumanTaskId(ctx.ids.new()),
            queue=node.queue,
            reason_codes=reason_codes,
            package=handoff_snapshot(
                queue=node.queue,
                reason_codes=reason_codes,
                summary=summary.text if summary is not None else None,
                problems=tuple(problems),
                position=HandoffPosition(
                    graph_id=ctx.graph.id,
                    graph_version=ctx.graph.version,
                    node_id=ctx.node.id,
                    frame_depth=ctx.frame_depth,
                    visit_seq=ctx.visit_seq,
                ),
                facts=ctx.facts,
                freshness={slot: ctx.is_fresh(slot) for slot in ctx.facts},
            ),
            sla_due_at=ctx.now + sla,
        )
        request = WaitRequest(
            kind=WaitKind.HUMAN,
            reason=node.description or f"handed off to {node.queue}",
            timer_purpose=TimerPurpose.SLA,
            duration=sla,
            human_task=draft,
            audit={
                "human_task_id": str(draft.task_id),
                "queue": node.queue,
                "reason_codes": list(reason_codes),
            },
        )
        return Wait(request, messages=messages)


def _accept(stored: StoredSignal) -> NodeResult:
    signal = stored.signal
    if signal.kind is SignalKind.AGENT_RELEASE:
        return Follow("release", output=dict(signal.payload), audit={"released": True})
    if signal.kind is SignalKind.TIMER_FIRED:
        return Follow("sla_breach", audit={"sla_breached": True})
    return Fail(f"HANDOFF cannot accept a {signal.kind} signal")


def _reason_codes(value: Value | Unknown, problems: list[str]) -> tuple[str, ...]:
    if isinstance(value, list) and value and all(isinstance(code, str) for code in value):
        return tuple(str(code) for code in value)
    problems.append("reason_codes did not evaluate to a non-empty list of strings")
    return (UNSPECIFIED_REASON,)


def _rendered(ctx: NodeContext, response_id: str, problems: list[str]) -> RenderedMessage | None:
    rendered = ctx.render(response_id)
    if isinstance(rendered, RenderError):
        problems.append(f"summary: {rendered.message}")
        return None
    return rendered
