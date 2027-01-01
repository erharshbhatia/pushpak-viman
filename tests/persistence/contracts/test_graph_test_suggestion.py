from dataclasses import replace
from uuid import UUID

from engine.domain.coverage import CoverageCriterion
from engine.domain.graph_test_suggestion import SuggestionStatus, TestSuggestion
from engine.persistence.ports.results import Created, Existing
from engine.persistence.ports.uow import UnitOfWorkFactory
from tests.persistence.contracts.builders import TENANT


async def test_suggestion_store_filters_and_transitions(uow_factory: UnitOfWorkFactory) -> None:
    row = TestSuggestion(
        id=UUID(int=1),
        tenant_id=TENANT,
        graph_id="survey",
        draft_revision=2,
        spec_checksum="graph-checksum",
        path_id="test-route",
        criterion=CoverageCriterion.EDGES,
        scenario={"id": "generated-test-route", "script": [{"advance": "30s"}]},
        fixture_ref="stored",
        needs_model=True,
    )
    async with uow_factory() as uow:
        store = uow.graph_test_suggestions
        assert await store.create(row) == Created(row)
        assert await store.create(replace(row, needs_model=False)) == Existing(row)
        await uow.commit()
    async with uow_factory() as uow:
        store = uow.graph_test_suggestions
        assert await store.get(TENANT, row.id) == row
        assert await store.get("different-tenant", row.id) is None
        assert await store.list_for(TENANT, row.graph_id, row.spec_checksum, limit=1) == (row,)
        assert await store.list_for(TENANT, row.graph_id, "not-the-spec", limit=10) == ()
        changed = await store.mark(
            TENANT,
            row.id,
            expected=SuggestionStatus.NEW,
            status=SuggestionStatus.DISMISSED,
        )
        assert changed == replace(row, status=SuggestionStatus.DISMISSED)
        assert (
            await store.mark(
                TENANT,
                row.id,
                expected=SuggestionStatus.NEW,
                status=SuggestionStatus.ACCEPTED,
            )
            is None
        )
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.graph_test_suggestions.get(TENANT, row.id) == changed
