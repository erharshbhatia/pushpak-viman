"""`ACT`: a write to an enterprise system through the `ACT` protocol (graph-format §6.4)."""

from collections.abc import Iterable
from typing import ClassVar, Literal

from pydantic import Field

from engine.graph.positions import YamlPath
from engine.graph.spec.common import CelSource, CtxPath, SpecModel, ctx_slot
from engine.graph.spec.nodes.base import (
    EdgePolicy,
    ExprSite,
    GraphFacts,
    NodeSpecBase,
    ToolAccess,
    ToolUse,
    edge_policy,
)
from engine.graph.spec.nodes.registry import register_node_spec


class CorrelateSpec(SpecModel):
    source: str
    key: CelSource


@register_node_spec
class ActSpec(NodeSpecBase):
    NODE_TYPE: ClassVar[str] = "ACT"
    USES_TIMEOUT: ClassVar[bool] = True
    IS_WRITE: ClassVar[bool] = True

    type: Literal["ACT"]
    tool: str
    input: dict[str, CelSource] = Field(default_factory=dict)
    idempotency_key: CelSource | None = None
    """Required; V009 reports it missing (so the error names the rule)."""
    requires_confirmation: bool = False
    correlate: CorrelateSpec | None = None
    save_as: CtxPath
    save_reply_message_as: CtxPath | None = Field(
        default=None, exclude_if=lambda target: target is None
    )

    def own_expression_sites(self) -> Iterable[ExprSite]:
        for field, source in self.input.items():
            yield ExprSite(("input", field), source)
        if self.idempotency_key is not None:
            yield ExprSite(("idempotency_key",), self.idempotency_key)
        if self.correlate is not None:
            yield ExprSite(
                ("correlate", "key"),
                self.correlate.key,
                locals=frozenset({"result"}),
                after_label="confirmed",
            )

    def writes(self, label: str, facts: GraphFacts) -> frozenset[str]:
        return frozenset({ctx_slot(self.save_as)}) if label == "confirmed" else frozenset()

    def write_targets(self) -> Iterable[tuple[YamlPath, str]]:
        yield from super().write_targets()
        if self.save_reply_message_as is not None:
            yield ("save_reply_message_as",), self.save_reply_message_as

    def tool_uses(self) -> Iterable[ToolUse]:
        return (ToolUse(("tool",), self.tool, ToolAccess.WRITE, frozenset(self.input)),)

    def edge_policy(self, facts: GraphFacts) -> EdgePolicy:
        return edge_policy(required=("confirmed", "failed", "unknown"))
