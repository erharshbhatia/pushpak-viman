"""`CONFIRM`: a yes/no question (graph-format §6.4)."""

from typing import ClassVar, Literal

from engine.graph.spec.nodes.base import EdgePolicy, GraphFacts, QuestionNodeSpec, edge_policy
from engine.graph.spec.nodes.registry import register_node_spec


@register_node_spec
class ConfirmSpec(QuestionNodeSpec):
    NODE_TYPE: ClassVar[str] = "CONFIRM"
    IS_CONFIRMATION: ClassVar[bool] = True

    type: Literal["CONFIRM"]

    def edge_policy(self, facts: GraphFacts) -> EdgePolicy:
        return edge_policy(required=("yes", "no"))
