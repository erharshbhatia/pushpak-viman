"""Traversal notices: tell a connector how each traversal ended, and when one was
handed to a person, without losing it to a restart or an outage.

`NoticeListener` wraps the outcome listener. In the unit of work that commits a traversal's
end (completed, failed in any way, or cancelled) or a new handoff, it writes one
`traversal_notice` row, keyed so a repeat of the same outcome writes nothing. `NoticeSender`
runs in the worker tick: it claims due rows one at a time under a lease, calls the connector's
hook outside any unit of work, and marks each row, fenced by that lease, sent or failed with an
exponential backoff until the attempts run out (then `DEAD`). The hook is told at least once;
a connector makes repeats harmless with the notice's dedupe key.
"""

import asyncio
from dataclasses import dataclass
from datetime import datetime, timedelta

from engine.domain.clock import Clock
from engine.domain.ids import IdGenerator
from engine.domain.traversal import Traversal
from engine.domain.traversal_notice import TraversalNotice, TraversalNoticeHook, notice_subject
from engine.domain.turn import TurnId
from engine.observability.logging import get_logger
from engine.persistence.ports.errors import LeaseLost
from engine.persistence.ports.results import Created
from engine.persistence.ports.uow import UnitOfWork, UnitOfWorkFactory
from engine.runtime.port import (
    ConversationContext,
    MessagesEvent,
    OpeningChat,
    OutcomeEvent,
    OutcomeListener,
)

log = get_logger(__name__)

MAX_ERROR_LENGTH = 500


class NoticeListener:
    """An `OutcomeListener` decorator: the inner listener first, then the notice, in the same
    unit of work, so a notice exists iff the ending or handoff committed."""

    def __init__(
        self,
        inner: OutcomeListener,
        *,
        conversation: ConversationContext | None,
        clock: Clock,
        ids: IdGenerator,
    ) -> None:
        self._inner = inner
        self._conversation = conversation
        self._clock = clock
        self._ids = ids

    async def on_messages(self, uow: UnitOfWork, event: MessagesEvent) -> None:
        await self._inner.on_messages(uow, event)

    async def on_outcome(self, uow: UnitOfWork, event: OutcomeEvent) -> None:
        await self._inner.on_outcome(uow, event)
        subject = notice_subject(event.traversal_id, event.outcome)
        if subject is None:
            return
        traversal = await uow.traversals.get(event.traversal_id)
        if traversal is None:
            return
        chat = await self._opening_chat(uow, traversal, event.turn_id)
        now = self._clock.now()
        notice = TraversalNotice(
            notice_id=self._ids.new(),
            tenant_id=traversal.tenant_id,
            dedupe_key=subject.dedupe_key,
            traversal_id=traversal.id,
            graph_id=traversal.graph_id,
            graph_version=traversal.graph_version,
            kind=subject.kind,
            end_status=subject.end_status,
            outcome=subject.outcome,
            chat_status=subject.chat_status,
            reason=subject.reason,
            conversation_id=chat.conversation_id,
            channel=chat.channel,
            turn_session_id=chat.turn_session_id,
            created_at=now,
            next_attempt_at=now,
        )
        if isinstance(await uow.traversal_notices.add(notice), Created):
            log.info(
                "traversal_notice.written",
                traversal_id=str(traversal.id),
                graph_id=traversal.graph_id,
                kind=subject.kind.value,
                end_status=subject.end_status,
                outcome=subject.outcome,
                chat_status=subject.chat_status,
            )

    async def _opening_chat(
        self, uow: UnitOfWork, traversal: Traversal, turn_id: TurnId | None
    ) -> OpeningChat:
        if self._conversation is None:
            return OpeningChat()
        return await self._conversation.opening_chat(uow, traversal, turn_id)


@dataclass(frozen=True, slots=True, kw_only=True)
class NoticeDelivery:
    timeout: timedelta
    """Longest one hook call may run before the attempt counts as failed."""
    retry_after: timedelta
    """Wait after the first failed attempt; doubled after each further one."""
    retry_cap: timedelta
    max_attempts: int
    batch_size: int


class NoticeSender:
    """Sends due notices through the connector's hook (the worker tick's last phase).

    Notices are claimed one at a time, each with its own lease of twice the call limit, so a
    claimed notice is never waiting behind other slow calls when its lease runs out. A tick
    stops at the first failed call (the receiver is likely down or slow: the rest wait for the
    next tick rather than each running into the limit) and claims no new notice once it has
    run for one call limit, so the tick's timers and wakes are never held up for long.
    """

    def __init__(
        self,
        hook: TraversalNoticeHook,
        *,
        uow_factory: UnitOfWorkFactory,
        clock: Clock,
        delivery: NoticeDelivery,
    ) -> None:
        self._hook = hook
        self._uow_factory = uow_factory
        self._clock = clock
        self._delivery = delivery

    async def send_due(self) -> int:
        """Claim and send due notices, up to `batch_size`; returns how many the hook took."""
        started = self._clock.now()
        sent = 0
        for _ in range(self._delivery.batch_size):
            now = self._clock.now()
            if now - started >= self._delivery.timeout:
                break
            notice = await self._claim(now)
            if notice is None:
                break
            delivered = await self._send(notice)
            if delivered is None:
                break
            sent += delivered
        return sent

    async def _claim(self, now: datetime) -> TraversalNotice | None:
        async with self._uow_factory() as uow:
            due = await uow.traversal_notices.claim_due(
                now=now, lease_until=now + self._delivery.timeout * 2, limit=1
            )
            await uow.commit()
        return due[0] if due else None

    async def _send(self, notice: TraversalNotice) -> int | None:
        """1 when the hook took the notice, 0 when another worker took over its lease, None
        when the call failed (the tick stops)."""
        try:
            async with asyncio.timeout(self._delivery.timeout.total_seconds()):
                await self._hook(notice)
        except Exception as error:
            await self._failed(notice, error)
            return None
        try:
            async with self._uow_factory() as uow:
                await uow.traversal_notices.mark_sent(
                    notice.notice_id, lease=notice.next_attempt_at, now=self._clock.now()
                )
                await uow.commit()
        except LeaseLost:
            _lease_lost(notice)
            return 0
        log.info(
            "traversal_notice.sent",
            traversal_id=str(notice.traversal_id),
            kind=notice.kind.value,
            attempt=notice.attempts + 1,
        )
        return 1

    async def _failed(self, notice: TraversalNotice, error: Exception) -> None:
        attempt = notice.attempts + 1
        retry_at = (
            None
            if attempt >= self._delivery.max_attempts
            else self._clock.now() + self._backoff(attempt)
        )
        text = (f"{type(error).__name__}: {error}")[:MAX_ERROR_LENGTH]
        try:
            async with self._uow_factory() as uow:
                await uow.traversal_notices.mark_failed(
                    notice.notice_id, lease=notice.next_attempt_at, error=text, retry_at=retry_at
                )
                await uow.commit()
        except LeaseLost:
            _lease_lost(notice)
            return
        log.warning(
            "traversal_notice.failed" if retry_at is not None else "traversal_notice.dead",
            traversal_id=str(notice.traversal_id),
            kind=notice.kind.value,
            attempt=attempt,
            retry_at=retry_at.isoformat() if retry_at is not None else None,
            error=type(error).__name__,
        )

    def _backoff(self, attempt: int) -> timedelta:
        doubled = self._delivery.retry_after * (1 << (attempt - 1))
        return min(doubled, self._delivery.retry_cap)


def _lease_lost(notice: TraversalNotice) -> None:
    """Another worker claimed the notice after this one's lease ran out; its attempt counts."""
    log.warning(
        "traversal_notice.lease_lost",
        traversal_id=str(notice.traversal_id),
        kind=notice.kind.value,
    )
