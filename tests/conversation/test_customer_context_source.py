"""Routing references must follow the resolved identity, including in-flight changes."""

import asyncio
from datetime import timedelta
from uuid import UUID

import pytest

from engine.conversation.customer_context import CustomerContexts, needs_fetch
from engine.domain.clock import FrozenClock
from engine.domain.contact import ContactChannel
from engine.domain.conversation import ContactInfo, ConversationId
from engine.domain.customer_context import CustomerContext, CustomerContextStatus
from engine.settings import CustomerContextSettings

CONVERSATION = ConversationId(UUID(int=1))
CONTACT = ContactInfo(id=UUID(int=2), channel="web", user_key="web-session")


class Source:
    def __init__(self, clock: FrozenClock) -> None:
        self.clock = clock
        self.calls: list[ContactInfo] = []
        self.started = asyncio.Event()
        self.release: asyncio.Event | None = None

    async def fetch(self, contact: ContactInfo, **_: object) -> CustomerContext:
        self.calls.append(contact)
        self.started.set()
        if self.release is not None:
            await self.release.wait()
        return CustomerContext(
            status=CustomerContextStatus.FOUND,
            customer_refs=("ref:resolved" if contact.phone else "ref:initial",),
            fetched_at=self.clock.now(),
        )


def settings() -> CustomerContextSettings:
    return CustomerContextSettings(operation="context.read", channels=("WEB",))


@pytest.mark.parametrize(
    ("channel", "user_key", "expected"),
    # WEB is a default channel (the connector reads by the conversation's
    # mobile and refuses a bare session key itself); VOICE stays opt-in.
    [("whatsapp", "445550000001", True), ("web", "browser-session", True), ("voice", "x", False)],
)
async def test_default_prefetch_starts_only_for_default_channels(
    frozen_clock: FrozenClock, channel: str, user_key: str, expected: bool
) -> None:
    source = Source(frozen_clock)
    contexts = CustomerContexts(
        CustomerContextSettings(operation="context.read"), source, frozen_clock
    )
    contact = CONTACT.model_copy(update={"channel": channel, "user_key": user_key})
    try:
        result = await contexts.start(CONVERSATION, contact, None).wait(None)
        assert result is not None
        assert source.calls == ([contact] if expected else [])
        assert result.status is (
            CustomerContextStatus.FOUND if expected else CustomerContextStatus.NOT_APPLICABLE
        )
    finally:
        await contexts.aclose()


async def test_resolved_phone_refreshes_references_without_waiting_for_ttl(
    frozen_clock: FrozenClock,
) -> None:
    source = Source(frozen_clock)
    contexts = CustomerContexts(settings(), source, frozen_clock)
    try:
        first = await contexts.start(CONVERSATION, CONTACT, None).wait(None)
        assert first is not None
        contexts.saved(CONVERSATION, first)
        held = await contexts.start(CONVERSATION, CONTACT, first).wait(None)
        assert held is first
        assert len(source.calls) == 1
        resolved = CONTACT.model_copy(update={"phone": "445550000001"})
        second = await contexts.start(CONVERSATION, resolved, first).wait(None)
        assert second is not None
        assert second.customer_refs == ("ref:resolved",)
        assert second.source_key != first.source_key
        assert "5550000001" not in (second.source_key or "")
        assert len(source.calls) == 2
    finally:
        await contexts.aclose()


async def test_new_identity_does_not_reuse_pending_fetch(frozen_clock: FrozenClock) -> None:
    source = Source(frozen_clock)
    source.release = asyncio.Event()
    contexts = CustomerContexts(settings(), source, frozen_clock)
    try:
        old = contexts.start(CONVERSATION, CONTACT, None)
        await source.started.wait()
        source.release = None
        resolved = CONTACT.model_copy(update={"phone": "445550000001"})
        new = await contexts.start(CONVERSATION, resolved, None).wait(None)
        assert new is not None
        assert new.customer_refs == ("ref:resolved",)
        assert old.task is not None
        await asyncio.gather(old.task, return_exceptions=True)
        assert old.task.cancelled()
        assert len(source.calls) == 2
    finally:
        await contexts.aclose()


async def test_recorded_channel_controls_context_eligibility(frozen_clock: FrozenClock) -> None:
    source = Source(frozen_clock)
    contexts = CustomerContexts(settings(), source, frozen_clock)
    contact = CONTACT.model_copy(
        update={"channel": "webchat", "contact_channel": ContactChannel.WEB}
    )
    try:
        result = await contexts.start(CONVERSATION, contact, None).wait(None)
        assert result is not None
        assert result.status is CustomerContextStatus.FOUND
        assert source.calls == [contact]
    finally:
        await contexts.aclose()


def test_provider_expiry_caps_configured_reference_lifetime(frozen_clock: FrozenClock) -> None:
    now = frozen_clock.now()
    held = CustomerContext(
        status=CustomerContextStatus.FOUND,
        customer_refs=("ref:one",),
        fetched_at=now,
        expires_at=now + timedelta(seconds=30),
    )
    assert not needs_fetch(held, "web", now, settings())
    assert needs_fetch(held, "web", now + timedelta(seconds=30), settings())


async def test_completed_pending_result_is_not_reused_after_provider_expiry(
    frozen_clock: FrozenClock,
) -> None:
    class ExpiringSource(Source):
        async def fetch(self, contact: ContactInfo, **kwargs: object) -> CustomerContext:
            result = await super().fetch(contact, **kwargs)
            return result.model_copy(update={"expires_at": self.clock.now()})

    source = ExpiringSource(frozen_clock)
    contexts = CustomerContexts(settings(), source, frozen_clock)
    try:
        first = await contexts.start(CONVERSATION, CONTACT, None).wait(None)
        # The first result has not been persisted/acknowledged yet.
        second = await contexts.start(CONVERSATION, CONTACT, None).wait(None)
        assert first is not None
        assert second is not None
        assert first is not second
        assert len(source.calls) == 2
    finally:
        await contexts.aclose()
