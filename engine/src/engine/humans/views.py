"""`TaskView`: a human task with its live history, for the CLI and (later) the agent console.

The stored package (`HANDOFF`'s snapshot) plus what storage knows now: the traversal's frame
stack, its tool calls (including `UNKNOWN` writes), recent turns of the task's
conversation, and the task's thread.
"""

from dataclasses import dataclass

from engine.domain.conversation import ConversationId, TurnRecord
from engine.domain.human_task import HumanTask, HumanTaskNote
from engine.domain.sentiment import SentimentRecord, mood_line
from engine.domain.tool_call import ToolCallRecord
from engine.domain.traversal import Traversal, TraversalId
from engine.domain.values import JsonValue
from engine.persistence.ports.uow import UnitOfWork

RECENT_TURNS = 20
TOOL_HISTORY = 50
THREAD = 200


@dataclass(frozen=True, slots=True, kw_only=True)
class TaskView:
    task: HumanTask
    notes: tuple[HumanTaskNote, ...]
    frames: tuple[dict[str, JsonValue], ...]
    tool_calls: tuple[dict[str, JsonValue], ...]
    recent_turns: tuple[dict[str, JsonValue], ...]
    mood: str | None = None
    """Signals seen in the recent turns, such as `frustration (repeated), dispute`."""


async def load_task_view(uow: UnitOfWork, task: HumanTask) -> TaskView:
    notes = await uow.human_tasks.list_notes(task.task_id, limit=THREAD)
    traversal = await uow.traversals.get(TraversalId(task.traversal_id))
    calls = await uow.tool_calls.list_for_traversal(
        TraversalId(task.traversal_id), limit=TOOL_HISTORY
    )
    turns: list[TurnRecord] = []
    if task.conversation_id is not None:
        turns = await uow.turns.recent(ConversationId(task.conversation_id), limit=RECENT_TURNS)
    return TaskView(
        task=task,
        notes=tuple(notes),
        frames=_frames(traversal),
        tool_calls=tuple(_tool_call(call) for call in calls.items),
        recent_turns=tuple(_turn(turn) for turn in reversed(turns)),
        mood=mood_line(SentimentRecord.of(turn.understanding) for turn in turns),
    )


def _frames(traversal: Traversal | None) -> tuple[dict[str, JsonValue], ...]:
    if traversal is None:
        return ()
    return tuple(
        {"graph_id": f.graph_id, "graph_version": f.graph_version, "cursor": f.cursor}
        for f in traversal.frames
    )


def _tool_call(call: ToolCallRecord) -> dict[str, JsonValue]:
    return {
        "operation": call.operation,
        "op_class": call.op_class.value,
        "status": call.status.value,
        "node_id": call.node_id,
        "visit_seq": call.visit_seq,
        "error_category": call.error_category,
        "business_reason": call.business_reason,
        "started_at": call.started_at.isoformat(),
    }


def _turn(turn: TurnRecord) -> dict[str, JsonValue]:
    return {
        "direction": turn.direction.value,
        "content": dict(turn.content),
        "at": turn.created_at.isoformat(),
    }
