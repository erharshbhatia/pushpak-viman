"""Postgres `ContactRepository`: idempotent identities and customer links."""

from datetime import datetime

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert

from engine.domain.contact import Contact, ContactChannel, ContactCustomer, ContactId, LinkSource
from engine.persistence.ports.errors import ConcurrencyConflict, NotFound
from engine.persistence.ports.results import Created, Existing, InsertResult
from engine.persistence.postgres.mappers.contact import (
    contact_from_row,
    contact_to_row,
    link_from_row,
    link_to_row,
)
from engine.persistence.postgres.source import ConnectionSource
from engine.persistence.postgres.tables import contact as ct
from engine.persistence.postgres.tables import contact_customer as cc


class PostgresContactRepository:
    def __init__(self, connection: ConnectionSource) -> None:
        self._connection = connection

    async def get_or_create(self, contact: Contact) -> InsertResult[Contact]:
        statement = (
            insert(ct)
            .values(**contact_to_row(contact))
            .on_conflict_do_nothing(constraint="uq_contact_channel_user")
            .returning(ct.c.contact_id)
        )
        if (await self._connection().execute(statement)).first() is not None:
            return Created(contact)
        existing = await self.find(contact.tenant_id, contact.channel, contact.channel_user_key)
        if existing is None:
            raise ConcurrencyConflict("contact identity vanished")
        return Existing(existing)

    async def get(self, contact_id: ContactId) -> Contact | None:
        row = (
            await self._connection().execute(select(ct).where(ct.c.contact_id == contact_id))
        ).first()
        return None if row is None else contact_from_row(row._mapping)

    async def find(
        self, tenant_id: str, channel: ContactChannel, channel_user_key: str
    ) -> Contact | None:
        query = select(ct).where(
            ct.c.tenant_id == tenant_id,
            ct.c.channel == channel.value,
            ct.c.channel_user_key == channel_user_key,
        )
        row = (await self._connection().execute(query)).first()
        return None if row is None else contact_from_row(row._mapping)

    async def link_customer(
        self,
        contact_id: ContactId,
        customer_ref: str,
        *,
        tenant_id: str,
        source: LinkSource,
        now: datetime,
    ) -> InsertResult[ContactCustomer]:
        # Checked first: a foreign-key violation would abort the caller's transaction.
        if await self.get(contact_id) is None:
            raise NotFound(f"contact {contact_id} does not exist")
        link = ContactCustomer(
            contact_id=contact_id,
            customer_ref=customer_ref,
            tenant_id=tenant_id,
            source=source,
            linked_at=now,
            last_used_at=now,
        )
        statement = (
            insert(cc)
            .values(**link_to_row(link))
            .on_conflict_do_nothing(index_elements=[cc.c.contact_id, cc.c.customer_ref])
            .returning(cc.c.contact_id)
        )
        if (await self._connection().execute(statement)).first() is not None:
            return Created(link)
        touched = (
            update(cc)
            .where(cc.c.contact_id == contact_id, cc.c.customer_ref == customer_ref)
            .values(last_used_at=func.greatest(cc.c.last_used_at, now))
            .returning(cc)
        )
        row = (await self._connection().execute(touched)).first()
        if row is None:
            raise ConcurrencyConflict(f"link {customer_ref!r} vanished")
        return Existing(link_from_row(row._mapping))

    async def linked_customers(self, contact_id: ContactId, *, limit: int) -> list[ContactCustomer]:
        query = (
            select(cc)
            .where(cc.c.contact_id == contact_id)
            .order_by(cc.c.last_used_at.desc(), cc.c.customer_ref.desc())
            .limit(limit)
        )
        rows = (await self._connection().execute(query)).all()
        return [link_from_row(row._mapping) for row in rows]
