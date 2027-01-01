"""Postgres `ConversationHistoryRepository`.

One query picks the page; three more, bounded by it, read its message counts, last customer
words and workflows.
"""

from collections import defaultdict
from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import (
    ARRAY,
    ColumnElement,
    RowMapping,
    Text,
    and_,
    case,
    cast,
    exists,
    func,
    or_,
    select,
    tuple_,
)
from sqlalchemy.dialects.postgresql import JSONPATH, distinct_on

from engine.domain.conversation import (
    ConversationId,
    ConversationOwner,
    ConversationStatus,
    TurnDirection,
)
from engine.domain.conversation_history import (
    ChatStatus,
    ConversationFilter,
    ConversationRun,
    ConversationSummary,
)
from engine.domain.traversal import TraversalStatus
from engine.persistence.history_cursor import cursor_of, position_of
from engine.persistence.ports.results import Cursor, Page
from engine.persistence.postgres.mappers.conversation import conversation_from_row
from engine.persistence.postgres.source import ConnectionSource
from engine.persistence.postgres.tables import contact as ct
from engine.persistence.postgres.tables import conversation as cv
from engine.persistence.postgres.tables import conversation_state as cs
from engine.persistence.postgres.tables import traversal as tv
from engine.persistence.postgres.tables import turn as tn

_LANGUAGE = func.coalesce(cs.c.state["reply_language"].astext, cs.c.state["language"].astext)
_FROM = cv.join(ct, ct.c.contact_id == cv.c.contact_id).outerjoin(
    cs, cs.c.conversation_id == cv.c.conversation_id
)


class PostgresConversationHistoryRepository:
    def __init__(self, connection: ConnectionSource) -> None:
        self._connection = connection

    async def search(
        self,
        tenant_id: str,
        where: ConversationFilter,
        *,
        limit: int,
        after: Cursor | None = None,
    ) -> Page[ConversationSummary]:
        conditions = _conditions(tenant_id, where)
        if after is not None:
            position = tuple_(cv.c.last_turn_at, cv.c.conversation_id)
            conditions.append(position < tuple_(*position_of(after)))
        rows = await self._rows(conditions, limit=limit + 1)
        items = await self._summaries(rows[:limit])
        more = len(rows) > limit
        return Page(
            items=tuple(items),
            next_cursor=cursor_of(items[-1].conversation) if more else None,
        )

    async def count(self, tenant_id: str, where: ConversationFilter) -> int:
        query = select(func.count()).select_from(_FROM).where(*_conditions(tenant_id, where))
        return int((await self._connection().execute(query)).scalar_one())

    async def get(
        self, tenant_id: str, conversation_id: ConversationId
    ) -> ConversationSummary | None:
        rows = await self._rows(
            [cv.c.tenant_id == tenant_id, cv.c.conversation_id == conversation_id], limit=1
        )
        return next(iter(await self._summaries(rows)), None)

    async def _rows(
        self, conditions: Sequence[ColumnElement[bool]], *, limit: int
    ) -> list[RowMapping]:
        query = (
            select(cv, ct.c.channel_user_key, _LANGUAGE.label("spoken"))
            .select_from(_FROM)
            .where(*conditions)
            .order_by(cv.c.last_turn_at.desc(), cv.c.conversation_id.desc())
            .limit(limit)
        )
        return [row._mapping for row in await self._connection().execute(query)]

    async def _summaries(self, rows: Sequence[RowMapping]) -> list[ConversationSummary]:
        ids = [row["conversation_id"] for row in rows]
        if not ids:
            return []
        counts = await self._message_counts(ids)
        said = await self._last_customer_texts(ids)
        runs = await self._runs(ids)
        return [
            ConversationSummary(
                conversation=conversation_from_row(row),
                user_key=row["channel_user_key"],
                language=row["spoken"] or row["language"],
                messages=counts.get(row["conversation_id"], 0),
                last_customer_text=said.get(row["conversation_id"]),
                runs=tuple(runs[row["conversation_id"]]),
            )
            for row in rows
        ]

    async def _message_counts(self, ids: Sequence[UUID]) -> dict[UUID, int]:
        query = (
            select(tn.c.conversation_id, func.count())
            .where(tn.c.conversation_id.in_(ids))
            .group_by(tn.c.conversation_id)
        )
        return {row[0]: row[1] for row in await self._connection().execute(query)}

    async def _last_customer_texts(self, ids: Sequence[UUID]) -> dict[UUID, str]:
        text = _customer_words()
        query = (
            select(tn.c.conversation_id, text)
            .where(
                tn.c.conversation_id.in_(ids),
                tn.c.direction == TurnDirection.IN.value,
                text.is_not(None),
            )
            .ext(distinct_on(tn.c.conversation_id))
            .order_by(tn.c.conversation_id, tn.c.created_at.desc(), tn.c.turn_id.desc())
        )
        return {row[0]: row[1] for row in await self._connection().execute(query)}

    async def _runs(self, ids: Sequence[UUID]) -> defaultdict[UUID, list[ConversationRun]]:
        query = (
            select(
                tv.c.origin_conversation_id,
                tv.c.traversal_id,
                tv.c.graph_id,
                tv.c.graph_version,
                tv.c.status,
                tv.c.outcome,
                tv.c.created_at,
            )
            .where(tv.c.origin_conversation_id.in_(ids))
            .order_by(tv.c.created_at, tv.c.traversal_id)
        )
        runs: defaultdict[UUID, list[ConversationRun]] = defaultdict(list)
        for row in await self._connection().execute(query):
            runs[row.origin_conversation_id].append(
                ConversationRun(
                    traversal_id=row.traversal_id,
                    graph_id=row.graph_id,
                    graph_version=row.graph_version,
                    status=TraversalStatus(row.status),
                    outcome=row.outcome,
                    started_at=row.created_at,
                )
            )
        return runs


def _conditions(tenant_id: str, where: ConversationFilter) -> list[ColumnElement[bool]]:
    found: list[ColumnElement[bool]] = [cv.c.tenant_id == tenant_id]
    if where.status is not None:
        found.append(_status(where.status))
    if where.channel is not None:
        found.append(cv.c.channel == where.channel)
    if where.language is not None:
        found.append(func.coalesce(_LANGUAGE, cv.c.language) == where.language)
    if where.since is not None:
        found.append(cv.c.last_turn_at >= where.since)
    if where.until is not None:
        found.append(cv.c.last_turn_at < where.until)
    if where.graph_id is not None:
        found.append(
            exists().where(
                tv.c.origin_conversation_id == cv.c.conversation_id,
                tv.c.graph_id == where.graph_id,
            )
        )
    if where.text:
        found.append(_mentions(where))
    return found


def _status(status: ChatStatus) -> ColumnElement[bool]:
    if status is ChatStatus.CLOSED:
        return cv.c.status == ConversationStatus.CLOSED.value
    with_person = status is ChatStatus.WITH_PERSON
    owner = ConversationOwner.AGENT if with_person else ConversationOwner.AUTOMATION
    return and_(cv.c.status == ConversationStatus.OPEN.value, cv.c.owner == owner.value)


def _customer_words() -> ColumnElement[str | None]:
    """What a customer turn says: the typed text, or the label of the choice tapped, as the
    chat's latest message offering it had it. NULL when neither is known."""
    offer = tn.alias("offer")
    label = func.jsonb_path_query_first(
        offer.c.content,
        cast("$.message.choices[*] ? (@.payload == $tapped).label", JSONPATH),
        func.jsonb_build_object("tapped", tn.c.content["button"]),
    ).op("#>>")(cast([], ARRAY(Text)))
    offered = (
        select(label)
        .where(
            offer.c.conversation_id == tn.c.conversation_id,
            offer.c.direction == TurnDirection.OUT.value,
            tuple_(offer.c.created_at, offer.c.turn_id) < tuple_(tn.c.created_at, tn.c.turn_id),
            label.is_not(None),
        )
        .order_by(offer.c.created_at.desc(), offer.c.turn_id.desc())
        .limit(1)
        .correlate(tn)
        .scalar_subquery()
    )
    typed = tn.c.content["text"].astext
    return case((typed.is_not(None), typed), (tn.c.direction == TurnDirection.IN.value, offered))


def _mentions(where: ConversationFilter) -> ColumnElement[bool]:
    needle = where.text or ""
    said: ColumnElement[bool] = exists().where(
        tn.c.conversation_id == cv.c.conversation_id,
        or_(
            _customer_words().icontains(needle, autoescape=True),
            tn.c.content["message"]["text"].astext.icontains(needle, autoescape=True),
        ),
    )
    digits = where.contact_digits
    return said if digits is None else or_(said, ct.c.channel_user_key.endswith(digits))
