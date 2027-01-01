"""`ACT`: one write through the ACT protocol (graph-format §6.4).

The idempotency key comes from the node's compiled expression; the gateway's ACT protocol
records the intent, calls, reconciles, and replays a known key's stored outcome. The edge is
the settled status: `confirmed` (data saved to `save_as`, citing the `tool_call_id`, then the
correlation registration), `failed` (certainly not applied), or `unknown`.

The registration is the node's explicit `correlate` when it has one; otherwise each status
update its tool declares (`Callback(source, reference)`) is registered under the
result's `reference` value. Either way it happens in this visit, after the confirmed outcome
and before the traversal reaches a wait (earlier callbacks are delivered then).
A key that cannot be evaluated means the write is never attempted (`failed`).
`requires_confirmation` is enforced by the validator (V009), not here.
"""

from collections.abc import Mapping
from typing import ClassVar

from engine.domain.facts import Fact
from engine.domain.values import JsonValue
from engine.expr.unknown import Unknown, Value
from engine.graph.spec.nodes.act import ActSpec
from engine.graph.spec.nodes.base import NodeSpecBase
from engine.nodes.base import register_node, spec_as
from engine.nodes.context import NodeContext
from engine.nodes.ports import ScopedToolGateway
from engine.nodes.results import Fail, Follow, NodeResult
from engine.nodes.tool_requests import tool_inputs, visit_deadline
from engine.tools.results import ActOutcome, ActStatus

LABELS = {
    ActStatus.CONFIRMED: "confirmed",
    ActStatus.FAILED: "failed",
    ActStatus.UNKNOWN: "unknown",
}


@register_node
class ActExecutor:
    spec: ClassVar[type[NodeSpecBase]] = ActSpec

    async def execute(self, spec: NodeSpecBase, ctx: NodeContext) -> NodeResult:
        node = spec_as(spec, ActSpec)
        tools = ctx.tools
        if tools is None:
            return Fail(f"ACT node '{ctx.node.id}' needs a tool gateway (none is wired)")
        key = _idempotency_key(ctx)
        if key is None:
            reply_path = node.save_reply_message_as
            return Follow(
                "failed",
                writes={reply_path: None} if reply_path is not None else {},
                audit={"reason": "idempotency key evaluated to UNKNOWN"},
            )
        request = tool_inputs(ctx, ("input",), node.input)
        outcome = await tools.act(
            node.tool, request, idempotency_key=key, deadline=visit_deadline(ctx)
        )
        audit: dict[str, JsonValue] = {
            "status": outcome.status.value,
            "tool_call_id": str(outcome.tool_call_id) if outcome.tool_call_id else None,
            "replayed": outcome.replayed,
        }
        if outcome.category is not None:
            audit["category"] = outcome.category.value
        if outcome.status is not ActStatus.CONFIRMED:
            replies: dict[str, Fact | None] = {}
            if (path := node.save_reply_message_as) is not None:
                replies[path] = (
                    ctx.new_fact(path, outcome.reply_message, tool_call_id=outcome.tool_call_id)
                    if outcome.reply_message is not None
                    else None
                )
            return Follow(LABELS[outcome.status], writes=replies, audit=audit)
        writes: dict[str, Fact | None] = {}
        if outcome.data is not None:
            writes[node.save_as] = ctx.new_fact(
                node.save_as, outcome.data, tool_call_id=outcome.tool_call_id
            )
        if node.correlate is not None:
            audit.update(await _correlate(node, ctx, tools, outcome))
        else:
            audit.update(await _register_callbacks(node, tools, outcome))
        return Follow("confirmed", writes=writes, output=outcome.data, audit=audit)


def _idempotency_key(ctx: NodeContext) -> str | None:
    value = ctx.evaluate("idempotency_key")
    if isinstance(value, Unknown) or value is None or isinstance(value, dict | list):
        return None
    return str(value)


async def _correlate(
    node: ActSpec, ctx: NodeContext, tools: ScopedToolGateway, outcome: ActOutcome
) -> dict[str, JsonValue]:
    """Register the explicit `correlate`; re-running it is harmless."""
    assert node.correlate is not None
    key = ctx.evaluate("correlate.key", local={"result": outcome.data})
    # An explicit key is any expression (possibly personal data): only its status is audited.
    audit = await _register(tools, node.correlate.source, key)
    audit.pop("correlation_key", None)
    return audit


async def _register_callbacks(
    node: ActSpec, tools: ScopedToolGateway, outcome: ActOutcome
) -> dict[str, JsonValue]:
    """Register every status update the tool declares, keyed by the result's
    `reference` value; nothing when it declares none."""
    audits = [
        await _register(tools, callback.source, _field(outcome.data, callback.path))
        for callback in tools.callbacks(node.tool)
    ]
    if not audits:
        return {}
    audit: dict[str, JsonValue] = {"correlation_derived": True}
    if len(audits) == 1:
        audit.update(audits[0])
    else:
        audit["correlations"] = list[JsonValue](audits)
    return audit


async def _register(
    tools: ScopedToolGateway, source: str, key: Value | Unknown
) -> dict[str, JsonValue]:
    audit: dict[str, JsonValue] = {"correlation_source": source}
    if isinstance(key, Unknown) or key is None or isinstance(key, dict | list):
        audit["correlation"] = "key UNKNOWN: not registered"
        return audit
    audit["correlation_key"] = str(key)
    registered = await tools.correlate(source=source, key=str(key))
    if registered.conflict:
        audit["correlation"] = "registered to another traversal"
    else:
        audit["correlation"] = "registered" if registered.created else "already registered"
    return audit


def _field(data: Value | Unknown, path: tuple[str, ...]) -> Value | Unknown:
    """The value at `path` in the result (None when a field is missing or not a map)."""
    current = data
    for name in path:
        if not isinstance(current, Mapping):
            return None
        current = current.get(name)
    return current
