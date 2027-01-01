"""Stored conversation states of every age parse; the new keys default."""

from datetime import UTC, datetime
from uuid import UUID

from engine.domain.conversation import ConfirmedCustomer, ConversationState, ObjectiveAgenda

AT = datetime(2026, 12, 8, 9, 0, tzinfo=UTC)
CONTACT = {"id": "018f0000-0000-7000-8000-000000000001", "channel": "cli", "user_key": "98"}
LEGACY_ROW = {
    "contact": CONTACT,
    "language": "en",
    "case_id": "018f0000-0000-7000-8000-0000000000aa",
    "customer_refs": ["acct:1"],
    "customer_context": None,
    "confirmed_customer_ref": "acct:1",
    "focus_stack": [
        {
            "traversal_id": "018f0000-0000-7000-8000-0000000000bb",
            "graph": "toy@1",
            "title": "Toy",
            "from_continuity": False,
        }
    ],
    "deferred_intents": [{"intent": "OTHER", "graph": "other@1", "confidence": 0.9}],
    "offer": None,
    "continuity_checked": True,
    "handoff_traversal_id": None,
    "unclear_turns": 1,
    "last_turn_id": "018f0000-0000-7000-8000-0000000000cc",
}


def test_a_legacy_row_with_every_old_key_still_loads() -> None:
    """The focus stack, deferred intents, offer and untimed confirmation are
    dropped when read (no migration); the shared case becomes the active objective."""
    state = ConversationState.model_validate(LEGACY_ROW)
    assert state.objectives == ObjectiveAgenda(active=UUID("018f0000-0000-7000-8000-0000000000aa"))
    assert state.confirmed_customer is None
    assert state.confirmed_ref is None
    assert state.asking is None
    dumped = state.model_dump(mode="json")
    assert not {"focus_stack", "offer", "case_id", "confirmed_customer_ref"} & dumped.keys()


def test_a_new_row_round_trips_agenda_and_timed_confirmation() -> None:
    active, paused, queued = (UUID(int=n) for n in (1, 2, 3))
    state = ConversationState.model_validate(
        {
            **LEGACY_ROW,
            "objectives": {"active": str(active), "paused": [str(paused)], "queued": [str(queued)]},
            "confirmed_customer": {"ref": "acct:2", "confirmed_at": AT.isoformat()},
        }
    )
    assert state.objectives == ObjectiveAgenda(active=active, paused=(paused,), queued=(queued,))
    assert state.confirmed_customer == ConfirmedCustomer(ref="acct:2", confirmed_at=AT)
    assert state.confirmed_ref == "acct:2"
    dumped = state.model_dump(mode="json")
    assert ConversationState.model_validate(dumped) == state
