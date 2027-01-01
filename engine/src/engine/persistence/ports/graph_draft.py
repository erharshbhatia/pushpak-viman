"""`GraphDraftRepository` (`graph_draft`): one working copy per graph id."""

from typing import Protocol

from engine.domain.graph_record import GraphDraft
from engine.persistence.ports.results import Cursor, InsertResult, Page


class GraphDraftRepository(Protocol):
    async def get(self, tenant_id: str, graph_id: str) -> GraphDraft | None: ...

    async def create(self, draft: GraphDraft) -> InsertResult[GraphDraft]:
        """Insert `draft` if its graph id has no draft (`Created`); otherwise insert nothing
        and return the stored draft (`Existing`)."""
        ...

    async def save(self, draft: GraphDraft, *, expected_revision: int) -> GraphDraft:
        """Replace the draft's kind, base version, spec, layout, scenarios and `updated_*`
        with `draft`'s, setting `revision = expected_revision + 1`, only if the stored
        revision is `expected_revision`. Returns the stored draft.

        Raises `NotFound` if the graph id has no draft and `ConcurrencyConflict` if the
        revision moved on (someone else saved first)."""
        ...

    async def delete(
        self, tenant_id: str, graph_id: str, *, expected_revision: int | None = None
    ) -> GraphDraft:
        """Delete the draft and return it as it was. With `expected_revision`, only at that
        revision.

        Raises `NotFound` if there is no draft and `ConcurrencyConflict` on a revision
        mismatch. Revisions restart at 1 for a new draft of the same graph id, so a caller
        that must delete one particular draft compares the returned `created_at` (and
        content) and rolls back on a mismatch (publish does)."""
        ...

    async def list_drafts(
        self, tenant_id: str, *, limit: int, after: Cursor | None = None
    ) -> Page[GraphDraft]:
        """Drafts of a tenant ordered by graph id (code-point order), at most `limit` per
        page."""
        ...
