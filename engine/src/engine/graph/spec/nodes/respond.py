"""`RESPOND`: reply to the customer and continue (graph-format §6.4)."""

from collections.abc import Iterable
from typing import ClassVar, Literal

from engine.graph.spec.nodes.base import (
    EdgePolicy,
    GraphFacts,
    NodeSpecBase,
    RefSite,
    edge_policy,
)
from engine.graph.spec.nodes.registry import register_node_spec


@register_node_spec
class RespondSpec(NodeSpecBase):
    NODE_TYPE: ClassVar[str] = "RESPOND"

    type: Literal["RESPOND"]
    message: str

    def response_refs(self) -> Iterable[RefSite]:
        return (RefSite(("message",), self.message),)

    def edge_policy(self, facts: GraphFacts) -> EdgePolicy:
        return edge_policy(required=("next",))
