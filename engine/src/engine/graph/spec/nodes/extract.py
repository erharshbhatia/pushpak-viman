"""`EXTRACT`: the model fills a typed schema from text or an image (graph-format §6.4)."""

from collections.abc import Iterable
from typing import ClassVar, Literal

from pydantic import Field

from engine.graph.positions import YamlPath
from engine.graph.spec.common import CelSource, CtxPath, ctx_slot
from engine.graph.spec.nodes.base import (
    EdgePolicy,
    ExprSite,
    GraphFacts,
    NodeSpecBase,
    RefSite,
    edge_policy,
)
from engine.graph.spec.nodes.registry import register_node_spec


@register_node_spec
class ExtractSpec(NodeSpecBase):
    NODE_TYPE: ClassVar[str] = "EXTRACT"

    type: Literal["EXTRACT"]
    from_: CelSource = Field(alias="from")
    prompt: str
    schema_: str = Field(alias="schema")
    min_confidence: float | None = Field(default=None, ge=0, le=1)
    save_as: CtxPath

    def own_expression_sites(self) -> Iterable[ExprSite]:
        yield ExprSite(("from",), self.from_)

    def writes(self, label: str, facts: GraphFacts) -> frozenset[str]:
        return frozenset({ctx_slot(self.save_as)}) if label == "next" else frozenset()

    def type_refs(self) -> Iterable[tuple[YamlPath, str]]:
        return ((("schema",), self.schema_),)

    def prompt_refs(self) -> Iterable[RefSite]:
        return (RefSite(("prompt",), self.prompt),)

    def edge_policy(self, facts: GraphFacts) -> EdgePolicy:
        return edge_policy(required=("next", "low_confidence"))
