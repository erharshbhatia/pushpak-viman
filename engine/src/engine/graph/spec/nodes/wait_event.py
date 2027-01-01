"""`WAIT_EVENT`: pause until a correlated callback arrives (graph-format §6.4)."""

from collections.abc import Iterable
from typing import ClassVar, Literal

from pydantic import Field

from engine.graph.spec.common import CelSource, CtxPath, DurationOrExpr, ctx_slot
from engine.graph.spec.nodes.base import TURN, EdgePolicy, ExprSite, GraphFacts, NodeSpecBase
from engine.graph.spec.nodes.registry import register_node_spec

HINT_PREFIX = "hint."


@register_node_spec
class WaitEventSpec(NodeSpecBase):
    NODE_TYPE: ClassVar[str] = "WAIT_EVENT"
    USES_TIMEOUT: ClassVar[bool] = True
    IS_WAIT: ClassVar[bool] = True
    PAUSES: ClassVar[bool] = True

    type: Literal["WAIT_EVENT"]
    source: str
    key: CelSource | None = None
    """The reference the answering event carries. Evaluated when the wait opens; the
    wait takes only the event or hint for that key. Required (V037) when an `ACT` in the graph
    declares `source` as a callback, because such a source repeats within one traversal."""
    timeout: DurationOrExpr
    hints: list[str] = Field(default_factory=list)
    save_as: CtxPath

    def own_expression_sites(self) -> Iterable[ExprSite]:
        if self.key is not None:
            yield ExprSite(("key",), self.key)

    def writes(self, label: str, facts: GraphFacts) -> frozenset[str]:
        return frozenset({ctx_slot(self.save_as)}) if label == "next" else frozenset()

    def edge_policy(self, facts: GraphFacts) -> EdgePolicy:
        hints = frozenset(HINT_PREFIX + hint for hint in self.hints)
        return EdgePolicy(required=frozenset({"next", "timeout"}), optional=hints | {TURN})
