"""`SimulationProbe`: the read port the runner checks `expect` and `assert` through.

P8a ships the port and the evaluators; P8b implements it over the engine's repositories (the
traversal, visit log, tool calls, decisions, and outbound messages of the scenario). Every
method is read-only and returns plain data, so the evaluators stay pure.

Two scopes:

- **Current traversal** (`cursor`, `status`, `last_edge`, `read_ctx`): the traversal the
  current conversation is focused on (top of the focus stack), or, when the stack is empty,
  the traversal the scenario touched most recently (so `status: COMPLETED` is observable).
  With `root="<graph id>"` they read the latest traversal of that root graph instead
  (`expect: {root: <graph id>, …}` checks a paused root that does not have the focus).
- **Scenario** (`replies`, `binding`, `visits`, `tool_calls`, `decisions`, `created_count`):
  everything that happened since the scenario started, across conversations and traversals.
  `outcome` is the outcome of the latest root traversal of the graph under test.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from enum import Enum
from typing import Protocol

from pydantic import JsonValue

from engine.domain.traversal import TraversalStatus


class Missing(Enum):
    """A context path that is not set (distinct from a value that is `null`)."""

    MISSING = "missing"


MISSING = Missing.MISSING


@dataclass(frozen=True, slots=True)
class Reply:
    """A message delivered to the customer, in delivery order."""

    text: str
    buttons: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class PromptExpiry:
    destination: str


@dataclass(frozen=True, slots=True)
class BindingRecord:
    """How the dispatch policy bound the last customer turn."""

    act: str
    target: str | None = None
    """Root graph id of the traversal the turn was dispatched to, if any."""


@dataclass(frozen=True, slots=True)
class ToolCallRecord:
    """One logical tool call (not an HTTP attempt): operation name and final outcome."""

    operation: str
    outcome: str


@dataclass(frozen=True, slots=True)
class DecisionRecord:
    """One `DECIDE` evaluation; the rule is absent when nothing matched."""

    policy: str
    rule: str | None


class SimulationProbe(Protocol):
    """Read access to the simulated world for the scenario being run."""

    async def cursor(self, root: str | None = None) -> str | None:
        """Frame path of the current traversal's cursor: graph ids of the frames below the
        root, then the node id (`identify_account/confirm_one`; a root node is `confirm_pay`).
        `None` when the scenario has no traversal yet."""
        ...

    async def status(self, root: str | None = None) -> TraversalStatus | None:
        """Status of the current traversal; `None` when there is none."""
        ...

    async def last_edge(self, root: str | None = None) -> str | PromptExpiry | None:
        """Latest exit from a pause: edge label, prompt expiry, or no exit."""
        ...

    async def read_ctx(self, path: str, root: str | None = None) -> JsonValue | Missing:
        """Value at a context path (`order.reference_id`, no `ctx.` prefix) of the current
        traversal, as JSON (decimals as strings), or `MISSING` when unset."""
        ...

    async def replies(self) -> Sequence[Reply]:
        """Every message delivered to the customer since the scenario started, in order."""
        ...

    async def binding(self) -> BindingRecord | None:
        """Binding of the latest customer turn; `None` before the first turn."""
        ...

    async def outcome(self, root: str | None = None) -> str | None:
        """Outcome code of the latest traversal of root graph `root` (default: the graph under
        test), if it ended."""
        ...

    async def edges(self) -> Sequence[str]:
        """Exact labelled edges taken by traversals of the graph under test."""
        ...

    async def visits(self) -> Sequence[str]:
        """Frame paths of every completed or open visit in the scenario, in visit order."""
        ...

    async def tool_calls(self) -> Sequence[ToolCallRecord]:
        """Every logical tool call made in the scenario, in order."""
        ...

    async def decisions(self) -> Sequence[DecisionRecord]:
        """Every `DECIDE` decision taken in the scenario, in order."""
        ...

    async def created_count(self, kind: str) -> int:
        """How many records of `kind` the mocked enterprise system created in the scenario
        (e.g. `tickets`). Unknown kinds count 0."""
        ...
