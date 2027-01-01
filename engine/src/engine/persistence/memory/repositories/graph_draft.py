"""Memory twin of `PostgresGraphDraftRepository`."""

from dataclasses import replace

from engine.domain.graph_record import GraphDraft
from engine.persistence.memory.repositories.locking import lock_or_conflict
from engine.persistence.memory.source import TransactionSource
from engine.persistence.memory.store import Collection
from engine.persistence.ports.errors import ConcurrencyConflict, NotFound
from engine.persistence.ports.results import Created, Cursor, Existing, InsertResult, Page

type DraftKey = tuple[str, str]
DRAFTS: Collection[DraftKey, GraphDraft] = Collection("engine.graph_draft")


class MemoryGraphDraftRepository:
    def __init__(self, transaction: TransactionSource) -> None:
        self._transaction = transaction

    async def get(self, tenant_id: str, graph_id: str) -> GraphDraft | None:
        return self._transaction().latest_rows(DRAFTS).get((tenant_id, graph_id))

    async def create(self, draft: GraphDraft) -> InsertResult[GraphDraft]:
        transaction = self._transaction()
        key = (draft.tenant_id, draft.graph_id)
        lock_or_conflict(transaction, DRAFTS, key)
        rows = transaction.rows(DRAFTS)
        existing = rows.get(key)
        if existing is not None:
            return Existing(existing)
        rows[key] = draft
        return Created(draft)

    async def save(self, draft: GraphDraft, *, expected_revision: int) -> GraphDraft:
        rows, stored = self._locked(draft.tenant_id, draft.graph_id, expected_revision)
        saved = replace(
            stored,
            kind=draft.kind,
            base_version=draft.base_version,
            spec=draft.spec,
            layout=draft.layout,
            scenarios=draft.scenarios,
            updated_at=draft.updated_at,
            updated_by=draft.updated_by,
            revision=expected_revision + 1,
        )
        rows[(draft.tenant_id, draft.graph_id)] = saved
        return saved

    async def delete(
        self, tenant_id: str, graph_id: str, *, expected_revision: int | None = None
    ) -> GraphDraft:
        rows, stored = self._locked(tenant_id, graph_id, expected_revision)
        del rows[(tenant_id, graph_id)]
        return stored

    async def list_drafts(
        self, tenant_id: str, *, limit: int, after: Cursor | None = None
    ) -> Page[GraphDraft]:
        rows = self._transaction().latest_rows(DRAFTS)
        ids = sorted(
            g for (tenant, g) in rows if tenant == tenant_id and (after is None or g > after.token)
        )
        items = tuple(rows[(tenant_id, g)] for g in ids[:limit])
        cursor = Cursor(items[-1].graph_id) if len(ids) > limit else None
        return Page(items=items, next_cursor=cursor)

    def _locked(
        self, tenant_id: str, graph_id: str, revision: int | None
    ) -> tuple[dict[DraftKey, GraphDraft], GraphDraft]:
        """Lock the draft and check its revision (when given), like a conditional write."""
        transaction = self._transaction()
        lock_or_conflict(transaction, DRAFTS, (tenant_id, graph_id))
        rows = transaction.rows(DRAFTS)
        stored = rows.get((tenant_id, graph_id))
        if stored is None:
            raise NotFound(f"graph {graph_id} has no draft")
        if revision is not None and stored.revision != revision:
            raise ConcurrencyConflict(
                f"draft {graph_id} is at revision {stored.revision}, not {revision}"
            )
        return rows, stored
