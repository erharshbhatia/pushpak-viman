"""Row builders for the contract suites (both backends share them)."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID

from engine.domain.case import Case, CaseId, CaseOwner, CaseStatus
from engine.domain.clock import FrozenClock
from engine.domain.contact import Contact, ContactChannel, ContactId
from engine.domain.conversation import (
    ContactInfo,
    Conversation,
    ConversationId,
    ConversationOwner,
    ConversationState,
    ConversationStateRecord,
    ConversationStatus,
    OutboxMessage,
    OutboxStatus,
    TurnDirection,
    TurnRecord,
)
from engine.domain.facts import Fact, FactSource, Provenance
from engine.domain.graph_record import GraphDraft, GraphKindName, GraphStatus, PublishedGraph
from engine.domain.ids import seeded_id_generator
from engine.domain.traversal import Frame, Traversal, TraversalId, TraversalStatus
from engine.domain.turn import TurnId
from engine.expr.unknown import Value
from engine.persistence.ports.uow import UnitOfWork

AT = datetime(2026, 9, 27, 9, 30, tzinfo=UTC)
TENANT = "t1"
GRAPH_ID = "survey"
OWNER = "worker-a"
LEASE = timedelta(seconds=30)

_ids = seeded_id_generator(FrozenClock(AT), seed=7)


def new_id() -> UUID:
    return _ids.new()


def published_graph(
    graph_id: str = GRAPH_ID, version: int = 1, checksum: str = "c1"
) -> PublishedGraph:
    return PublishedGraph(
        tenant_id=TENANT,
        graph_id=graph_id,
        version=version,
        kind=GraphKindName.ROOT,
        status=GraphStatus.PUBLISHED,
        checksum=checksum,
        spec={"graph": {"id": graph_id, "version": version}, "nodes": {"a": {"type": "COMPLETE"}}},
        published_at=AT,
        published_by="test",
    )


def case(case_id: UUID | None = None) -> Case:
    return Case(
        case_id=CaseId(case_id or new_id()),
        tenant_id=TENANT,
        status=CaseStatus.OPEN,
        owner=CaseOwner.AUTOMATION,
        priority=3,
        version=1,
        opened_at=AT,
    )


def fact(value: Value, source: FactSource = FactSource.COMPUTED) -> Fact:
    return Fact(
        value=value,
        provenance=Provenance(source=source, observed_at=AT),
    )


def traversal(
    case_id: CaseId,
    *,
    graph_id: str = GRAPH_ID,
    status: TraversalStatus = TraversalStatus.RUNNING,
    owner: str | None = OWNER,
    lease_until: datetime | None = AT + LEASE,
) -> Traversal:
    return Traversal(
        id=TraversalId(new_id()),
        tenant_id=TENANT,
        case_id=case_id,
        graph_id=graph_id,
        graph_version=1,
        status=status,
        frames=(Frame(graph_id=graph_id, graph_version=1, cursor="start"),),
        version=1,
        created_at=AT,
        updated_at=AT,
        lease_owner=owner,
        lease_expires_at=lease_until if owner is not None else None,
        completed_at=AT if status.is_terminal else None,
    )


def finished(t: Traversal, status: TraversalStatus = TraversalStatus.COMPLETED) -> Traversal:
    return replace(t, status=status, completed_at=AT, outcome="DONE")


async def seed_graph_and_case(uow: UnitOfWork, graph_id: str = GRAPH_ID) -> Case:
    """The rows a traversal references (real foreign keys in Postgres)."""
    await uow.graphs.publish(published_graph(graph_id))
    return await uow.cases.open(case())


async def seed_traversal(
    uow: UnitOfWork,
    *,
    status: TraversalStatus = TraversalStatus.RUNNING,
    owner: str | None = OWNER,
    lease_until: datetime | None = AT + LEASE,
) -> Traversal:
    stored_case = await seed_graph_and_case(uow)
    built = traversal(stored_case.case_id, status=status, owner=owner, lease_until=lease_until)
    return (await uow.traversals.create(built)).value


DECIMAL = Decimal("1234.50")


# --- dialogue ----------------------------------------------------------------------------


async def seed_contact(uow: UnitOfWork, user_key: str | None = None) -> Contact:
    """A contact row (conversations reference it with a real foreign key in Postgres)."""
    built = Contact(
        contact_id=ContactId(new_id()),
        tenant_id=TENANT,
        channel=ContactChannel.CLI,
        channel_user_key=user_key or f"98{new_id().int % 10**8:08d}",
        created_at=AT,
    )
    return (await uow.contacts.get_or_create(built)).value


def conversation(contact_id: UUID, *, channel: str = "cli") -> Conversation:
    return Conversation(
        conversation_id=ConversationId(new_id()),
        tenant_id=TENANT,
        contact_id=contact_id,
        channel=channel,
        status=ConversationStatus.OPEN,
        owner=ConversationOwner.AUTOMATION,
        started_at=AT,
        last_turn_at=AT,
    )


async def seed_conversation(uow: UnitOfWork) -> Conversation:
    contact = await seed_contact(uow)
    return (await uow.conversations.open(conversation(contact.contact_id))).value


def state_record(conversation: Conversation) -> ConversationStateRecord:
    return ConversationStateRecord(
        conversation_id=conversation.conversation_id,
        tenant_id=TENANT,
        version=1,
        state=ConversationState(
            contact=ContactInfo(id=conversation.contact_id, channel="CLI", user_key="5550000001")
        ),
        updated_at=AT,
    )


def inbound_turn(
    conversation: Conversation, *, msg_id: str | None = None, at: datetime = AT
) -> TurnRecord:
    return TurnRecord(
        turn_id=TurnId(new_id()),
        tenant_id=TENANT,
        conversation_id=conversation.conversation_id,
        channel=conversation.channel,
        direction=TurnDirection.IN,
        channel_msg_id=msg_id or f"m-{new_id().hex}",
        content={"text": "hello", "button": None},
        created_at=at,
    )


def outbound_turn(conversation: Conversation, *, at: datetime = AT) -> TurnRecord:
    return TurnRecord(
        turn_id=TurnId(new_id()),
        tenant_id=TENANT,
        conversation_id=conversation.conversation_id,
        channel=conversation.channel,
        direction=TurnDirection.OUT,
        content={"text": "Hi!", "choices": []},
        created_at=at,
    )


def outbox_message(
    turn: TurnRecord, *, dedupe_key: str | None = None, due: datetime = AT, created: datetime = AT
) -> OutboxMessage:
    return OutboxMessage(
        outbox_id=new_id(),
        tenant_id=TENANT,
        conversation_id=turn.conversation_id,
        turn_id=turn.turn_id,
        channel=turn.channel,
        dedupe_key=dedupe_key or f"reply:{turn.turn_id}",
        payload={"text": "Hi!", "choices": [{"label": "Yes", "payload": "yes"}]},
        status=OutboxStatus.PENDING,
        attempts=0,
        next_attempt_at=due,
        created_at=created,
    )


# --- graph builder ----------------------------------------------------------------------


def graph_draft(graph_id: str = GRAPH_ID, *, revision: int = 1) -> GraphDraft:
    return GraphDraft(
        tenant_id=TENANT,
        graph_id=graph_id,
        kind=GraphKindName.ROOT,
        revision=revision,
        spec={"graph": {"id": graph_id}, "nodes": {}},
        layout={"nodes": {"a": {"x": 10, "y": 20}}},
        scenarios=({"name": "happy", "turns": ["hi"]},),
        created_at=AT,
        created_by="alice",
        updated_at=AT,
        updated_by="alice",
    )
