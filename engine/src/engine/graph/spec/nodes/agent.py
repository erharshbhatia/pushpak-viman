"""`AGENT`: bounded read-only investigation; every tool must be `READ` (graph-format §6.4)."""

import re
from collections.abc import Iterable
from typing import ClassVar, Literal

from pydantic import Field, field_validator

from engine.graph.positions import YamlPath
from engine.graph.spec.common import (
    IDENTIFIER,
    CelSource,
    CtxPath,
    FieldSpec,
    SpecModel,
    ctx_slot,
)
from engine.graph.spec.nodes.base import (
    EdgePolicy,
    ExprSite,
    GraphFacts,
    NodeSpecBase,
    RefSite,
    ToolAccess,
    ToolUse,
    edge_policy,
)
from engine.graph.spec.nodes.registry import register_node_spec


class BoundTool(SpecModel):
    """A tool some of whose arguments the workflow fixes: the model neither sees nor sets them."""

    tool: str
    bind: dict[str, CelSource] = Field(min_length=1)
    """Argument name -> the expression that gives its value, evaluated before the run."""


@register_node_spec
class AgentSpec(NodeSpecBase):
    NODE_TYPE: ClassVar[str] = "AGENT"
    USES_TIMEOUT: ClassVar[bool] = True

    type: Literal["AGENT"]
    goal: str
    input: dict[str, CelSource] = Field(default_factory=dict, exclude_if=lambda v: not v)
    """What the agent starts from: a name for each value and the expression that reads it."""
    tools: list[str | BoundTool] = Field(min_length=1)
    max_iterations: int = Field(ge=1)
    """Model round trips of the run."""
    token_budget: int = Field(ge=1)
    """Tokens of the whole run: prompt, output and thinking, summed over its round trips."""
    output: dict[str, FieldSpec] = Field(min_length=1)
    save_as: CtxPath

    @field_validator("input")
    @classmethod
    def _input_names(cls, value: dict[str, CelSource]) -> dict[str, CelSource]:
        """The names are read by the model, not matched to a tool, so a typo has no other check."""
        for name in value:
            if not re.fullmatch(IDENTIFIER, name):
                raise ValueError(f"input name {name!r} must be lowercase letters, digits and '_'")
        return value

    @field_validator("tools")
    @classmethod
    def _one_entry_per_tool(cls, value: list[str | BoundTool]) -> list[str | BoundTool]:
        """A second entry could offer the same tool without its bound arguments."""
        names = [tool_name(entry) for entry in value]
        repeated = sorted({name for name in names if names.count(name) > 1})
        if repeated:
            raise ValueError(f"listed more than once: {', '.join(repeated)}")
        return value

    def own_expression_sites(self) -> Iterable[ExprSite]:
        for name, source in self.input.items():
            yield ExprSite(("input", name), source)
        for index, entry in enumerate(self.tools):
            if isinstance(entry, BoundTool):
                for name, source in entry.bind.items():
                    yield ExprSite((*bind_path(index), name), source)

    def writes(self, label: str, facts: GraphFacts) -> frozenset[str]:
        return frozenset({ctx_slot(self.save_as)}) if label == "next" else frozenset()

    def type_refs(self) -> Iterable[tuple[YamlPath, str]]:
        return tuple((("output", name, "type"), spec.type) for name, spec in self.output.items())

    def prompt_refs(self) -> Iterable[RefSite]:
        return (RefSite(("goal",), self.goal),)

    def tool_uses(self) -> Iterable[ToolUse]:
        for index, entry in enumerate(self.tools):
            path: YamlPath = ("tools", index)
            if isinstance(entry, BoundTool):
                path = (*path, "tool")
            yield ToolUse(path, tool_name(entry), ToolAccess.READ)

    def edge_policy(self, facts: GraphFacts) -> EdgePolicy:
        return edge_policy(required=("next", "error"))


def tool_name(entry: str | BoundTool) -> str:
    return entry if isinstance(entry, str) else entry.tool


def bind_path(index: int) -> YamlPath:
    """Where the bound arguments of entry `index` of `tools` are written."""
    return ("tools", index, "bind")
