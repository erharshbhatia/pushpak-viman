"""Postgres `CaseRepository`: optimistic `version` on changes; conversation links;
objective queries."""

from collections.abc import Mapping
from datetime import datetime
from uuid import UUID

from sqlalchemy import bindparam, select, update
from sqlalchemy.dialects.postgresql import JSONB, insert

from engine.domain.case import ACTIVE_CASE_STATUSES, Case, CaseId, CaseStatus
from engine.domain.values import JsonValue
from engine.persistence.ports.errors import AlreadyExists, ConcurrencyConflict, NotFound
from engine.persistence.postgres.mappers.case import case_from_row, case_to_row
from engine.persistence.postgres.source import ConnectionSource
from engine.persistence.postgres.tables import case_conversation as cc
from engine.persistence.postgres.tables import support_case as c


class PostgresCaseRepository:
    def __init__(self, connection: ConnectionSource) -> None:
        self._connection = connection

    async def open(self, case: Case) -> Case:
        statement = (
            insert(c)
            .values(**case_to_row(case))
            .on_conflict_do_nothing(index_elements=[c.c.case_id])
            .returning(c.c.case_id)
        )
        if (await self._connection().execute(statement)).first() is None:
            raise AlreadyExists(f"case {case.case_id} already exists")
        return case

    async def get(self, case_id: CaseId) -> Case | None:
        row = (await self._connection().execute(select(c).where(c.c.case_id == case_id))).first()
        return case_from_row(row._mapping) if row is not None else None

    async def set_status(
        self, case_id: CaseId, *, status: CaseStatus, expected_version: int, now: datetime
    ) -> Case:
        statement = (
            update(c)
            .where(c.c.case_id == case_id, c.c.version == expected_version)
            .values(
                status=status.value,
                closed_at=now if status is CaseStatus.CLOSED else None,
                version=expected_version + 1,
            )
            .returning(c)
        )
        row = (await self._connection().execute(statement)).first()
        if row is not None:
            return case_from_row(row._mapping)
        if await self.get(case_id) is None:
            raise NotFound(f"case {case_id} does not exist")
        raise ConcurrencyConflict(f"case {case_id} changed since version {expected_version}")

    # --- conversation links ---------------------------------------------------------------

    async def link_conversation(
        self, case_id: CaseId, conversation_id: UUID, *, tenant_id: str, now: datetime
    ) -> None:
        if await self.get(case_id) is None:
            raise NotFound(f"case {case_id} does not exist")
        statement = (
            insert(cc)
            .values(
                case_id=case_id, conversation_id=conversation_id, tenant_id=tenant_id, linked_at=now
            )
            .on_conflict_do_nothing(index_elements=[cc.c.case_id, cc.c.conversation_id])
        )
        await self._connection().execute(statement)

    async def set_customer(
        self, case_id: CaseId, *, customer_ref: str, expected_version: int
    ) -> Case:
        statement = (
            update(c)
            .where(c.c.case_id == case_id, c.c.version == expected_version)
            .values(customer_ref=customer_ref, version=expected_version + 1)
            .returning(c)
        )
        row = (await self._connection().execute(statement)).first()
        if row is not None:
            return case_from_row(row._mapping)
        if await self.get(case_id) is None:
            raise NotFound(f"case {case_id} does not exist")
        raise ConcurrencyConflict(f"case {case_id} changed since version {expected_version}")

    async def set_customer_if_unset(self, case_id: CaseId, *, customer_ref: str) -> Case | None:
        statement = (
            update(c)
            .where(c.c.case_id == case_id, c.c.customer_ref.is_(None))
            .values(customer_ref=customer_ref, version=c.c.version + 1)
            .returning(c)
        )
        row = (await self._connection().execute(statement)).first()
        return case_from_row(row._mapping) if row is not None else await self.get(case_id)

    async def list_conversations(self, case_id: CaseId, *, limit: int) -> list[UUID]:
        query = (
            select(cc.c.conversation_id)
            .where(cc.c.case_id == case_id)
            .order_by(cc.c.linked_at.desc(), cc.c.conversation_id.desc())
            .limit(limit)
        )
        return list((await self._connection().execute(query)).scalars().all())

    # --- objectives ----------------------------------------------------------------

    async def set_details(
        self, case_id: CaseId, *, details: Mapping[str, JsonValue], expected_version: int
    ) -> Case:
        statement = (
            update(c)
            .where(c.c.case_id == case_id, c.c.version == expected_version)
            .values(
                details=bindparam("details", dict(details), type_=JSONB),
                version=expected_version + 1,
            )
            .returning(c)
        )
        row = (await self._connection().execute(statement)).first()
        if row is not None:
            return case_from_row(row._mapping)
        if await self.get(case_id) is None:
            raise NotFound(f"case {case_id} does not exist")
        raise ConcurrencyConflict(f"case {case_id} changed since version {expected_version}")

    async def sync_status(
        self, case_id: CaseId, *, status: CaseStatus, now: datetime
    ) -> Case | None:
        statement = (
            update(c)
            .where(
                c.c.case_id == case_id,
                c.c.intent.is_not(None),
                c.c.status != status.value,
            )
            .values(
                status=status.value,
                closed_at=now if status is CaseStatus.CLOSED else None,
                version=c.c.version + 1,
            )
            .returning(c)
        )
        row = (await self._connection().execute(statement)).first()
        return case_from_row(row._mapping) if row is not None else None

    async def find_active_for_customer(
        self, tenant_id: str, customer_ref: str, *, limit: int
    ) -> list[Case]:
        query = (
            select(c)
            .where(
                c.c.tenant_id == tenant_id,
                c.c.customer_ref == customer_ref,
                c.c.status.in_([s.value for s in ACTIVE_CASE_STATUSES]),
            )
            .order_by(c.c.opened_at.desc(), c.c.case_id.desc())
            .limit(limit)
        )
        rows = (await self._connection().execute(query)).all()
        return [case_from_row(row._mapping) for row in rows]

    async def list_for_conversation(
        self, conversation_id: UUID, *, opened_since: datetime, limit: int
    ) -> list[Case]:
        query = (
            select(c)
            .join(cc, cc.c.case_id == c.c.case_id)
            .where(cc.c.conversation_id == conversation_id, c.c.opened_at >= opened_since)
            .order_by(c.c.opened_at.desc(), c.c.case_id.desc())
            .limit(limit)
        )
        rows = (await self._connection().execute(query)).all()
        return [case_from_row(row._mapping) for row in rows]

    async def find_active_for_customer_intent(
        self, tenant_id: str, customer_ref: str, intent: str, *, limit: int
    ) -> list[Case]:
        # The status filter is also what lets `ix_support_case_customer_open` (partial:
        # `status <> 'CLOSED'`) serve the query, and keeps finished rows out of the LIMIT.
        query = (
            select(c)
            .where(
                c.c.tenant_id == tenant_id,
                c.c.customer_ref == customer_ref,
                c.c.intent == intent,
                c.c.status.in_([s.value for s in ACTIVE_CASE_STATUSES]),
            )
            .order_by(c.c.opened_at.desc(), c.c.case_id.desc())
            .limit(limit)
        )
        rows = (await self._connection().execute(query)).all()
        return [case_from_row(row._mapping) for row in rows]
