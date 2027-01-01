"""Memory twin of `PostgresContactRepository`."""

from dataclasses import replace
from datetime import datetime

from engine.domain.contact import Contact, ContactChannel, ContactCustomer, ContactId, LinkSource
from engine.persistence.memory.repositories.locking import lock_or_conflict
from engine.persistence.memory.source import TransactionSource
from engine.persistence.memory.store import Collection
from engine.persistence.ports.errors import NotFound
from engine.persistence.ports.results import Created, Existing, InsertResult

type Identity = tuple[str, ContactChannel, str]
CONTACTS: Collection[ContactId, Contact] = Collection("engine.contact")
IDENTITIES: Collection[Identity, ContactId] = Collection("engine.contact#channel_user")
"""The unique constraint `(tenant_id, channel, channel_user_key)`."""
LINKS: Collection[tuple[ContactId, str], ContactCustomer] = Collection("engine.contact_customer")


class MemoryContactRepository:
    def __init__(self, transaction: TransactionSource) -> None:
        self._transaction = transaction

    async def get_or_create(self, contact: Contact) -> InsertResult[Contact]:
        transaction = self._transaction()
        identity = (contact.tenant_id, contact.channel, contact.channel_user_key)
        lock_or_conflict(transaction, IDENTITIES, identity)
        identities = transaction.rows(IDENTITIES)
        existing = identities.get(identity)
        if existing is not None:
            return Existing(transaction.latest_rows(CONTACTS)[existing])
        identities[identity] = contact.contact_id
        transaction.rows(CONTACTS)[contact.contact_id] = contact
        return Created(contact)

    async def get(self, contact_id: ContactId) -> Contact | None:
        return self._transaction().latest_rows(CONTACTS).get(contact_id)

    async def find(
        self, tenant_id: str, channel: ContactChannel, channel_user_key: str
    ) -> Contact | None:
        transaction = self._transaction()
        found = transaction.latest_rows(IDENTITIES).get((tenant_id, channel, channel_user_key))
        return None if found is None else transaction.latest_rows(CONTACTS).get(found)

    async def link_customer(
        self,
        contact_id: ContactId,
        customer_ref: str,
        *,
        tenant_id: str,
        source: LinkSource,
        now: datetime,
    ) -> InsertResult[ContactCustomer]:
        transaction = self._transaction()
        if contact_id not in transaction.latest_rows(CONTACTS):
            raise NotFound(f"contact {contact_id} does not exist")
        key = (contact_id, customer_ref)
        lock_or_conflict(transaction, LINKS, key)
        links = transaction.rows(LINKS)
        existing = links.get(key)
        if existing is not None:
            touched = replace(existing, last_used_at=max(existing.last_used_at, now))
            links[key] = touched
            return Existing(touched)
        link = ContactCustomer(
            contact_id=contact_id,
            customer_ref=customer_ref,
            tenant_id=tenant_id,
            source=source,
            linked_at=now,
            last_used_at=now,
        )
        links[key] = link
        return Created(link)

    async def linked_customers(self, contact_id: ContactId, *, limit: int) -> list[ContactCustomer]:
        links = [
            link
            for (owner, _), link in self._transaction().latest_rows(LINKS).items()
            if owner == contact_id
        ]
        links.sort(key=lambda link: (link.last_used_at, link.customer_ref), reverse=True)
        return links[:limit]
