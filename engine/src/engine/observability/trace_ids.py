"""Trace IDs carried in a context variable and bound into every log event.

Spans (`observability.tracing`) read the same context, so call sites that open a
`trace_scope` and a span need no extra wiring.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, fields
from uuid import UUID


@dataclass(frozen=True, slots=True)
class TraceIds:
    """The IDs that identify where a log event happened. `None` means "not in scope"."""

    conversation_id: UUID | None = None
    turn_id: UUID | None = None
    traversal_id: UUID | None = None
    node_id: str | None = None
    visit_seq: int | None = None
    tool_call_id: UUID | None = None
    correlation_id: str | None = None
    """The channel platform's id for the request that carried the turn, when it sent one."""

    def as_log_fields(self) -> dict[str, str | int]:
        """The IDs in scope, rendered for a log event (UUIDs as strings)."""
        rendered: dict[str, str | int] = {}
        for field in fields(self):
            value = getattr(self, field.name)
            if value is None:
                continue
            rendered[field.name] = value if isinstance(value, int | str) else str(value)
        return rendered


# B039 guards against mutable defaults; TraceIds is frozen, so sharing one default is safe.
_current: ContextVar[TraceIds] = ContextVar("engine_trace_ids", default=TraceIds())  # noqa: B039


def current_trace_ids() -> TraceIds:
    """The trace IDs bound in the current context (task-local under asyncio)."""
    return _current.get()


@contextmanager
def trace_scope(
    *,
    conversation_id: UUID | None = None,
    turn_id: UUID | None = None,
    traversal_id: UUID | None = None,
    node_id: str | None = None,
    visit_seq: int | None = None,
    tool_call_id: UUID | None = None,
    correlation_id: str | None = None,
) -> Iterator[TraceIds]:
    """Bind the given IDs on top of the current ones for the duration of the block.

    Arguments left as `None` keep the outer value; scopes nest and restore on exit.
    """
    outer = _current.get()
    bound = TraceIds(
        conversation_id=_pick(conversation_id, outer.conversation_id),
        turn_id=_pick(turn_id, outer.turn_id),
        traversal_id=_pick(traversal_id, outer.traversal_id),
        node_id=_pick(node_id, outer.node_id),
        visit_seq=_pick(visit_seq, outer.visit_seq),
        tool_call_id=_pick(tool_call_id, outer.tool_call_id),
        correlation_id=_pick(correlation_id, outer.correlation_id),
    )
    token = _current.set(bound)
    try:
        yield bound
    finally:
        _current.reset(token)


def _pick[T](inner: T | None, outer: T | None) -> T | None:
    return inner if inner is not None else outer
