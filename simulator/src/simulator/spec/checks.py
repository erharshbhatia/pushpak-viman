"""`expect` (after a script entry) and `assert` (end of scenario) checks, graph-format §12.

Checks target outcomes — cursor, status, edges, tool calls, decisions, what was or was not
said — never exact model wording, so a scenario is stable across runs.
"""

from typing import Annotated, Self

from pydantic import Field, JsonValue, field_validator, model_validator

from engine.domain.traversal import TraversalStatus
from simulator.spec.common import NodeName, SpecModel, ctx_path


class BindingExpect(SpecModel):
    """How the last customer turn was bound: the dispatched act and target."""

    act: Annotated[str, Field(pattern=r"^[A-Z][A-Z_]*$")]
    target: str | None = None
    """Root graph id of the traversal the turn went to (omit to check the act only)."""


GRAPH_ID = r"^[a-z][a-z0-9_]*$"


class ExpectSpec(SpecModel):
    """State of the current traversal right now. At least one check is required."""

    root: Annotated[str, Field(pattern=GRAPH_ID)] | None = None
    """Check the latest traversal of this root graph instead of the current one (a paused,
    non-focused root, e.g. a paused workflow while `emergency` has the focus). Applies to `cursor`,
    `status`, `last_edge`, and `ctx`; `says`, `never_says`, and `binding` are scenario-wide."""
    cursor: NodeName | None = None
    """Frame path: graph ids of the frames below the root, then the node id."""
    status: TraversalStatus | None = None
    last_edge: str | None = None
    says: list[str] = Field(default_factory=list)
    """Each text appears in a reply sent since the last action (case/space-insensitive)."""
    never_says: list[str] = Field(default_factory=list)
    """No reply sent since the last action contains any of these texts."""
    ctx: dict[str, JsonValue] = Field(default_factory=dict)
    """`{order.status: PENDING}`: context path (with or without `ctx.`) → expected value."""
    binding: BindingExpect | None = None

    @field_validator("ctx")
    @classmethod
    def _normalise_paths(cls, value: dict[str, JsonValue]) -> dict[str, JsonValue]:
        return {ctx_path(path): expected for path, expected in value.items()}

    @model_validator(mode="after")
    def _has_a_check(self) -> Self:
        if not self.model_fields_set - {"root"}:
            raise ValueError("expect needs at least one check (cursor, status, last_edge, …)")
        return self


class AssertSpec(SpecModel):
    """Whole-scenario outcome checks, evaluated after the last script entry."""

    outcome: str | None = None
    """Outcome code of the traversal of the graph under test."""
    outcomes: dict[Annotated[str, Field(pattern=GRAPH_ID)], str] = Field(default_factory=dict)
    """Root graph id → outcome code of its latest traversal (scenarios with two roots)."""
    visited: list[NodeName] = Field(default_factory=list)
    """Each node was visited, in this relative order."""
    visit_count: dict[NodeName, Annotated[int, Field(ge=0)]] = Field(default_factory=dict)
    tool_calls: dict[str, Annotated[int, Field(ge=0)]] = Field(default_factory=dict)
    """Operation name (`tickets.create`) → exact number of tool calls in the scenario."""
    decisions: dict[str, str] = Field(default_factory=dict)
    """Policy id → the rule its latest decision matched."""
    created: dict[str, Annotated[int, Field(ge=0)]] = Field(default_factory=dict)
    """Records the mocked enterprise system created during the scenario, by kind."""

    @model_validator(mode="after")
    def _has_a_check(self) -> Self:
        if not self.model_fields_set:
            raise ValueError("assert needs at least one check (outcome, visited, tool_calls, …)")
        return self
