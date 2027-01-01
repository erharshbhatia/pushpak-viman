"""Test chat transcripts: the feed of one preview, collected while it is open and
saved when it ends.

Every feed a preview action returns passes through `PreviewService`, which records it in the
preview's `TranscriptLog`. The log keeps each entry once (by turn id) in the order it was first
seen, across conversations (`Start again` opens a new conversation in the same world). The feed
window (`RE_WEB__FEED_LIMIT`, 200 turns) bounds one read: the console reads after every action
and polls, so the log keeps the whole chat; only replies that pile up past the window while
nobody reads the chat (and before the final read at close) are missed.

Entries are stored as JSON (`entry_json`) and read back as `FeedEntry` values (`entry_from_json`),
so the builder API formats a saved chat with the same code as a live one.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID

from pydantic import ValidationError

from engine.application.conversation_feed import Feed, FeedEntry
from engine.conversation.understanding import parse_understanding
from engine.domain.conversation import TurnDirection
from engine.domain.values import JsonValue
from engine.response.composer_types import OutboundMessage

type EntryJson = Mapping[str, JsonValue]


@dataclass(frozen=True, slots=True, kw_only=True)
class TranscriptEntry:
    conversation_id: UUID
    entry: FeedEntry


@dataclass(slots=True)
class TranscriptLog:
    """The entries of one preview's conversations, oldest first, each once."""

    _entries: dict[UUID, TranscriptEntry] = field(default_factory=dict)
    cursor: UUID | None = None
    """The last cursor a feed returned: where a final read continues from."""

    def record(self, feed: Feed) -> None:
        for entry in feed.entries:
            if entry.turn_id not in self._entries:
                self._entries[entry.turn_id] = TranscriptEntry(
                    conversation_id=feed.conversation_id, entry=entry
                )
        if feed.cursor is not None:
            self.cursor = feed.cursor

    def entries(self) -> tuple[TranscriptEntry, ...]:
        return tuple(self._entries.values())

    def as_json(self) -> tuple[EntryJson, ...]:
        return tuple(entry_json(item) for item in self._entries.values())


def entry_json(item: TranscriptEntry) -> EntryJson:
    entry = item.entry
    return {
        "conversation_id": str(item.conversation_id),
        "turn_id": str(entry.turn_id),
        "direction": entry.direction.value,
        "at": entry.at.isoformat(),
        "text": entry.text,
        "button": entry.button,
        "channel_msg_id": entry.channel_msg_id,
        "message": entry.message.model_dump(mode="json") if entry.message else None,
        "binding": entry.binding.stored() if entry.binding else None,
        "traversal_id": str(entry.traversal_id) if entry.traversal_id else None,
        "traversal_ref": entry.traversal_ref,
    }


def readable_entries(entries: Iterable[EntryJson]) -> tuple[tuple[TranscriptEntry, ...], int]:
    """The entries that still parse, and how many did not. A saved entry can stop parsing when
    a message model changes after it was saved; one bad entry must not hide the whole chat."""
    readable: list[TranscriptEntry] = []
    unreadable = 0
    for data in entries:
        try:
            readable.append(entry_from_json(data))
        except (ValidationError, ValueError, KeyError, TypeError):
            unreadable += 1
    return tuple(readable), unreadable


def entry_from_json(data: EntryJson) -> TranscriptEntry:
    message, binding = data.get("message"), data.get("binding")
    traversal_id = data.get("traversal_id")
    return TranscriptEntry(
        conversation_id=UUID(str(data["conversation_id"])),
        entry=FeedEntry(
            turn_id=UUID(str(data["turn_id"])),
            direction=TurnDirection(str(data["direction"])),
            at=datetime.fromisoformat(str(data["at"])),
            text=_text(data.get("text")),
            button=_text(data.get("button")),
            channel_msg_id=_text(data.get("channel_msg_id")),
            message=OutboundMessage.model_validate(message) if message is not None else None,
            binding=parse_understanding(binding) if isinstance(binding, dict) else None,
            traversal_id=UUID(str(traversal_id)) if traversal_id is not None else None,
            traversal_ref=_text(data.get("traversal_ref")),
        ),
    )


def _text(value: JsonValue | None) -> str | None:
    return value if isinstance(value, str) else None
