"""`FETCH`: read-only tool calls, run in parallel inside the node (graph-format §6.4)."""

from collections.abc import Iterable
from typing import ClassVar, Literal

from pydantic import Field

from engine.graph.positions import YamlPath
from engine.graph.spec.common import CelSource, CtxPath, Duration, SpecModel, ctx_slot
from engine.graph.spec.nodes.base import (
    EdgePolicy,
    ExprSite,
    GraphFacts,
    NodeSpecBase,
    ToolAccess,
    ToolUse,
)
from engine.graph.spec.nodes.registry import register_node_spec

BUSINESS_ERROR_PREFIX = "business_error."


class ToolCallSpec(SpecModel):
    tool: str
    input: dict[str, CelSource] = Field(default_factory=dict)
    save_as: CtxPath | None = None
    optional: bool = False
    """An optional call that fails leaves its slot `UNKNOWN` instead of taking `error`."""


@register_node_spec
class FetchSpec(NodeSpecBase):
    NODE_TYPE: ClassVar[str] = "FETCH"
    USES_TIMEOUT: ClassVar[bool] = True

    type: Literal["FETCH"]
    calls: dict[str, ToolCallSpec] = Field(min_length=1)
    deadline: Duration | None = None

    def own_expression_sites(self) -> Iterable[ExprSite]:
        for name, call in self.calls.items():
            for field, source in call.input.items():
                yield ExprSite(("calls", name, "input", field), source)

    def writes(self, label: str, facts: GraphFacts) -> frozenset[str]:
        if label != "next":
            return frozenset()
        return frozenset(
            ctx_slot(call.save_as)
            for call in self.calls.values()
            if call.save_as is not None and not call.optional
        )

    def write_targets(self) -> Iterable[tuple[YamlPath, str]]:
        for name, call in self.calls.items():
            if call.save_as is not None:
                yield ("calls", name, "save_as"), call.save_as

    def tool_uses(self) -> Iterable[ToolUse]:
        for name, call in self.calls.items():
            yield ToolUse(
                ("calls", name, "tool"), call.tool, ToolAccess.READ, frozenset(call.input)
            )

    def edge_policy(self, facts: GraphFacts) -> EdgePolicy:
        return EdgePolicy(
            required=frozenset({"next", "error"}), optional_prefixes=(BUSINESS_ERROR_PREFIX,)
        )
