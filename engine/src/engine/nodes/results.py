"""`NodeResult`: what a node executor returns; the walker persists it.

`Follow | Yield | Wait | Fail` are the four basic results; `Enter` and `Complete` are
how `SUBGRAPH` and `COMPLETE` ask the walker to push and pop frames, so the walker never
switches on node types.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import timedelta

from engine.domain.facts import Fact
from engine.domain.human_task import HumanTaskDraft
from engine.domain.outcome import NeedInput, RenderedMessage
from engine.domain.timer import TimerPurpose
from engine.domain.values import JsonValue
from engine.domain.wait import WaitKind
from engine.expr.unknown import Value


@dataclass(frozen=True, slots=True, kw_only=True)
class DecisionDraft:
    """A policy evaluation for the `decision` table; the walker adds ids and the visit."""

    policy_id: str
    matched_rule: str | None
    inputs: Mapping[str, JsonValue]
    outcome: Mapping[str, JsonValue]
    reason_codes: tuple[str, ...] = ()

    @property
    def is_unknown(self) -> bool:
        return self.matched_rule is None


@dataclass(frozen=True, slots=True)
class Follow:
    """Leave the node by edge `label`, after applying `writes` to the frame's `ctx`.

    `writes` maps a `ctx` path to a fact, or to None to clear it (a value that evaluated to
    `UNKNOWN` is never stored). `output` is the node's own result, readable as `result` in
    its edge guards. `keeps_wait` marks a detour (a hint edge) that leaves the node's wait
    open, so walking back into the node for the same key resumes it.
    """

    label: str
    writes: Mapping[str, Fact | None] = field(default_factory=dict)
    messages: tuple[RenderedMessage, ...] = ()
    output: Value = None
    decision: DecisionDraft | None = None
    keeps_wait: bool = False
    audit: Mapping[str, JsonValue] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class Yield:
    """Ask the customer and pause (`NeedInput`). The walker adds the expiry time.

    `attempt` updates the node's attempt count in the frame (ID-6); None leaves it unchanged
    (a question that is not an attempt, e.g. confirming a carried value). `state` is kept with
    the pending question and handed back with the answer (`NodeContext.prompt_state`).
    """

    question: NeedInput
    attempt: int | None = None
    state: Mapping[str, JsonValue] = field(default_factory=dict)
    audit: Mapping[str, JsonValue] = field(default_factory=dict)
    """Recorded in the visit's result (e.g. a carried value the customer chose to change)."""
    writes: Mapping[str, Fact | None] = field(default_factory=dict)
    """`ctx` writes applied as the question is asked (e.g. clearing a carried value the
    customer chose to change); empty for an ordinary question."""


@dataclass(frozen=True, slots=True, kw_only=True)
class WaitRequest:
    """What a wait node waits for; the walker opens the wait and schedules its timer."""

    kind: WaitKind
    reason: str
    timer_purpose: TimerPurpose | None = None
    duration: timedelta | None = None
    event_source: str | None = None
    event_key: str | None = None
    hint_sources: tuple[str, ...] = ()
    audit: Mapping[str, JsonValue] = field(default_factory=dict)
    human_task: HumanTaskDraft | None = None
    """`HUMAN` waits (`HANDOFF`): the task the walker creates with the checkpoint that
    opens the wait (never when an open wait is resumed)."""


@dataclass(frozen=True, slots=True)
class Wait:
    """Pause until a matching signal arrives (or resume the node's already-open wait).

    `messages` are sent when the wait opens (e.g. `HANDOFF`'s customer message)."""

    request: WaitRequest
    messages: tuple[RenderedMessage, ...] = ()


@dataclass(frozen=True, slots=True)
class Fail:
    """The traversal fails (a `FAIL` sink, or a node that cannot proceed)."""

    reason: str


@dataclass(frozen=True, slots=True)
class Enter:
    """Push a frame for subgraph `graph` (`id@version`) with these inputs."""

    graph: str
    inputs: Mapping[str, Fact] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class Complete:
    """A `COMPLETE` sink: end the traversal (root) or pop the frame and return (subgraph)."""

    outcome: str
    output: Mapping[str, Fact] = field(default_factory=dict)
    chat_status: str | None = None
    """The ending's `chat_status`, passed on when it ends the traversal."""


type NodeResult = Follow | Yield | Wait | Fail | Enter | Complete
