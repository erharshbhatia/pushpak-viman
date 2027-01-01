"""`policies`: decision tables for `DECIDE` nodes (graph-format §7)."""

from pydantic import Field

from engine.graph.spec.common import CelSource, FieldSpec, SpecModel


class PolicyRuleSpec(SpecModel):
    id: str
    when: CelSource
    then: dict[str, CelSource] = Field(default_factory=dict)


class PolicySpec(SpecModel):
    output: dict[str, FieldSpec] = Field(default_factory=dict)
    rules: list[PolicyRuleSpec] = Field(min_length=1)
    on_unknown: dict[str, CelSource] | None = None
