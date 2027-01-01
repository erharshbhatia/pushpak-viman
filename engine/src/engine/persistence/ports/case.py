"""`CaseRepository` (`support_case`, `case_conversation`): core methods,
extensions (conversation links, customer reference, open cases of a customer), and objectives
(a case is one objective, with its intent and details)."""

from collections.abc import Mapping
from datetime import datetime
from typing import Protocol
from uuid import UUID

from engine.domain.case import Case, CaseId, CaseStatus
from engine.domain.values import JsonValue


class CaseRepository(Protocol):
    async def open(self, case: Case) -> Case:
        """Insert a new case (with its intent and details). Raises `AlreadyExists` if
        `case_id` is taken."""
        ...

    async def get(self, case_id: CaseId) -> Case | None: ...

    async def set_status(
        self, case_id: CaseId, *, status: CaseStatus, expected_version: int, now: datetime
    ) -> Case:
        """Set the status (version + 1). `closed_at` is `now` for `CLOSED`, else cleared.

        Raises `NotFound` for an unknown case and `ConcurrencyConflict` when the stored
        version is not `expected_version` (optimistic concurrency).
        """
        ...

    # --- dialogue ----------------------------------------------------------------------

    async def link_conversation(
        self, case_id: CaseId, conversation_id: UUID, *, tenant_id: str, now: datetime
    ) -> None:
        """Record that the conversation works on the case (idempotent). Raises `NotFound`
        for an unknown case."""
        ...

    async def set_customer(
        self, case_id: CaseId, *, customer_ref: str, expected_version: int
    ) -> Case:
        """Set the opaque customer reference once the customer is identified (version + 1).
        Raises `NotFound` and `ConcurrencyConflict` like `set_status`."""
        ...

    async def set_customer_if_unset(self, case_id: CaseId, *, customer_ref: str) -> Case | None:
        """Tag a case only if untagged. Return the existing case on conflict, None if absent."""
        ...

    async def list_conversations(self, case_id: CaseId, *, limit: int) -> list[UUID]:
        """Conversations linked to the case, most recently linked first (background replies
        go to the latest one)."""
        ...

    # --- objectives ------------------------------------------------------------

    async def set_details(
        self, case_id: CaseId, *, details: Mapping[str, JsonValue], expected_version: int
    ) -> Case:
        """Replace the objective's details (version + 1). Raises `NotFound` and
        `ConcurrencyConflict` like `set_status`."""
        ...

    async def sync_status(
        self, case_id: CaseId, *, status: CaseStatus, now: datetime
    ) -> Case | None:
        """Set the status derived from the objective's runs, unfenced (version + 1);
        `closed_at` is `now` for `CLOSED`, else cleared. A no-op returning None when the status
        is already `status`, the case is unknown, or it has no intent (a row written before
        objectives existed, possibly with several runs, is never re-statused). On Postgres it waits
        for a concurrent holder of the row, so it never fails a checkpoint; the memory twin raises
        `ConcurrencyConflict` instead while another open unit of work holds the case."""
        ...

    async def find_active_for_customer(
        self, tenant_id: str, customer_ref: str, *, limit: int
    ) -> list[Case]:
        """The customer's open objectives (`OPEN` or `WAITING`), most recently opened first."""
        ...

    async def list_for_conversation(
        self, conversation_id: UUID, *, opened_since: datetime, limit: int
    ) -> list[Case]:
        """Cases linked to the conversation and opened at or after `opened_since`, most
        recently opened first."""
        ...

    async def find_active_for_customer_intent(
        self, tenant_id: str, customer_ref: str, intent: str, *, limit: int
    ) -> list[Case]:
        """The customer's open objectives (`OPEN` or `WAITING`) with this intent, most recently
        opened first."""
        ...
