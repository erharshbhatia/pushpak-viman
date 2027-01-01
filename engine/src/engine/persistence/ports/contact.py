"""`ContactRepository` (`contact`, `contact_customer`): channel identities and the customer
references they confirmed. Used by `engine.contact.link_customer`
and the turn gateway."""

from datetime import datetime
from typing import Protocol

from engine.domain.contact import Contact, ContactChannel, ContactCustomer, ContactId, LinkSource
from engine.persistence.ports.results import InsertResult


class ContactRepository(Protocol):
    async def get_or_create(self, contact: Contact) -> InsertResult[Contact]:
        """Idempotent on `(tenant_id, channel, channel_user_key)`: returns the stored contact as
        `Existing` (its id, not `contact.contact_id`) when that identity is known."""
        ...

    async def get(self, contact_id: ContactId) -> Contact | None: ...

    async def find(
        self, tenant_id: str, channel: ContactChannel, channel_user_key: str
    ) -> Contact | None: ...

    async def link_customer(
        self,
        contact_id: ContactId,
        customer_ref: str,
        *,
        tenant_id: str,
        source: LinkSource,
        now: datetime,
    ) -> InsertResult[ContactCustomer]:
        """Remember that the contact confirmed `customer_ref`. `Created` for a new link;
        `Existing` (with `last_used_at` moved to `now`) when it was already linked.
        Raises `NotFound` when the contact does not exist."""
        ...

    async def linked_customers(self, contact_id: ContactId, *, limit: int) -> list[ContactCustomer]:
        """The contact's links, most recently used first, at most `limit`."""
        ...
