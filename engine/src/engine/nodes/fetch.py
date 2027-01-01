"""`FETCH`: read-only tool calls, run in parallel inside the node (graph-format §6.4).

Every call runs at once (`asyncio.TaskGroup`) under the node's deadline. A successful call
saves its data to `save_as` as a fact citing its `tool_call_id`. A failed
optional call clears its slot (it reads `UNKNOWN`); a failed required call takes
`business_error.<reason>` when the node declares that edge, otherwise `error`.
Successful calls' facts are kept on every edge.
"""

import asyncio
from typing import ClassVar

from engine.domain.facts import Fact
from engine.domain.values import JsonValue
from engine.expr.unknown import Value
from engine.graph.spec.nodes.base import NodeSpecBase
from engine.graph.spec.nodes.fetch import BUSINESS_ERROR_PREFIX, FetchSpec, ToolCallSpec
from engine.nodes.base import register_node, spec_as
from engine.nodes.context import NodeContext
from engine.nodes.results import Fail, Follow, NodeResult
from engine.nodes.tool_requests import tool_inputs, visit_deadline
from engine.nodes.values import as_duration
from engine.tools.results import Failure, Success, ToolResult

NEXT, ERROR = "next", "error"


@register_node
class FetchExecutor:
    spec: ClassVar[type[NodeSpecBase]] = FetchSpec

    async def execute(self, spec: NodeSpecBase, ctx: NodeContext) -> NodeResult:
        node = spec_as(spec, FetchSpec)
        tools = ctx.tools
        if tools is None:
            return Fail(f"FETCH node '{ctx.node.id}' needs a tool gateway (none is wired)")
        deadline = visit_deadline(ctx, as_duration(node.deadline) if node.deadline else None)
        requests = {
            name: tool_inputs(ctx, ("calls", name, "input"), call.input)
            for name, call in node.calls.items()
        }
        async with asyncio.TaskGroup() as group:
            tasks = {
                name: group.create_task(
                    tools.call(node.calls[name].tool, request, deadline=deadline)
                )
                for name, request in requests.items()
            }
        results = {name: task.result() for name, task in tasks.items()}
        return _follow(node, ctx, results)


def _follow(node: FetchSpec, ctx: NodeContext, results: dict[str, ToolResult]) -> Follow:
    writes: dict[str, Fact | None] = {}
    output: dict[str, Value] = {}
    label = NEXT
    failures: dict[str, JsonValue] = {}
    optional_read_failures: list[JsonValue] = []
    for name, call in node.calls.items():
        result = results[name]
        if isinstance(result, Success):
            output[name] = result.data
            _save(writes, ctx, call, result)
            continue
        if call.save_as is not None:
            writes[call.save_as] = None
        if call.optional:
            if result.tool_call_id is not None:
                optional_read_failures.append(str(result.tool_call_id))
            continue
        failures[name] = result.category.value
        if label == NEXT:
            label = _failure_label(ctx, result)
    audit: dict[str, JsonValue] = {"failed": failures} if failures else {}
    if optional_read_failures:
        audit["optional_read_failures"] = optional_read_failures
    return Follow(label, writes=writes, output=dict(output), audit=audit)


def _save(
    writes: dict[str, Fact | None], ctx: NodeContext, call: ToolCallSpec, result: Success
) -> None:
    if call.save_as is None:
        return
    if result.data is None:
        writes[call.save_as] = None
        return
    writes[call.save_as] = ctx.new_fact(
        call.save_as,
        result.data,
        tool_call_id=result.tool_call_id,
        observed_at=result.provenance.observed_at
        if result.provenance.from_prefetch or result.provenance.from_turn
        else None,
    )


def _failure_label(ctx: NodeContext, failure: Failure) -> str:
    if failure.business_reason is not None:
        label = f"{BUSINESS_ERROR_PREFIX}{failure.business_reason}"
        if label in ctx.node.edges:
            return label
    return ERROR
