"""Contract suite: `ContactRepository` (both backends): idempotent identities and links."""

from collections.abc import Callable
from datetime import timedelta

import pytest

from engine.domain.contact import Contact, ContactChannel, ContactId, LinkSource
from engine.persistence.ports.errors import NotFound
from engine.persistence.ports.results import Created, Existing
from engine.persistence.ports.uow import UnitOfWork
from tests.persistence.contracts.builders import AT, TENANT, new_id

type Factory = Callable[[], UnitOfWork]


def contact(
    user_key: str = "+10000000001", channel: ContactChannel = ContactChannel.CLI
) -> Contact:
    return Contact(
        contact_id=ContactId(new_id()),
        tenant_id=TENANT,
        channel=channel,
        channel_user_key=user_key,
        created_at=AT,
    )


async def test_get_or_create_is_idempotent_on_channel_identity(uow_factory: Factory) -> None:
    first = contact()
    async with uow_factory() as uow:
        assert await uow.contacts.get_or_create(first) == Created(first)
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.contacts.get_or_create(contact()) == Existing(first)
        other_channel = contact(channel=ContactChannel.WHATSAPP)
        assert await uow.contacts.get_or_create(other_channel) == Created(other_channel)
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.contacts.get(first.contact_id) == first
        assert await uow.contacts.find(TENANT, ContactChannel.CLI, "+10000000001") == first
        assert await uow.contacts.find(TENANT, ContactChannel.WEB, "+10000000001") is None


async def test_link_customer_creates_then_touches(uow_factory: Factory) -> None:
    person = contact()
    async with uow_factory() as uow:
        await uow.contacts.get_or_create(person)
        created = await uow.contacts.link_customer(
            person.contact_id,
            "ref:1",
            tenant_id=TENANT,
            source=LinkSource.CUSTOMER_CONFIRMED,
            now=AT,
        )
        await uow.contacts.link_customer(
            person.contact_id,
            "ref:2",
            tenant_id=TENANT,
            source=LinkSource.CUSTOMER_CONFIRMED,
            now=AT + timedelta(minutes=1),
        )
        await uow.commit()
    assert isinstance(created, Created)
    assert created.value.linked_at == AT
    later = AT + timedelta(hours=1)
    async with uow_factory() as uow:
        again = await uow.contacts.link_customer(
            person.contact_id,
            "ref:1",
            tenant_id=TENANT,
            source=LinkSource.AGENT,
            now=later,
        )
        await uow.commit()
    assert isinstance(again, Existing)
    assert again.value.linked_at == AT
    assert again.value.last_used_at == later
    assert again.value.source is LinkSource.CUSTOMER_CONFIRMED
    async with uow_factory() as uow:
        links = await uow.contacts.linked_customers(person.contact_id, limit=10)
        assert [link.customer_ref for link in links] == ["ref:1", "ref:2"]
        assert len(await uow.contacts.linked_customers(person.contact_id, limit=1)) == 1


async def test_link_customer_needs_an_existing_contact(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        with pytest.raises(NotFound):
            await uow.contacts.link_customer(
                ContactId(new_id()),
                "ref:1",
                tenant_id=TENANT,
                source=LinkSource.CUSTOMER_CONFIRMED,
                now=AT,
            )
