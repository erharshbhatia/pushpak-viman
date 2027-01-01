"""Contacts: channel identities and the customer references they have confirmed.

`customer_ref` is opaque (`<scheme>:<id>`, chosen by the graph), so no tenant's identifier
scheme reaches the schema.
"""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import NewType
from uuid import UUID

ContactId = NewType("ContactId", UUID)


class ContactChannel(StrEnum):
    WEB = "WEB"
    WHATSAPP = "WHATSAPP"
    EMAIL = "EMAIL"
    SOCIAL = "SOCIAL"
    VOICE = "VOICE"
    CLI = "CLI"


def contact_channel_of(adapter: str) -> ContactChannel | None:
    """The contact channel an adapter named after it serves (`web` -> `WEB`), for the callers
    that are not told the contact channel (states saved before it was recorded, preview
    worlds); None when the adapter name is not a contact channel (`webchat`)."""
    try:
        return ContactChannel(adapter.upper())
    except ValueError:
        return None


class LinkSource(StrEnum):
    """Who established a contact ↔ customer link."""

    CUSTOMER_CONFIRMED = "CUSTOMER_CONFIRMED"
    AGENT = "AGENT"
    IMPORT = "IMPORT"


@dataclass(frozen=True, slots=True, kw_only=True)
class Contact:
    contact_id: ContactId
    tenant_id: str
    channel: ContactChannel
    channel_user_key: str
    """The channel's user identifier (a phone number, a session user); PII."""
    created_at: datetime


@dataclass(frozen=True, slots=True, kw_only=True)
class ContactCustomer:
    contact_id: ContactId
    customer_ref: str
    tenant_id: str
    source: LinkSource
    linked_at: datetime
    last_used_at: datetime
