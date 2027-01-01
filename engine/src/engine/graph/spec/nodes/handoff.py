"""`HANDOFF`: hand the case to a human and pause until release (graph-format §6.4)."""

from collections.abc import Iterable
from typing import Annotated, ClassVar, Literal, Self

from pydantic import Field, StringConstraints, model_validator

from engine.graph.spec.common import CelSource, DurationOrExpr, duration_source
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
class HandoffSpec(NodeSpecBase):
    NODE_TYPE: ClassVar[str] = "HANDOFF"
    IS_WAIT: ClassVar[bool] = True
    HANDS_OFF: ClassVar[bool] = True
    PAUSES: ClassVar[bool] = True

    type: Literal["HANDOFF"]
    queue: str
    reason_codes: CelSource
    summary: str
    customer_message: str | None = None
    voice_transfer_to: (
        Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)] | None
    ) = Field(default=None, exclude_if=lambda value: value is None)
    sla: DurationOrExpr | None = None

    @model_validator(mode="after")
    def _voice_transfer_needs_announcement(self) -> Self:
        if self.voice_transfer_to is not None and self.customer_message is None:
            raise ValueError("voice_transfer_to requires customer_message")
        return self

    def own_expression_sites(self) -> Iterable[ExprSite]:
        yield ExprSite(("reason_codes",), self.reason_codes)
        if self.sla is not None:
            yield ExprSite(("sla",), duration_source(self.sla))

    def response_refs(self) -> Iterable[RefSite]:
        yield RefSite(("summary",), self.summary)
        if self.customer_message is not None:
            yield RefSite(("customer_message",), self.customer_message)

    def edge_policy(self, facts: GraphFacts) -> EdgePolicy:
        return edge_policy(required=("release", "sla_breach"))
