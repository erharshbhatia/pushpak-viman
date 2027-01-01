"""The saved transcript of a test chat: what the author and the world said in one
preview, kept after the preview's world is gone.

A preview's world lives in `engine-api` memory and ends when the author closes it, when it
idles past its TTL, or when the process stops. Its transcript is the only part
saved to the live store. `entries` hold the conversation feed as the builder recorded it
(JSON objects, oldest first, each naming its conversation), so the builder API can show the
chat again exactly as it was shown live. `target_ref` and `active` keep what the world ran,
so replies name the same graph versions they named during the chat.

Pure values: the clock and ids come from the caller.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from uuid import UUID

from engine.domain.preview import TargetKind, TestChatMode, ref_in_world
from engine.domain.values import JsonValue


class TranscriptEnd(StrEnum):
    """How the test chat ended."""

    CLOSED = "closed"
    """The author closed it."""
    EXPIRED = "expired"
    """It idled past the preview TTL and the sweep ended it."""
    SHUTDOWN = "shutdown"
    """`engine-api` stopped while it was open."""


@dataclass(frozen=True, slots=True, kw_only=True)
class TestChatTranscript:
    __test__ = False

    preview_id: UUID
    tenant_id: str
    mode: TestChatMode
    target_kind: TargetKind
    graph_id: str
    target_ref: str
    """What ran: `id@version`, or `id@draft:<revision>` for a draft copy."""
    active: tuple[str, ...]
    """The world's active root versions (`id@version`)."""
    channel: str
    fixture: str | None
    created_by: str
    started_at: datetime
    ended_at: datetime | None
    """None only for a transcript read from a test chat that is still open."""
    end_reason: TranscriptEnd | None
    turns: int
    entries: tuple[Mapping[str, JsonValue], ...]

    def ref_of(self, graph_id: str) -> str | None:
        """What ran for root graph `graph_id` in the chat's world (see `PreviewSession`)."""
        return ref_in_world(graph_id, self.graph_id, self.target_ref, self.active)

    @property
    def customer_messages(self) -> int:
        """Messages the customer sent, the opening menu choice included (`turns` counts only
        the turns sent after the chat opened)."""
        return sum(1 for entry in self.entries if entry.get("direction") == "IN")

    def is_older_than(self, cutoff: datetime) -> bool:
        return self.ended_at is not None and self.ended_at < cutoff
