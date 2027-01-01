"""`COMPLETE`: a sink; in a subgraph its outcome and outputs return to the caller (graph-format
§6.4)."""

from collections.abc import Iterable
from typing import ClassVar, Literal

from pydantic import Field

from engine.graph.spec.common import CelSource
from engine.graph.spec.nodes.base import ExprSite, NodeSpecBase
from engine.graph.spec.nodes.registry import register_node_spec


@register_node_spec
class CompleteSpec(NodeSpecBase):
    NODE_TYPE: ClassVar[str] = "COMPLETE"
    IS_SINK: ClassVar[bool] = True

    type: Literal["COMPLETE"]
    outcome: str
    chat_status: str | None = Field(
        default=None, min_length=1, exclude_if=lambda value: value is None
    )
    """What this ending means for the customer's chat, told to the connector with the outcome. Plain
    text to the engine: it is passed on and never read. Root graphs only (V042); left out of a
    stored spec when not given, so an older engine still reads it."""
    output: dict[str, CelSource] = Field(default_factory=dict)

    def own_expression_sites(self) -> Iterable[ExprSite]:
        for field, source in self.output.items():
            yield ExprSite(("output", field), source)

    def completion(self) -> tuple[str, frozenset[str]] | None:
        return self.outcome, frozenset(self.output)
