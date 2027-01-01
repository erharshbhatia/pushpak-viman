"""In-memory test double of the simulator's own ports (`SimulationDriver` + `SimulationProbe`).

No model is involved: this stands in for the engine harness, not for Gemini. Reactions are plain callables keyed by the customer input, so each test
scripts exactly the world it needs.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import timedelta

from pydantic import JsonValue

from engine.domain.coverage import EdgeRef
from engine.domain.traversal import TraversalStatus
from simulator.driver import ActionFailed, ResolvedEvent
from simulator.probe import (
    MISSING,
    BindingRecord,
    DecisionRecord,
    Missing,
    Reply,
    ToolCallRecord,
)
from simulator.spec import (
    Attachment,
    ButtonPress,
    ContactSpec,
    FaultSpec,
    Scenario,
    TypedText,
    UserInput,
)

type Reaction = Callable[["FakeWorld"], None]


def input_key(message: UserInput) -> str:
    if isinstance(message, ButtonPress):
        return f"button:{message.button}"
    if isinstance(message, Attachment):
        return f"attachment:{message.attachment}"
    if isinstance(message, TypedText):
        return message.text
    return message


@dataclass
class FakeWorld:
    """Both ports over mutable in-memory state; `start_scenario` resets it for each run."""

    on_user: dict[str, Reaction] = field(default_factory=dict)
    on_event: Callable[["FakeWorld", ResolvedEvent], None] | None = None
    on_advance: Callable[["FakeWorld", timedelta], None] | None = None
    refuse: dict[str, str] = field(default_factory=dict)
    """Driver method name → reason it returns `ActionFailed`."""
    explode_on: str | None = None
    """Driver method name that raises (a harness bug)."""

    runs_started: int = 0
    starts_by_scenario: dict[str, int] = field(default_factory=dict)
    scenario_id: str | None = None
    runs_ended: int = 0
    calls: list[tuple[str, object]] = field(default_factory=list)

    cursor_: str | None = None
    status_: TraversalStatus | None = None
    last_edge_: str | None = None
    ctx: dict[str, JsonValue] = field(default_factory=dict)
    replies_: list[Reply] = field(default_factory=list)
    binding_: BindingRecord | None = None
    outcome_: str | None = None
    visits_: list[str] = field(default_factory=list)
    edges_: list[str] = field(default_factory=list)
    tool_calls_: list[ToolCallRecord] = field(default_factory=list)
    decisions_: list[DecisionRecord] = field(default_factory=list)
    created: dict[str, int] = field(default_factory=dict)
    roots: dict[str, tuple[str, TraversalStatus]] = field(default_factory=dict)
    """Root graph id → (cursor, status) of its latest traversal (`expect: {root: …}`)."""
    outcomes: dict[str, str] = field(default_factory=dict)
    """Root graph id → outcome (`assert: {outcomes: …}`)."""

    # -- helpers for reactions -------------------------------------------------------------
    def say(self, *texts: str) -> None:
        self.replies_.extend(Reply(text) for text in texts)

    def move(self, cursor: str, status: TraversalStatus, *, edge: str | None = None) -> None:
        if self.cursor_ is not None and edge is not None:
            self.edges_.append(EdgeRef(self.cursor_, cursor, edge).id)
        self.cursor_, self.status_ = cursor, status
        self.last_edge_ = edge
        self.visits_.append(cursor)

    # -- SimulationDriver ------------------------------------------------------------------
    async def start_scenario(self, scenario: Scenario) -> ActionFailed | None:
        self.runs_started += 1
        self.scenario_id = scenario.id
        self.starts_by_scenario[scenario.id] = self.starts_by_scenario.get(scenario.id, 0) + 1
        self._reset()
        return self._record("start_scenario", scenario.id)

    async def send_user(self, message: UserInput) -> ActionFailed | None:
        refused = self._record("send_user", message)
        if refused is None and (reaction := self.on_user.get(input_key(message))):
            reaction(self)
        return refused

    async def switch_contact(self, contact: ContactSpec) -> ActionFailed | None:
        return self._record("switch_contact", contact)

    async def post_event(self, event: ResolvedEvent) -> ActionFailed | None:
        refused = self._record("post_event", event)
        if refused is None and self.on_event is not None:
            self.on_event(self, event)
        return refused

    async def advance_clock(self, delta: timedelta) -> ActionFailed | None:
        refused = self._record("advance_clock", delta)
        if refused is None and self.on_advance is not None:
            self.on_advance(self, delta)
        return refused

    async def inject_fault(self, fault: FaultSpec) -> ActionFailed | None:
        return self._record("inject_fault", fault)

    async def end_scenario(self) -> None:
        self.runs_ended += 1

    # -- SimulationProbe -------------------------------------------------------------------
    async def cursor(self, root: str | None = None) -> str | None:
        if root is not None:
            return self.roots[root][0] if root in self.roots else None
        return self.cursor_

    async def status(self, root: str | None = None) -> TraversalStatus | None:
        if root is not None:
            return self.roots[root][1] if root in self.roots else None
        return self.status_

    async def last_edge(self, root: str | None = None) -> str | None:
        return self.last_edge_

    async def read_ctx(self, path: str, root: str | None = None) -> JsonValue | Missing:
        node: JsonValue = self.ctx
        for part in path.split("."):
            if not isinstance(node, dict) or part not in node:
                return MISSING
            node = node[part]
        return node

    async def replies(self) -> Sequence[Reply]:
        return list(self.replies_)

    async def binding(self) -> BindingRecord | None:
        return self.binding_

    async def outcome(self, root: str | None = None) -> str | None:
        return self.outcomes.get(root) if root is not None else self.outcome_

    async def edges(self) -> Sequence[str]:
        return list(self.edges_)

    async def visits(self) -> Sequence[str]:
        return list(self.visits_)

    async def tool_calls(self) -> Sequence[ToolCallRecord]:
        return list(self.tool_calls_)

    async def decisions(self) -> Sequence[DecisionRecord]:
        return list(self.decisions_)

    async def created_count(self, kind: str) -> int:
        return self.created.get(kind, 0)

    # -- internals -------------------------------------------------------------------------
    def _record(self, method: str, argument: object) -> ActionFailed | None:
        self.calls.append((method, argument))
        if self.explode_on == method:
            raise RuntimeError(f"boom in {method}")
        reason = self.refuse.get(method)
        return ActionFailed(reason) if reason is not None else None

    def _reset(self) -> None:
        self.calls.clear()
        self.cursor_ = self.status_ = self.last_edge_ = None
        self.ctx = {}
        self.replies_ = []
        self.binding_ = None
        self.outcome_ = None
        self.visits_ = []
        self.edges_ = []
        self.tool_calls_ = []
        self.decisions_ = []
        self.created = {}
