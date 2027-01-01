"""Memory twin of `PostgresConversationHistoryRepository`."""

from engine.domain.contact import ContactId
from engine.domain.conversation import (
    Conversation,
    ConversationId,
    ConversationOwner,
    ConversationStatus,
    TurnDirection,
    TurnRecord,
)
from engine.domain.conversation_history import (
    ChatStatus,
    ConversationFilter,
    ConversationRun,
    ConversationSummary,
)
from engine.domain.values import JsonValue
from engine.persistence.history_cursor import cursor_of, position_of
from engine.persistence.memory.repositories.contact import CONTACTS
from engine.persistence.memory.repositories.conversation import CONVERSATIONS
from engine.persistence.memory.repositories.conversation_state import STATES
from engine.persistence.memory.repositories.traversal import TRAVERSALS
from engine.persistence.memory.repositories.turn import TURNS
from engine.persistence.memory.source import TransactionSource
from engine.persistence.ports.results import Cursor, Page


class MemoryConversationHistoryRepository:
    def __init__(self, transaction: TransactionSource) -> None:
        self._transaction = transaction

    async def search(
        self,
        tenant_id: str,
        where: ConversationFilter,
        *,
        limit: int,
        after: Cursor | None = None,
    ) -> Page[ConversationSummary]:
        found = self._matching(tenant_id, where)
        if after is not None:
            position = position_of(after)
            found = [s for s in found if _position(s.conversation) < position]
        items = tuple(found[:limit])
        more = len(found) > limit
        return Page(items=items, next_cursor=cursor_of(items[-1].conversation) if more else None)

    async def count(self, tenant_id: str, where: ConversationFilter) -> int:
        return len(self._matching(tenant_id, where))

    async def get(
        self, tenant_id: str, conversation_id: ConversationId
    ) -> ConversationSummary | None:
        row = self._transaction().latest_rows(CONVERSATIONS).get(conversation_id)
        return None if row is None or row.tenant_id != tenant_id else self._summary(row)

    def _matching(self, tenant_id: str, where: ConversationFilter) -> list[ConversationSummary]:
        rows = [
            row
            for row in self._transaction().latest_rows(CONVERSATIONS).values()
            if row.tenant_id == tenant_id
        ]
        rows.sort(key=_position, reverse=True)
        return [s for s in map(self._summary, rows) if self._matches(s, where)]

    def _matches(self, summary: ConversationSummary, where: ConversationFilter) -> bool:
        row = summary.conversation
        return (
            (where.status is None or _status(row) is where.status)
            and (where.channel is None or row.channel == where.channel)
            and (where.language is None or summary.language == where.language)
            and (where.since is None or row.last_turn_at >= where.since)
            and (where.until is None or row.last_turn_at < where.until)
            and (where.graph_id is None or any(r.graph_id == where.graph_id for r in summary.runs))
            and (not where.text or self._mentions(summary, where))
        )

    def _mentions(self, summary: ConversationSummary, where: ConversationFilter) -> bool:
        needle = (where.text or "").lower()
        digits = where.contact_digits
        if digits is not None and summary.user_key.endswith(digits):
            return True
        turns = self._turns(summary.conversation.conversation_id)
        return any(needle in text.lower() for _, text in _said(turns))

    def _turns(self, conversation_id: ConversationId) -> list[TurnRecord]:
        rows = self._transaction().latest_rows(TURNS).values()
        found = [row for row in rows if row.conversation_id == conversation_id]
        return sorted(found, key=lambda row: (row.created_at, row.turn_id))

    def _summary(self, row: Conversation) -> ConversationSummary:
        transaction = self._transaction()
        turns = self._turns(row.conversation_id)
        state = transaction.latest_rows(STATES).get(row.conversation_id)
        typed = [text for direction, text in _said(turns) if direction is TurnDirection.IN]
        runs = sorted(
            (
                t
                for t in transaction.latest_rows(TRAVERSALS).values()
                if t.origin_conversation_id == row.conversation_id
            ),
            key=lambda t: (t.created_at, t.id),
        )
        return ConversationSummary(
            conversation=row,
            user_key=transaction.latest_rows(CONTACTS)[ContactId(row.contact_id)].channel_user_key,
            language=(state.state.reply_language or state.state.language)
            if state is not None
            else row.language,
            messages=len(turns),
            last_customer_text=typed[-1] if typed else None,
            runs=tuple(
                ConversationRun(
                    traversal_id=t.id,
                    graph_id=t.graph_id,
                    graph_version=t.graph_version,
                    status=t.status,
                    outcome=t.outcome,
                    started_at=t.created_at,
                )
                for t in runs
            ),
        )


def _position(row: Conversation) -> tuple[object, object]:
    return (row.last_turn_at, row.conversation_id)


def _status(row: Conversation) -> ChatStatus:
    if row.status is ConversationStatus.CLOSED:
        return ChatStatus.CLOSED
    return ChatStatus.WITH_PERSON if row.owner is ConversationOwner.AGENT else ChatStatus.OPEN


def _said(turns: list[TurnRecord]) -> list[tuple[TurnDirection, str]]:
    """What each turn says, oldest first. A tapped choice says its label, as the chat's latest
    message offering it had it."""
    labels: dict[str, str] = {}
    found: list[tuple[TurnDirection, str]] = []
    for turn in turns:
        message = turn.content.get("message")
        if isinstance(message, dict):
            labels.update(_labels(message))
            shown = message.get("text")
        else:
            shown = turn.content.get("text")
            tapped = turn.content.get("button")
            if shown is None and isinstance(tapped, str):
                shown = labels.get(tapped)
        if isinstance(shown, str):
            found.append((turn.direction, shown))
    return found


def _labels(message: dict[str, JsonValue]) -> dict[str, str]:
    choices = message.get("choices")
    return {
        str(choice["payload"]): str(choice["label"])
        for choice in (choices if isinstance(choices, list) else [])
        if isinstance(choice, dict)
    }
