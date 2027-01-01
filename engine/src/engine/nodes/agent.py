"""`AGENT`: a bounded, read-only investigation by a model with tools (graph-format §6.4).

The goal is the graph's `prompts.<goal>`; `input` is what the run starts from; the tools are
the node's declared `READ` operations, called through the visit's scoped gateway. The result
is typed by `output`, and every call it cites as evidence must be one it made. Edges: `next`
(saved to `save_as` with source `MODEL`), `error` (any typed failure, a spent budget, evidence
that is invented or missing, or no model credentials, with the reason in the visit audit).

What a tool's `bind` fixes is evaluated before the run and never left to the model, so neither
the customer's text nor a tool result can make it read someone else's data.

The output is stored with the visit, so a resumed traversal never runs the agent again for a
completed visit. A run cut short by a crash starts over; it only reads, so that
is safe.
"""

from collections.abc import Mapping
from datetime import timedelta
from typing import ClassVar

from pydantic import BaseModel

from engine.domain.facts import FactSource
from engine.domain.values import JsonValue
from engine.graph.analysis.provenance import personal_path, personal_slots, yielded_paths
from engine.graph.compiled import site_key
from engine.graph.spec.nodes.agent import AgentSpec, BoundTool, bind_path, tool_name
from engine.graph.spec.nodes.base import NodeSpecBase
from engine.models.port import AgentBudget, AgentFailure, AgentResult, ModelNotConfigured
from engine.nodes.agent_output import AgentOutput, build_agent_output
from engine.nodes.base import register_node, spec_as
from engine.nodes.context import NodeContext
from engine.nodes.output_schema import SchemaError, output_value
from engine.nodes.ports import NodeAgentRequest
from engine.nodes.results import Fail, Follow, NodeResult
from engine.nodes.tool_requests import tool_inputs, visit_deadline
from engine.observability.logging import get_logger
from engine.tools.agent_toolset import (
    DescribedToolGateway,
    GatewayToolset,
    ToolsetProblem,
    gateway_toolset,
    render_input,
)
from engine.tools.redaction import REDACTED

NEXT, ERROR = "next", "error"
INVALID_EVIDENCE = "INVALID_EVIDENCE"
MODEL_NOT_CONFIGURED = "MODEL_NOT_CONFIGURED"
UNDECLARED_TOOL = "(not a declared tool)"

log = get_logger(__name__)


@register_node
class AgentExecutor:
    spec: ClassVar[type[NodeSpecBase]] = AgentSpec

    async def execute(self, spec: NodeSpecBase, ctx: NodeContext) -> NodeResult:
        node = spec_as(spec, AgentSpec)
        goal = ctx.graph.spec.prompts.get(node.goal)
        if goal is None:
            return _leave_by_error(ctx, f"the graph has no prompt '{node.goal}'")
        # Built per run: a draft under preview changes without changing its version.
        output = build_agent_output(node.output, ctx.graph.local_types)
        if isinstance(output, SchemaError):
            return _leave_by_error(ctx, output.message)
        models, tools = ctx.models, ctx.tools
        if models is None:
            return _leave_by_error(ctx, "no model gateway is wired")
        if not isinstance(tools, DescribedToolGateway):
            return _leave_by_error(ctx, "no tool gateway for agents is wired")

        bound, unbound = _bound_arguments(node, ctx)
        if unbound:
            return _leave_by_error(ctx, f"no value for the bound {', '.join(unbound)}")

        ceiling = models.agent_budget
        most = timedelta(seconds=ceiling.timeout_s)
        deadline = visit_deadline(ctx, most) or ctx.now + most
        toolset = gateway_toolset(tools, map(tool_name, node.tools), deadline=deadline, bound=bound)
        if isinstance(toolset, ToolsetProblem):
            return _leave_by_error(ctx, toolset.message)
        budget = AgentBudget(
            max_tool_calls=ceiling.max_tool_calls,
            max_model_calls=min(node.max_iterations, ceiling.max_model_calls),
            timeout_s=max(0.0, (deadline - ctx.now).total_seconds()),
            max_tokens=node.token_budget,
        )
        values = _shown_input(node, ctx)
        unknown = [name for name in node.input if name not in values]

        def check(result: BaseModel) -> str | None:
            return _evidence_problem(output, result, toolset)

        # Input and bound values may be personal data: the audit names them, never repeats them.
        named: dict[str, JsonValue] = {
            "inputs": list[JsonValue](values),
            "unknown_inputs": list[JsonValue](unknown),
        }
        if bound:
            named["bound"] = {name: list[JsonValue](given) for name, given in bound.items()}
        request = NodeAgentRequest(
            prompt_ref=f"{ctx.graph.ref}:{node.goal}",
            output_schema=output.model,
            goal=goal,
            input=render_input(values, unknown),
            budget=budget,
            check=check,
        )
        try:
            result = await models.agent(request, toolset)
        except ModelNotConfigured as error:
            # The graph's own fallback serves the customer; the operator reads the log.
            log.error("agent.model_not_configured", graph=ctx.graph.ref, node=ctx.node.id)
            return _leave_by_error(
                ctx, f"no model is configured: {error}", {**named, "failure": MODEL_NOT_CONFIGURED}
            )
        audit = {**_run_audit(result, budget, toolset), **named}
        if isinstance(result, AgentFailure):
            reason = f"agent run failed: {result.kind.value}: {result.detail}"
            return _leave_by_error(ctx, reason, {**audit, "failure": result.kind.value})
        # The runner asks for one correction and then hands the result over as it is.
        problem = check(result.value)
        if problem is not None:
            return _leave_by_error(ctx, problem, {**audit, "failure": INVALID_EVIDENCE})
        value = output_value(result.value)
        fact = ctx.new_fact(node.save_as, value, source=FactSource.MODEL)
        return Follow(NEXT, writes={node.save_as: fact}, output=value, audit=audit)


def _shown_input(node: AgentSpec, ctx: NodeContext) -> dict[str, object]:
    """The input values, with every one read from personal data withheld. Validation refuses
    such an input (V047); a graph published before that, or an unchecked draft, still runs."""
    values = tool_inputs(ctx, ("input",), node.input)
    personal = personal_slots(ctx.graph)
    for name in values:
        expr = ctx.node.exprs[site_key(("input", name))]
        if any(personal_path(path, personal) for path in yielded_paths(expr)):
            values[name] = REDACTED
    return values


def _bound_arguments(
    node: AgentSpec, ctx: NodeContext
) -> tuple[dict[str, dict[str, object]], list[str]]:
    """The fixed arguments per tool, and the `tool.argument`s that have no value. A null counts
    as none: a tool may read an absent argument as "everyone's"."""
    bound: dict[str, dict[str, object]] = {}
    missing: list[str] = []
    for index, entry in enumerate(node.tools):
        if not isinstance(entry, BoundTool):
            continue
        given = tool_inputs(ctx, bind_path(index), entry.bind)
        bound[entry.tool] = given
        missing += [f"{entry.tool}.{name}" for name in entry.bind if given.get(name) is None]
    return bound, missing


def _evidence_problem(
    output: AgentOutput, result: BaseModel, toolset: GatewayToolset
) -> str | None:
    empty = output.missing_evidence(result)
    if empty:
        return (
            f"{', '.join(empty)}: empty. A finding must cite at least one tool result of this "
            "run by its evidence_ref; call a tool first if you have none."
        )
    paths = output.unsupported_citations(result, toolset.evidence_refs)
    if not paths:
        return None
    return (
        f"{', '.join(paths)}: not the evidence_ref of any tool result of this run. Cite only "
        "tool results you received, copied exactly, and drop what none of them supports."
    )


def _run_audit[T: BaseModel](
    result: AgentResult[T], budget: AgentBudget, toolset: GatewayToolset
) -> dict[str, JsonValue]:
    calls: list[JsonValue] = []
    for call in result.tool_calls:
        entry: dict[str, JsonValue] = {
            "tool": toolset.operation_name(call.name) or UNDECLARED_TOOL,
            "ok": call.ok,
        }
        if call.evidence_ref is not None:
            entry["tool_call_id"] = call.evidence_ref
        if call.error_code is not None:
            entry["error"] = call.error_code
        calls.append(entry)
    return {
        "model_id": result.model_id,
        "model_calls": result.model_calls,
        "tokens": result.usage.total_tokens,
        "budget": {
            "tool_calls": budget.max_tool_calls,
            "model_calls": budget.max_model_calls,
            "tokens": budget.max_tokens,
            "timeout_s": budget.timeout_s,
        },
        "tool_calls": calls,
    }


def _leave_by_error(
    ctx: NodeContext, reason: str, audit: Mapping[str, JsonValue] | None = None
) -> NodeResult:
    """Follow `error` with the reason in the visit audit. Only a graph that was not validated
    lacks the edge (V016): there the traversal fails with the reason."""
    if ERROR in ctx.node.edges:
        return Follow(ERROR, audit={"reason": reason, **(audit or {})})
    return Fail(f"AGENT '{ctx.node.id}': {reason}")
