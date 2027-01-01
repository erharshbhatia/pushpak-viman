"""What a connector is told about a traversal: how it ended, or that it was handed to a person.

A notice is written in the unit of work that commits the ending or the handoff, so it exists
iff that change committed; a worker sends it later, retrying with backoff until the
connector's hook accepts it or the attempts run out.
"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from uuid import UUID

from engine.domain.conversation import ConversationId
from engine.domain.outcome import Completed, EndStatus, Handoff, TraversalOutcome
from engine.domain.traversal import TraversalId


class NoticeKind(StrEnum):
    ENDED = "ENDED"
    """The traversal ended: completed, failed or cancelled (`end_status`)."""
    HANDED_OFF = "HANDED_OFF"
    """A `HANDOFF` node opened a human task; the traversal waits for a person."""


class NoticeStatus(StrEnum):
    PENDING = "PENDING"
    SENT = "SENT"
    FAILED = "FAILED"
    """An attempt failed; due again at `next_attempt_at`."""
    DEAD = "DEAD"
    """Every attempt failed; nothing more is tried."""


@dataclass(frozen=True, slots=True, kw_only=True)
class NoticeSubject:
    """What a notice says about one outcome, and the key that makes it one notice."""

    kind: NoticeKind
    dedupe_key: str
    end_status: EndStatus | None = None
    outcome: str | None = None
    chat_status: str | None = None
    reason: str | None = None


def notice_subject(traversal_id: TraversalId, outcome: TraversalOutcome) -> NoticeSubject | None:
    """The notice an outcome calls for: every ending, and a handoff that opened a human task
    (a resumed human wait reports the same task again, and its key makes it one notice).
    None for any other outcome."""
    match outcome:
        case Completed():
            return NoticeSubject(
                kind=NoticeKind.ENDED,
                dedupe_key=f"{traversal_id}:ended",
                end_status=outcome.status,
                outcome=outcome.outcome,
                chat_status=outcome.chat_status,
                reason=outcome.reason,
            )
        case Handoff(human_task_id=UUID() as task):
            return NoticeSubject(
                kind=NoticeKind.HANDED_OFF,
                dedupe_key=f"{traversal_id}:handoff:{task}",
                reason=",".join(outcome.reason_codes) or None,
            )
        case _:
            return None


@dataclass(frozen=True, slots=True, kw_only=True)
class TraversalNotice:
    """One `traversal_notice` row.

    `kind` to `reason` come from `notice_subject`. `conversation_id`, `channel` and
    `turn_session_id` belong to the traversal's opening conversation and the inbound turn that
    ended it, else its last one; each is None when there is none (a trigger-started
    traversal, a chat platform without sessions).
    """

    notice_id: UUID
    tenant_id: str
    dedupe_key: str
    traversal_id: TraversalId
    graph_id: str
    graph_version: int
    kind: NoticeKind
    created_at: datetime
    next_attempt_at: datetime
    end_status: EndStatus | None = None
    """COMPLETED, FAILED or CANCELLED for `ENDED`; None for `HANDED_OFF`."""
    outcome: str | None = None
    """The root `COMPLETE` outcome code; None unless the traversal completed."""
    chat_status: str | None = None
    """What the ending means for the chat, as its `COMPLETE` states it; None when it
    does not, and the connector or its backend decides from `outcome`."""
    reason: str | None = None
    conversation_id: ConversationId | None = None
    channel: str | None = None
    turn_session_id: str | None = None
    status: NoticeStatus = NoticeStatus.PENDING
    attempts: int = 0
    last_error: str | None = None
    sent_at: datetime | None = None


type TraversalNoticeHook = Callable[[TraversalNotice], Awaitable[None]]
"""Called by the worker, outside any unit of work, once per attempt. Returning means done (the
notice was taken, or refused for good and logged by the connector); raising means try again
later. A callable like `InboundSessionBinding`, which a connector supplies the same way."""
