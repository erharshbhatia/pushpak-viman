"""`contact` / `contact_customer` rows ↔ `Contact` / `ContactCustomer`."""

from typing import Any

from sqlalchemy import RowMapping

from engine.domain.contact import Contact, ContactChannel, ContactCustomer, ContactId, LinkSource


def contact_to_row(contact: Contact) -> dict[str, Any]:
    return {
        "contact_id": contact.contact_id,
        "tenant_id": contact.tenant_id,
        "channel": contact.channel.value,
        "channel_user_key": contact.channel_user_key,
        "created_at": contact.created_at,
    }


def contact_from_row(row: RowMapping) -> Contact:
    return Contact(
        contact_id=ContactId(row["contact_id"]),
        tenant_id=row["tenant_id"],
        channel=ContactChannel(row["channel"]),
        channel_user_key=row["channel_user_key"],
        created_at=row["created_at"],
    )


def link_to_row(link: ContactCustomer) -> dict[str, Any]:
    return {
        "contact_id": link.contact_id,
        "customer_ref": link.customer_ref,
        "tenant_id": link.tenant_id,
        "source": link.source.value,
        "linked_at": link.linked_at,
        "last_used_at": link.last_used_at,
    }


def link_from_row(row: RowMapping) -> ContactCustomer:
    return ContactCustomer(
        contact_id=ContactId(row["contact_id"]),
        customer_ref=row["customer_ref"],
        tenant_id=row["tenant_id"],
        source=LinkSource(row["source"]),
        linked_at=row["linked_at"],
        last_used_at=row["last_used_at"],
    )
