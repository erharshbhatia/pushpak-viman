"""`DECIDE`: evaluate a decision table; first matching rule wins (graph-format §7).

- A rule whose `when` is `UNKNOWN` stops evaluation: the policy's `on_unknown` result is used
  and the node follows `next` (recorded with `is_unknown`).
- No rule matching, a `then` value that is `UNKNOWN`, or a missing `on_unknown` means the
  policy itself could not decide: the node follows its `unknown` edge.
Every evaluation is recorded (`decision` table) with the inputs the policy read.
"""

from collections.abc import Mapping
from typing import ClassVar

from engine.domain.values import JsonValue, encode_value
from engine.expr.port import CompiledExpr
from engine.expr.unknown import Unknown, Value
from engine.graph.compiled import CompiledPolicy
from engine.graph.spec.nodes.base import NodeSpecBase
from engine.graph.spec.nodes.decide import DecideSpec
from engine.nodes.base import register_node, spec_as
from engine.nodes.context import NodeContext
from engine.nodes.results import DecisionDraft, Fail, Follow, NodeResult
from engine.nodes.values import lookup

UNKNOWN_LABEL = "unknown"
_INPUT_ROOTS = frozenset({"ctx", "params", "input", "now"})


@register_node
class DecideExecutor:
    spec: ClassVar[type[NodeSpecBase]] = DecideSpec

    async def execute(self, spec: NodeSpecBase, ctx: NodeContext) -> NodeResult:
        node = spec_as(spec, DecideSpec)
        policy = ctx.graph.policies.get(node.policy)
        if policy is None:
            # No lint rule catches this yet, so a draft run in a preview
            # can reach it: stop at this node instead of raising.
            return Fail(f"DECIDE node '{ctx.node.id}' names missing policy '{node.policy}'")
        inputs = _inputs(policy, ctx)
        for rule in policy.rules:
            holds = ctx.evaluate_expr(rule.when) if rule.when is not None else True
            if isinstance(holds, Unknown):
                return _on_unknown(node, policy, ctx, inputs)
            if holds is True:
                output = _evaluate_all(rule.then, ctx)
                if output is None:
                    return _undecided(policy, inputs)
                return _decided(node, ctx, policy.id, rule.id, inputs, output)
        return _undecided(policy, inputs)


def _on_unknown(
    node: DecideSpec, policy: CompiledPolicy, ctx: NodeContext, inputs: Mapping[str, JsonValue]
) -> Follow:
    output = _evaluate_all(policy.on_unknown, ctx) if policy.on_unknown is not None else None
    if output is None:
        return _undecided(policy, inputs)
    return _decided(node, ctx, policy.id, None, inputs, output)


def _decided(
    node: DecideSpec,
    ctx: NodeContext,
    policy_id: str,
    rule_id: str | None,
    inputs: Mapping[str, JsonValue],
    output: dict[str, Value],
) -> Follow:
    value: Value = dict(output)
    draft = DecisionDraft(
        policy_id=policy_id,
        matched_rule=rule_id,
        inputs=inputs,
        outcome={key: encode_value(item) for key, item in output.items()},
        reason_codes=(rule_id,) if rule_id else (),
    )
    return Follow(
        "next",
        writes={node.save_as: ctx.new_fact(node.save_as, value)},
        output=value,
        decision=draft,
    )


def _undecided(policy: CompiledPolicy, inputs: Mapping[str, JsonValue]) -> Follow:
    draft = DecisionDraft(policy_id=policy.id, matched_rule=None, inputs=inputs, outcome={})
    return Follow(UNKNOWN_LABEL, decision=draft)


def _evaluate_all(
    exprs: Mapping[str, CompiledExpr] | None, ctx: NodeContext
) -> dict[str, Value] | None:
    """Every value of a `then` / `on_unknown` map, or None if any is `UNKNOWN`."""
    values: dict[str, Value] = {}
    for key, expr in (exprs or {}).items():
        value = ctx.evaluate_expr(expr)
        if isinstance(value, Unknown):
            return None
        values[key] = value
    return values


def _inputs(policy: CompiledPolicy, ctx: NodeContext) -> dict[str, JsonValue]:
    """The values of every path the policy reads, keyed by the dotted path."""
    exprs: list[CompiledExpr] = []
    for rule in policy.rules:
        if rule.when is not None:
            exprs.append(rule.when)
        exprs.extend(rule.then.values())
    exprs.extend((policy.on_unknown or {}).values())
    variables = ctx.activation().variables()
    inputs: dict[str, JsonValue] = {}
    for expr in exprs:
        for reference in expr.analysis.references:
            if reference.root not in _INPUT_ROOTS:
                continue
            key = ".".join(str(part) for part in reference.path)
            inputs.setdefault(key, encode_value(lookup(variables, reference.path)))
    return inputs
