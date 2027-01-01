"""`COLLECT`: ask for a value, validate it, retry up to `max_attempts` (graph-format §6.4)."""

from collections.abc import Iterable
from typing import ClassVar, Literal

from pydantic import Field

from engine.graph.positions import YamlPath
from engine.graph.spec.common import CelSource, CtxPath, SpecModel, ctx_slot
from engine.graph.spec.nodes.base import (
    EdgePolicy,
    ExprSite,
    GraphFacts,
    QuestionNodeSpec,
    RefSite,
    edge_policy,
)
from engine.graph.spec.nodes.prefill import WhenKnownSpec, when_known_refs
from engine.graph.spec.nodes.registry import register_node_spec

_TEXT_ONLY: list[Literal["text", "attachment"]] = ["text"]


class SlotSpec(SpecModel):
    name: str
    type: str
    extract: Literal["auto", "pattern", "model", "none"] = "auto"
    pattern: str | None = None
    validate_: CelSource | None = Field(default=None, alias="validate")


@register_node_spec
class CollectSpec(QuestionNodeSpec):
    NODE_TYPE: ClassVar[str] = "COLLECT"
    COUNTS_AS_BOUND: ClassVar[bool] = True

    type: Literal["COLLECT"]
    retry_prompts: dict[int, str] = Field(default_factory=dict)
    slot: SlotSpec
    accept: list[Literal["text", "attachment"]] = Field(default_factory=lambda: _TEXT_ONLY.copy())
    max_attempts: int | str
    save_as: CtxPath
    when_known: WhenKnownSpec | None = Field(default=None, exclude_if=lambda value: value is None)
    """Skip or confirm with a value carried in at start. Left out of the
    stored spec when unset, so graphs without it keep their checksum."""

    def own_expression_sites(self) -> Iterable[ExprSite]:
        yield from super().own_expression_sites()
        if isinstance(self.max_attempts, str):
            yield ExprSite(("max_attempts",), self.max_attempts)
        if self.slot.validate_ is not None:
            yield ExprSite(("slot", "validate"), self.slot.validate_, locals=frozenset({"value"}))

    def writes(self, label: str, facts: GraphFacts) -> frozenset[str]:
        return frozenset({ctx_slot(self.save_as)}) if label == "next" else frozenset()

    def type_refs(self) -> Iterable[tuple[YamlPath, str]]:
        return ((("slot", "type"), self.slot.type),)

    def response_refs(self) -> Iterable[RefSite]:
        yield from super().response_refs()
        for attempt, ref in self.retry_prompts.items():
            yield RefSite(("retry_prompts", attempt), ref)
        yield from when_known_refs(self.when_known)

    def edge_policy(self, facts: GraphFacts) -> EdgePolicy:
        return edge_policy(required=("next", "exhausted"), optional=("attachment",))
