"""`WAIT_EVENT`: pause until a correlated event arrives (graph-format §6.4).

- An `EVENT` from `source` follows `next` and saves its payload to `save_as`.
- A `HINT` from a listed hint source follows `hint.<source>` and keeps the wait open: walking
  back into this node for the same key resumes the original wait and deadline; for another
  key it opens a new wait (the walker decides).
- The wait's `TIMEOUT` timer follows `timeout`.
Correlation of the event key to this traversal happens upstream (the `ACT` registration,
event intake). The `key` is evaluated when the wait opens and stored on it: the wait takes
only the event, or hint, for that key, so a late callback for an earlier reference never ends
a later wait. Without a `key` the wait matches by source alone (V037 makes the key an error
for a source an `ACT` declares).
"""

from typing import ClassVar

from engine.domain.signal import SignalKind, StoredSignal
from engine.domain.timer import TimerPurpose
from engine.domain.wait import WaitKind
from engine.expr.unknown import Unknown, Value
from engine.graph.spec.nodes.base import NodeSpecBase
from engine.graph.spec.nodes.wait_event import HINT_PREFIX, WaitEventSpec
from engine.nodes.base import register_node, spec_as
from engine.nodes.context import NodeContext
from engine.nodes.results import Fail, Follow, NodeResult, Wait, WaitRequest
from engine.nodes.values import as_duration


@register_node
class WaitEventExecutor:
    spec: ClassVar[type[NodeSpecBase]] = WaitEventSpec

    async def execute(self, spec: NodeSpecBase, ctx: NodeContext) -> NodeResult:
        node = spec_as(spec, WaitEventSpec)
        if ctx.signal is not None:
            return _accept(node, ctx, ctx.signal)
        timeout = as_duration(ctx.evaluate("timeout"))
        if timeout is None:
            return Fail("WAIT_EVENT timeout is not a duration")
        key = _wait_key(node, ctx)
        if isinstance(key, Fail):
            return key
        request = WaitRequest(
            kind=WaitKind.EVENT,
            reason=node.description or f"waiting for {node.source}",
            timer_purpose=TimerPurpose.TIMEOUT,
            duration=timeout,
            event_source=node.source,
            event_key=key,
            hint_sources=tuple(node.hints),
            audit={"key": key},
        )
        return Wait(request)


def _wait_key(node: WaitEventSpec, ctx: NodeContext) -> Fail | str | None:
    """The key as the correlation registered it (`str(value)`); an unusable key fails the node
    rather than silently matching every event of the source."""
    if node.key is None:
        return None
    value = ctx.evaluate("key")
    if isinstance(value, Unknown) or value is None or isinstance(value, dict | list):
        return Fail("WAIT_EVENT key is UNKNOWN, so no event can be matched to this wait")
    return str(value)


def _accept(node: WaitEventSpec, ctx: NodeContext, stored: StoredSignal) -> NodeResult:
    signal = stored.signal
    if signal.kind is SignalKind.EVENT:
        payload: Value = dict(signal.payload)
        fact = ctx.new_fact(node.save_as, payload)
        return Follow("next", writes={node.save_as: fact}, output=payload)
    if signal.kind is SignalKind.HINT and signal.source in node.hints:
        return Follow(f"{HINT_PREFIX}{signal.source}", output=dict(signal.payload), keeps_wait=True)
    if signal.kind is SignalKind.TIMER_FIRED:
        return Follow("timeout")
    return Fail(f"WAIT_EVENT cannot accept a {signal.kind} signal from {signal.source}")
