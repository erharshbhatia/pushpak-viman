"""Start prefetch alongside a turn, then collect its references within a bounded wait."""

import asyncio
import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timedelta
from time import monotonic
from typing import Protocol

from engine.domain.clock import Clock
from engine.domain.conversation import ContactInfo, ConversationId
from engine.domain.customer_context import CustomerContext, CustomerContextStatus
from engine.observability.logging import get_logger
from engine.settings import CustomerContextSettings

log = get_logger(__name__)


class CustomerContextSource(Protocol):
    async def fetch(
        self, contact: ContactInfo, *, conversation_id: ConversationId, deadline: datetime
    ) -> CustomerContext: ...


class NoCustomerContext:
    async def fetch(
        self, contact: ContactInfo, *, conversation_id: ConversationId, deadline: datetime
    ) -> CustomerContext:
        return CustomerContext(status=CustomerContextStatus.NOT_APPLICABLE)


def needs_fetch(
    held: CustomerContext | None,
    channel: str,
    now: datetime,
    settings: CustomerContextSettings,
) -> bool:
    if settings.operation is None or channel.upper() not in settings.channels:
        return False
    if held is None or held.fetched_at is None:
        return True
    if held.expires_at is not None and now >= held.expires_at:
        return True
    ttl = (
        settings.retry_after_s
        if held.status is CustomerContextStatus.UNAVAILABLE
        else settings.max_age_s
    )
    return now >= held.fetched_at + timedelta(seconds=ttl)


@dataclass(frozen=True, slots=True)
class CustomerContextFetch:
    held: CustomerContext | None = None
    task: asyncio.Task[CustomerContext] | None = None

    def ready(self) -> CustomerContext | None:
        if self.task is not None and self.task.done() and not self.task.cancelled():
            return self.task.result()
        return self.held

    async def wait(self, timeout_s: float | None) -> CustomerContext | None:
        if self.task is not None and not self.task.done() and timeout_s != 0:
            # The task has its own deadline; a short continuity wait must not cancel it.
            await asyncio.wait((self.task,), timeout=timeout_s)
        return self.ready()


class CustomerContexts:
    def __init__(
        self, settings: CustomerContextSettings, source: CustomerContextSource, clock: Clock
    ) -> None:
        self.settings = settings
        self._source = source
        self._clock = clock
        self._pending: dict[ConversationId, asyncio.Task[CustomerContext]] = {}
        self._pending_sources: dict[ConversationId, str] = {}

    async def aclose(self) -> None:
        pending = tuple(self._pending.values())
        self._pending.clear()
        self._pending_sources.clear()
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)

    def start(
        self, conversation_id: ConversationId, contact: ContactInfo, held: CustomerContext | None
    ) -> CustomerContextFetch:
        now = self._clock.now()
        channel = contact.routing_channel()
        channel_name = channel.value if channel is not None else contact.channel.upper()
        if self.settings.operation is None or channel_name not in self.settings.channels:
            log.debug("customer_context.skipped", reason="not_applicable")
            return CustomerContextFetch(
                CustomerContext(status=CustomerContextStatus.NOT_APPLICABLE)
            )
        source_key = _source_key(contact)
        same_source = held is not None and held.source_key == source_key
        if same_source and not needs_fetch(held, channel_name, now, self.settings):
            reason = (
                "retry_wait"
                if held is not None and held.status is CustomerContextStatus.UNAVAILABLE
                else "held"
            )
            log.debug("customer_context.skipped", reason=reason)
            return CustomerContextFetch(held)
        task = self._pending.get(conversation_id)
        if task is not None and self._pending_sources.get(conversation_id) != source_key:
            task.cancel()
            self._discard(conversation_id, task)
            task = None
        if (
            task is not None
            and task.done()
            and (task.cancelled() or needs_fetch(task.result(), channel_name, now, self.settings))
        ):
            self._discard(conversation_id, task)
            task = None
        if task is None:
            task = asyncio.create_task(self._fetch(conversation_id, contact, started=now))
            self._pending[conversation_id] = task
            self._pending_sources[conversation_id] = source_key
            task.add_done_callback(lambda done: self._expire_later(conversation_id, done))
        return CustomerContextFetch(task=task)

    def saved(self, conversation_id: ConversationId, context: CustomerContext | None) -> None:
        task = self._pending.get(conversation_id)
        if task is not None and task.done() and not task.cancelled() and task.result() is context:
            self._discard(conversation_id, task)

    def _expire_later(
        self, conversation_id: ConversationId, task: asyncio.Task[CustomerContext]
    ) -> None:
        if self._pending.get(conversation_id) is not task:
            return
        if task.cancelled():
            self._discard(conversation_id, task)
            return
        ttl = min(self.settings.max_age_s, self.settings.retry_after_s)
        asyncio.get_running_loop().call_later(ttl, self._discard, conversation_id, task)

    def _discard(
        self, conversation_id: ConversationId, task: asyncio.Task[CustomerContext]
    ) -> None:
        if self._pending.get(conversation_id) is task:
            del self._pending[conversation_id]
            self._pending_sources.pop(conversation_id, None)

    async def _fetch(
        self, conversation_id: ConversationId, contact: ContactInfo, *, started: datetime
    ) -> CustomerContext:
        timeout = self.settings.timeout_s
        began = monotonic()
        try:
            async with asyncio.timeout(timeout):
                result = await self._source.fetch(
                    contact,
                    conversation_id=conversation_id,
                    deadline=started + timedelta(seconds=timeout),
                )
                return result.model_copy(update={"source_key": _source_key(contact)})
        except Exception as error:
            log.warning(
                "customer_context.failed",
                conversation_id=str(conversation_id),
                error=type(error).__name__,
                status=CustomerContextStatus.UNAVAILABLE.value,
                ref_count=0,
                latency_ms=round((monotonic() - began) * 1000),
            )
            return CustomerContext(
                status=CustomerContextStatus.UNAVAILABLE,
                fetched_at=self._clock.now(),
                source_key=_source_key(contact),
            )


def _source_key(contact: ContactInfo) -> str:
    # A resolved phone may change without the channel's session key changing.
    identity = json.dumps(
        [contact.channel, contact.contact_channel, contact.user_key, contact.phone],
        separators=(",", ":"),
    )
    return hashlib.sha256(identity.encode()).hexdigest()
