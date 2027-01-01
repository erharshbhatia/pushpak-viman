"""`DECIDE`: evaluate a decision table (graph-format §6.4, §7)."""

from typing import ClassVar, Literal

from engine.graph.spec.common import CtxPath, ctx_slot
from engine.graph.spec.nodes.base import EdgePolicy, GraphFacts, NodeSpecBase, RefSite, edge_policy
from engine.graph.spec.nodes.registry import register_node_spec


@register_node_spec
class DecideSpec(NodeSpecBase):
    NODE_TYPE: ClassVar[str] = "DECIDE"

    type: Literal["DECIDE"]
    policy: str
    save_as: CtxPath

    def writes(self, label: str, facts: GraphFacts) -> frozenset[str]:
        return frozenset({ctx_slot(self.save_as)}) if label == "next" else frozenset()

    def policy_ref(self) -> RefSite | None:
        return RefSite(("policy",), self.policy)

    def edge_policy(self, facts: GraphFacts) -> EdgePolicy:
        return edge_policy(required=("next", "unknown"))
