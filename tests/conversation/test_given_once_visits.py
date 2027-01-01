"""Which offers a run has answered is read from its whole visit log, however long
the run is: an offer answered beyond the first page of visits still counts."""

from datetime import timedelta

import pytest

from engine.conversation.wake_context import VISIT_PAGE, ConversationValues
from engine.domain.placement import PLACED_KEY, PlacedAnswer
from engine.domain.values import JsonValue
from engine.domain.visit import NodeVisit, VisitStatus
from engine.persistence.memory.store import MemoryStore
from engine.persistence.memory.uow import MemoryUnitOfWork
from tests.persistence.contracts.builders import AT, TENANT, seed_traversal


def _given(key: str) -> PlacedAnswer:
    return PlacedAnswer(
        key=key,
        value="5678",
        observed_at=AT,
        max_age=timedelta(hours=1),
        label="••78",
        confirm="You gave ••78 earlier.",
        given=True,
    )


@pytest.mark.parametrize("answered_at", [VISIT_PAGE, VISIT_PAGE + 1, 2 * VISIT_PAGE + 50, None])
async def test_an_offer_answered_late_in_a_long_run_still_counts(answered_at: int | None) -> None:
    store = MemoryStore()
    async with MemoryUnitOfWork(store) as uow:
        run = await seed_traversal(uow)
        placed: dict[str, JsonValue] = {
            key: _given(key).as_json() for key in ("g/first", "h/another")
        }
        case = await uow.cases.get(run.case_id)
        assert case is not None
        await uow.cases.set_details(
            run.case_id, details={PLACED_KEY: placed}, expected_version=case.version
        )
        for seq in range(1, 2 * VISIT_PAGE + 61):
            audit: dict[str, JsonValue] = {
                "origin": "PLACEMENT",
                "ref": "g/first",
                "outcome": "kept",
                "label": "••78",
            }
            await uow.node_visits.append(
                NodeVisit(
                    traversal_id=run.id,
                    visit_seq=seq,
                    tenant_id=TENANT,
                    frame_depth=0,
                    graph_id="survey",
                    graph_version=1,
                    node_id=f"n{seq}",
                    node_type="SET",
                    status=VisitStatus.COMPLETED,
                    edge_label="next",
                    to_node_id=f"n{seq + 1}",
                    result={"audit": {"prefilled": audit}} if seq == answered_at else {},
                    started_at=AT,
                    ended_at=AT,
                )
            )
        await uow.commit()
    async with MemoryUnitOfWork(store) as uow:
        view = await ConversationValues().load(uow, run, None)
    assert sorted(view.placed) == ([] if answered_at else ["g/first", "h/another"])
