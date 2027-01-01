"""What a connector is told about a chat within seconds: the mood signals customer messages showed
and where a guardrail acted. Names, counts, times and the chat session only, never message text.
"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from uuid import UUID

from engine.domain.traversal_export import ExportedMood


class GuardrailHitKind(StrEnum):
    RESTRICTED = "RESTRICTED"
    """A message about a restricted topic was declined."""
    ABUSE = "ABUSE"
    """An abusive message got the calm reply."""
    HIDDEN = "HIDDEN"
    """Something was hidden in a reply before it was stored."""


@dataclass(frozen=True, slots=True, kw_only=True)
class GuardrailHit:
    hit_id: UUID
    """Of the outbound turn; `kind` and `name` tell its hits apart. Messages answered together
    share one."""
    turn_session_id: str | None
    channel: str
    at: datetime
    kind: GuardrailHitKind
    name: str | None = None
    """The restricted topic's id, or the `never_send` entry's; None for abuse."""
    policy_version: int | None = None
    """The rules a message was declined by; None for a hidden text."""
    count: int = 1


@dataclass(frozen=True, slots=True, kw_only=True)
class ChatSignals:
    moods: tuple[ExportedMood, ...] = ()
    guardrail_hits: tuple[GuardrailHit, ...] = ()


type ChatSignalsHook = Callable[[ChatSignals], Awaitable[None]]
"""Called by the worker, outside any unit of work. Returning means they were taken; raising means
send them again later. The same signal can come more than once, a mood also through the traversal
export: a mood's session, time and name tell it apart, a hit's id, kind and name."""
