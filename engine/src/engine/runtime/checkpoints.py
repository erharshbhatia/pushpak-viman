"""What one walker visit produces: the new traversal state plus the rows to write.

The walker is pure with respect to storage; `DurableGraphRuntime` applies a `Checkpoint` in one
unit of work (the checkpoint), fenced by the traversal's lease and version.
"""

from dataclasses import dataclass
from uuid import UUID

from engine.domain.decision import Decision
from engine.domain.human_task import HumanTask
from engine.domain.outcome import RenderedMessage, TraversalOutcome
from engine.domain.timer import Timer, TimerPurpose
from engine.domain.traversal import Traversal
from engine.domain.visit import NodeVisit
from engine.domain.wait import TraversalWait


@dataclass(frozen=True, slots=True, kw_only=True)
class Effects:
    close_wait: bool = False
    open_wait: TraversalWait | None = None
    cancel: tuple[tuple[str, TimerPurpose], ...] = ()
    """Live timers to cancel, by `(node_id, purpose)`; applied before `schedule`."""
    cancel_all_timers: bool = False
    schedule: tuple[Timer, ...] = ()
    consume: tuple[UUID, ...] = ()
    """Signals consumed by this visit."""
    decisions: tuple[Decision, ...] = ()
    create_task: HumanTask | None = None
    """A `HANDOFF` wait's human task, created after the wait opens."""


@dataclass(frozen=True, slots=True, kw_only=True)
class Checkpoint:
    traversal: Traversal
    """The state to checkpoint (the runtime sets version and lease)."""
    visit: NodeVisit | None
    effects: Effects
    messages: tuple[RenderedMessage, ...] = ()
    stop: TraversalOutcome | None = None
    """Set when the wake pauses or ends after this checkpoint (messages are added by the
    runtime from the whole wake)."""
    consumed_answer: bool = False
