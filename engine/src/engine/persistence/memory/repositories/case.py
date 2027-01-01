"""Memory twin of `PostgresCaseRepository`."""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import datetime
from uuid import UUID

from engine.domain.case import ACTIVE_CASE_STATUSES, Case, CaseId, CaseStatus
from engine.domain.values import JsonValue
from engine.persistence.memory.repositories.locking import lock_or_conflict
from engine.persistence.memory.source import TransactionSource
from engine.persistence.memory.store import Collection
from engine.persistence.ports.errors import AlreadyExists, ConcurrencyConflict, NotFound

CASES: Collection[CaseId, Case] = Collection("engine.support_case")


@dataclass(frozen=True, slots=True)
class _CaseLink:
    tenant_id: str
    linked_at: datetime


CASE_CONVERSATIONS: Collection[tuple[CaseId, UUID], _CaseLink] = Collection(
    "engine.case_conversation"
)


class MemoryCaseRepository:
    def __init__(self, transaction: TransactionSource) -> None:
        self._transaction = transaction

    async def open(self, case: Case) -> Case:
        transaction = self._transaction()
        lock_or_conflict(transaction, CASES, case.case_id)
        rows = transaction.rows(CASES)
        if case.case_id in rows:
            raise AlreadyExists(f"case {case.case_id} already exists")
        rows[case.case_id] = case
        return case

    async def get(self, case_id: CaseId) -> Case | None:
        return self._transaction().latest_rows(CASES).get(case_id)

    async def set_status(
        self, case_id: CaseId, *, status: CaseStatus, expected_version: int, now: datetime
    ) -> Case:
        transaction = self._transaction()
        lock_or_conflict(transaction, CASES, case_id)
        rows = transaction.rows(CASES)
        stored = rows.get(case_id)
        if stored is None:
            raise NotFound(f"case {case_id} does not exist")
        if stored.version != expected_version:
            raise ConcurrencyConflict(f"case {case_id} changed since version {expected_version}")
        updated = replace(
            stored,
            status=status,
            closed_at=now if status is CaseStatus.CLOSED else None,
            version=expected_version + 1,
        )
        rows[case_id] = updated
        return updated

    # --- conversation links ---------------------------------------------------------------

    async def link_conversation(
        self, case_id: CaseId, conversation_id: UUID, *, tenant_id: str, now: datetime
    ) -> None:
        transaction = self._transaction()
        if case_id not in transaction.latest_rows(CASES):
            raise NotFound(f"case {case_id} does not exist")
        key = (case_id, conversation_id)
        lock_or_conflict(transaction, CASE_CONVERSATIONS, key)
        rows = transaction.rows(CASE_CONVERSATIONS)
        if key not in rows:
            rows[key] = _CaseLink(tenant_id=tenant_id, linked_at=now)

    async def set_customer(
        self, case_id: CaseId, *, customer_ref: str, expected_version: int
    ) -> Case:
        transaction = self._transaction()
        lock_or_conflict(transaction, CASES, case_id)
        rows = transaction.rows(CASES)
        stored = rows.get(case_id)
        if stored is None:
            raise NotFound(f"case {case_id} does not exist")
        if stored.version != expected_version:
            raise ConcurrencyConflict(f"case {case_id} changed since version {expected_version}")
        updated = replace(stored, customer_ref=customer_ref, version=expected_version + 1)
        rows[case_id] = updated
        return updated

    async def set_customer_if_unset(self, case_id: CaseId, *, customer_ref: str) -> Case | None:
        transaction = self._transaction()
        lock_or_conflict(transaction, CASES, case_id)
        rows = transaction.rows(CASES)
        stored = rows.get(case_id)
        if stored is None or stored.customer_ref is not None:
            return stored
        updated = replace(stored, customer_ref=customer_ref, version=stored.version + 1)
        rows[case_id] = updated
        return updated

    async def list_conversations(self, case_id: CaseId, *, limit: int) -> list[UUID]:
        links = [
            (link.linked_at, conversation_id)
            for (linked_case, conversation_id), link in self._transaction()
            .latest_rows(CASE_CONVERSATIONS)
            .items()
            if linked_case == case_id
        ]
        links.sort(reverse=True)
        return [conversation_id for _, conversation_id in links[:limit]]

    # --- objectives ----------------------------------------------------------------

    async def set_details(
        self, case_id: CaseId, *, details: Mapping[str, JsonValue], expected_version: int
    ) -> Case:
        transaction = self._transaction()
        lock_or_conflict(transaction, CASES, case_id)
        rows = transaction.rows(CASES)
        stored = rows.get(case_id)
        if stored is None:
            raise NotFound(f"case {case_id} does not exist")
        if stored.version != expected_version:
            raise ConcurrencyConflict(f"case {case_id} changed since version {expected_version}")
        updated = replace(stored, details=dict(details), version=expected_version + 1)
        rows[case_id] = updated
        return updated

    async def sync_status(
        self, case_id: CaseId, *, status: CaseStatus, now: datetime
    ) -> Case | None:
        transaction = self._transaction()
        stored = transaction.latest_rows(CASES).get(case_id)
        if stored is None or stored.intent is None or stored.status is status:
            return None
        lock_or_conflict(transaction, CASES, case_id)
        rows = transaction.rows(CASES)
        current = rows[case_id]
        updated = replace(
            current,
            status=status,
            closed_at=now if status is CaseStatus.CLOSED else None,
            version=current.version + 1,
        )
        rows[case_id] = updated
        return updated

    async def find_active_for_customer(
        self, tenant_id: str, customer_ref: str, *, limit: int
    ) -> list[Case]:
        return self._newest(
            case
            for case in self._transaction().latest_rows(CASES).values()
            if case.tenant_id == tenant_id
            and case.customer_ref == customer_ref
            and case.status in ACTIVE_CASE_STATUSES
        )[:limit]

    async def list_for_conversation(
        self, conversation_id: UUID, *, opened_since: datetime, limit: int
    ) -> list[Case]:
        transaction = self._transaction()
        cases = transaction.latest_rows(CASES)
        linked = {
            case_id
            for case_id, linked_conversation in transaction.latest_rows(CASE_CONVERSATIONS)
            if linked_conversation == conversation_id
        }
        return self._newest(
            cases[case_id]
            for case_id in linked
            if case_id in cases and cases[case_id].opened_at >= opened_since
        )[:limit]

    async def find_active_for_customer_intent(
        self, tenant_id: str, customer_ref: str, intent: str, *, limit: int
    ) -> list[Case]:
        return self._newest(
            case
            for case in self._transaction().latest_rows(CASES).values()
            if case.tenant_id == tenant_id
            and case.customer_ref == customer_ref
            and case.intent == intent
            and case.status in ACTIVE_CASE_STATUSES
        )[:limit]

    @staticmethod
    def _newest(cases: Iterable[Case]) -> list[Case]:
        return sorted(cases, key=lambda case: (case.opened_at, case.case_id), reverse=True)
