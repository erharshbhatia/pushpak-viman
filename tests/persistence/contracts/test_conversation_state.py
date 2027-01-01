"""Contract suite: `ConversationStateRepository` (both backends): lease CAS + version fence."""

from collections.abc import Callable
from dataclasses import replace
from datetime import timedelta

import pytest

from engine.domain.conversation import (
    ConfirmedCustomer,
    ConversationId,
    ConversationState,
    ConversationStateRecord,
    ObjectiveAgenda,
)
from engine.persistence.ports.errors import LeaseLost, NotFound
from engine.persistence.ports.results import Created, Existing
from engine.persistence.ports.uow import UnitOfWork
from tests.persistence.contracts.builders import (
    AT,
    LEASE,
    OWNER,
    new_id,
    seed_conversation,
    state_record,
)

type Factory = Callable[[], UnitOfWork]
LATER = AT + timedelta(minutes=5)


async def _seed(
    uow_factory: Factory,
    state: Callable[[ConversationState], ConversationState] = lambda state: state,
) -> ConversationStateRecord:
    async with uow_factory() as uow:
        conv = await seed_conversation(uow)
        record = state_record(conv)
        record = replace(record, state=state(record.state))
        assert await uow.conversation_states.create(record) == Created(record)
        await uow.commit()
    return record


async def test_create_then_load_round_trips_and_duplicate_is_existing(uow_factory: Factory) -> None:
    record = await _seed(uow_factory)
    async with uow_factory() as uow:
        assert await uow.conversation_states.load(record.conversation_id) == record
        assert await uow.conversation_states.create(record) == Existing(record)


async def test_acquire_save_release_bumps_version(uow_factory: Factory) -> None:
    record = await _seed(uow_factory)
    agenda = ObjectiveAgenda(active=new_id(), queued=(new_id(),))
    new_state = record.state.model_copy(update={"objectives": agenda, "unclear_turns": 1})
    async with uow_factory() as uow:
        leased = await uow.conversation_states.acquire_lease(
            record.conversation_id, owner=OWNER, until=AT + LEASE, now=AT
        )
        assert leased is not None
        assert (leased.lease_owner, leased.version) == (OWNER, 1)
        saved = await uow.conversation_states.save(
            record.conversation_id, new_state, expected_version=1, owner=OWNER, now=LATER
        )
        assert (saved.version, saved.updated_at, saved.state) == (2, LATER, new_state)
        await uow.conversation_states.release_lease(record.conversation_id, owner=OWNER)
        await uow.commit()
    async with uow_factory() as uow:
        stored = await uow.conversation_states.load(record.conversation_id)
    assert stored is not None
    assert (stored.version, stored.state, stored.lease_owner, stored.lease_expires_at) == (
        2,
        new_state,
        None,
        None,
    )


async def test_lease_held_by_another_owner_until_it_expires(uow_factory: Factory) -> None:
    record = await _seed(uow_factory)
    async with uow_factory() as uow:
        await uow.conversation_states.acquire_lease(
            record.conversation_id, owner=OWNER, until=AT + LEASE, now=AT
        )
        await uow.commit()
    async with uow_factory() as uow:
        held = await uow.conversation_states.acquire_lease(
            record.conversation_id, owner="worker-b", until=AT + 2 * LEASE, now=AT
        )
        assert held is None
        again = await uow.conversation_states.acquire_lease(
            record.conversation_id, owner=OWNER, until=AT + 2 * LEASE, now=AT
        )
        assert again is not None
        assert again.lease_expires_at == AT + 2 * LEASE
        await uow.commit()
    expired_at = AT + 3 * LEASE
    async with uow_factory() as uow:
        taken = await uow.conversation_states.acquire_lease(
            record.conversation_id, owner="worker-b", until=expired_at + LEASE, now=expired_at
        )
        assert taken is not None
        assert taken.lease_owner == "worker-b"
        await uow.commit()


async def test_save_preserves_customer_confirmed_after_lease_acquired(uow_factory: Factory) -> None:
    record = await _seed(uow_factory)
    cid = record.conversation_id
    async with uow_factory() as uow:
        leased = await uow.conversation_states.acquire_lease(
            cid, owner=OWNER, until=AT + LEASE, now=AT
        )
        await uow.commit()
    assert leased is not None
    assert leased.state.confirmed_customer is None
    async with uow_factory() as uow:
        await uow.conversation_states.confirm_customer(cid, "cust:a", now=AT)
        await uow.commit()
    async with uow_factory() as uow:
        saved = await uow.conversation_states.save(
            cid,
            leased.state.model_copy(update={"unclear_turns": 1}),
            expected_version=leased.version,
            owner=OWNER,
            now=AT,
        )
        await uow.commit()
    assert saved.version == leased.version + 1
    assert saved.state.unclear_turns == 1
    assert saved.state.confirmed_ref == "cust:a"
    assert saved.state.confirmed_customer == ConfirmedCustomer(ref="cust:a", confirmed_at=AT)


async def test_clear_confirmation_removes_only_the_confirmation_judged_lapsed(
    uow_factory: Factory,
) -> None:
    record = await _seed(uow_factory)
    cid = record.conversation_id
    later = AT + timedelta(minutes=5)
    async with uow_factory() as uow:
        await uow.conversation_states.confirm_customer(cid, "cust:a", now=later)
        await uow.commit()
    async with uow_factory() as uow:
        # A confirmation made since the lapse was judged carries another time: kept.
        assert not await uow.conversation_states.clear_confirmation(cid, confirmed_at=AT)
        assert not await uow.conversation_states.clear_confirmation(cid, confirmed_at=None)
        await uow.commit()
    async with uow_factory() as uow:
        kept = await uow.conversation_states.load(cid)
        assert kept is not None
        assert kept.state.confirmed_ref == "cust:a"
        assert await uow.conversation_states.clear_confirmation(cid, confirmed_at=later)
        await uow.commit()
    async with uow_factory() as uow:
        cleared = await uow.conversation_states.load(cid)
    assert cleared is not None
    assert cleared.state.confirmed_customer is None
    assert cleared.version == record.version


async def test_save_without_lease_or_with_stale_version_raises_lease_lost(
    uow_factory: Factory,
) -> None:
    record = await _seed(uow_factory)
    async with uow_factory() as uow:
        with pytest.raises(LeaseLost):
            await uow.conversation_states.save(
                record.conversation_id, record.state, expected_version=1, owner=OWNER, now=AT
            )
    async with uow_factory() as uow:
        await uow.conversation_states.acquire_lease(
            record.conversation_id, owner=OWNER, until=AT + LEASE, now=AT
        )
        await uow.commit()
    async with uow_factory() as uow:
        with pytest.raises(LeaseLost):
            await uow.conversation_states.save(
                record.conversation_id, record.state, expected_version=7, owner=OWNER, now=AT
            )


@pytest.mark.parametrize("incoming_phone", [None, "445550000001"])
async def test_save_atomically_preserves_phone_written_after_lease(
    uow_factory: Factory, incoming_phone: str | None
) -> None:
    record = await _seed(uow_factory)
    cid = record.conversation_id
    async with uow_factory() as uow:
        leased = await uow.conversation_states.acquire_lease(
            cid, owner=OWNER, until=AT + LEASE, now=AT
        )
        await uow.commit()
    assert leased is not None
    async with uow_factory() as uow:
        await uow.conversation_states.set_contact_phone(cid, "445552222222")
        await uow.commit()
    stale = leased.state.model_copy(
        update={
            "contact": leased.state.contact.model_copy(update={"phone": incoming_phone}),
            "unclear_turns": 2,
        }
    )
    async with uow_factory() as uow:
        saved = await uow.conversation_states.save(
            cid, stale, expected_version=leased.version, owner=OWNER, now=LATER
        )
        await uow.commit()
    assert saved.state.contact.phone == "445552222222"
    assert saved.state.unclear_turns == 2
    assert saved.version == leased.version + 1
    async with uow_factory() as uow:
        assert await uow.conversation_states.load(cid) == saved


async def test_save_without_stored_phone_keeps_incoming_phone(uow_factory: Factory) -> None:
    record = await _seed(uow_factory)
    async with uow_factory() as uow:
        leased = await uow.conversation_states.acquire_lease(
            record.conversation_id, owner=OWNER, until=AT + LEASE, now=AT
        )
        assert leased is not None
        incoming = leased.state.model_copy(
            update={"contact": leased.state.contact.model_copy(update={"phone": "445550000001"})}
        )
        saved = await uow.conversation_states.save(
            record.conversation_id, incoming, expected_version=leased.version, owner=OWNER, now=AT
        )
        assert saved.state.contact.phone == "445550000001"


async def test_release_by_non_owner_leaves_the_lease(uow_factory: Factory) -> None:
    record = await _seed(uow_factory)
    async with uow_factory() as uow:
        await uow.conversation_states.acquire_lease(
            record.conversation_id, owner=OWNER, until=AT + LEASE, now=AT
        )
        await uow.conversation_states.release_lease(record.conversation_id, owner="worker-b")
        await uow.commit()
    async with uow_factory() as uow:
        stored = await uow.conversation_states.load(record.conversation_id)
    assert stored is not None
    assert stored.lease_owner == OWNER


async def test_acquire_on_unknown_conversation_raises_not_found(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        assert await uow.conversation_states.load(ConversationId(new_id())) is None
        with pytest.raises(NotFound):
            await uow.conversation_states.acquire_lease(
                ConversationId(new_id()), owner=OWNER, until=AT + LEASE, now=AT
            )


async def test_set_contact_phone_keeps_version_and_lease_and_survives_unknown_rows(
    uow_factory: Factory,
) -> None:
    record = await _seed(uow_factory)
    async with uow_factory() as uow:
        await uow.conversation_states.acquire_lease(
            record.conversation_id, owner=OWNER, until=AT + LEASE, now=AT
        )
        await uow.commit()
    async with uow_factory() as uow:
        await uow.conversation_states.set_contact_phone(record.conversation_id, "445550000001")
        await uow.commit()
    async with uow_factory() as uow:
        stored = await uow.conversation_states.load(record.conversation_id)
        with pytest.raises(NotFound):
            await uow.conversation_states.set_contact_phone(
                ConversationId(new_id()), "445550000001"
            )
    assert stored is not None
    assert stored.state.contact.phone == "445550000001"
    assert stored.state.contact.verified_phone is None
    assert (stored.version, stored.lease_owner) == (record.version, OWNER)


async def test_only_the_channel_sets_the_verified_phone(uow_factory: Factory) -> None:
    record = await _seed(uow_factory)
    cid = record.conversation_id
    async with uow_factory() as uow:
        leased = await uow.conversation_states.acquire_lease(
            cid, owner=OWNER, until=AT + LEASE, now=AT
        )
        await uow.conversation_states.set_contact_phone(cid, "445550000001", verified=True)
        await uow.conversation_states.set_contact_phone(cid, "445559999999")
        await uow.commit()
    assert leased is not None
    # A turn that began before keeps what was stored meanwhile.
    async with uow_factory() as uow:
        saved = await uow.conversation_states.save(
            cid, leased.state, expected_version=leased.version, owner=OWNER, now=LATER
        )
        await uow.commit()
    contact = saved.state.contact
    assert (contact.phone, contact.verified_phone) == ("445559999999", "445550000001")
    assert contact.verified_address == "445550000001"
