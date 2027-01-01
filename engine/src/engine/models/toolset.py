"""`AgentToolset` port: the typed read-only tools one agent run may call.

Implemented by `GatewayToolset` (connector `READ` operations, the `AGENT` node) and by
`NoAgentTools` (a run that only submits its result: the binding agent). The agent
runner exposes each spec as a tool, validates the model's arguments against `request_model`,
counts calls, and enforces the allow-list; the toolset only answers calls.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

from pydantic import BaseModel


@dataclass(frozen=True, slots=True, kw_only=True)
class AgentToolSpec:
    """One tool: a unique `name` (`[a-zA-Z_][a-zA-Z0-9_]*`), what it does, its argument model."""

    name: str
    description: str
    request_model: type[BaseModel]


@dataclass(frozen=True, slots=True, kw_only=True)
class AgentToolSuccess:
    """A typed result. `evidence_ref` is the id of the audit record (e.g. a `tool_call` id)."""

    data: BaseModel
    evidence_ref: str | None = None
    citable: bool = False
    """Show `evidence_ref` to the model, for a result that must cite its calls."""


@dataclass(frozen=True, slots=True, kw_only=True)
class AgentToolFailure:
    """A typed failure. `message` is shown to the model, so it must hold no secrets or PII."""

    code: str
    message: str
    evidence_ref: str | None = None
    """For the audit only: a failed call shows nothing, so the model never gets an id to cite."""


type AgentToolResult = AgentToolSuccess | AgentToolFailure


class AgentToolset(Protocol):
    """Read-only tools for one agent run. Calls must have no side effects (at-least-once safe)."""

    def specs(self) -> Sequence[AgentToolSpec]:
        """The allow-list for this run; stable for the run's duration."""
        ...

    async def call(self, name: str, args: BaseModel) -> AgentToolResult:
        """Answer one call. `args` is an instance of the spec's `request_model`.

        Returns failures as `AgentToolFailure`; raising is a bug (the runner turns it into an
        `INTERNAL` tool failure so the run can still end with a typed result).
        """
        ...


class NoAgentTools:
    """An empty allow-list: the run's only tool is the runner's own `submit_result`."""

    def specs(self) -> Sequence[AgentToolSpec]:
        return ()

    async def call(self, name: str, args: BaseModel) -> AgentToolResult:
        return AgentToolFailure(code="UNKNOWN_TOOL", message=f"No tool {name}.")
