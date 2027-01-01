"""`WAIT_TIMER`: a durable delay. The walker schedules a `WAIT` timer; when its
`TIMER_FIRED` signal arrives the node follows `next` (graph-format §6.4)."""

from typing import ClassVar

from engine.domain.signal import SignalKind
from engine.domain.timer import TimerPurpose
from engine.domain.wait import WaitKind
from engine.graph.spec.nodes.base import NodeSpecBase
from engine.graph.spec.nodes.wait_timer import WaitTimerSpec
from engine.nodes.base import register_node, spec_as
from engine.nodes.context import NodeContext
from engine.nodes.results import Fail, Follow, NodeResult, Wait, WaitRequest
from engine.nodes.values import as_duration


@register_node
class WaitTimerExecutor:
    spec: ClassVar[type[NodeSpecBase]] = WaitTimerSpec

    async def execute(self, spec: NodeSpecBase, ctx: NodeContext) -> NodeResult:
        node = spec_as(spec, WaitTimerSpec)
        signal = ctx.signal
        if signal is not None:
            if signal.signal.kind is SignalKind.TIMER_FIRED:
                return Follow("next")
            return Fail(f"WAIT_TIMER cannot accept a {signal.signal.kind} signal")
        duration = as_duration(ctx.evaluate("duration"))
        if duration is None:
            return Fail("WAIT_TIMER duration is not a duration")
        request = WaitRequest(
            kind=WaitKind.TIMER,
            reason=node.description or "waiting",
            timer_purpose=TimerPurpose.WAIT,
            duration=duration,
        )
        return Wait(request)
