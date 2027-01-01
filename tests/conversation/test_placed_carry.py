"""Placed answers of an ended request carried to the next run of the same workflow: the
selection rules on their own, the objectives book on memory and Postgres, and a whole chat (a request stopped before the question its message answered, then
the same request tapped)."""

from datetime import UTC, datetime, timedelta
from uuid import UUID

from engine.conversation.objectives import ObjectiveBook
from engine.conversation.payloads import intent_payload
from engine.conversation.placed_carry import (
    CarryScope,
    EarlierObjective,
    carried,
    question_of,
    source_of,
)
from engine.conversation.placement import Placement, ProposedAnswer, WorkflowMaps
from engine.conversation.reading import Control, Reading, Request, When
from engine.domain.case import CaseId
from engine.domain.conversation import ConfirmedCustomer, ConversationId
from engine.domain.ids import IdGenerator
from engine.domain.placement import PlacedAnswer, placed_answers
from engine.domain.traversal import TraversalId
from engine.domain.turn import Turn, TurnId
from engine.runtime.port import Started
from tests.conversation.given_chat import visiting
from tests.conversation.harness import ChatHarness, texts
from tests.conversation.test_given_values_turns import REFERENCE, value

__all__ = ["visiting"]

NOW = datetime(2026, 12, 30, 16, 0, tzinfo=UTC)
HOUR = timedelta(hours=1)
REF = "toy_ref/ask_ref"
PLAIN = "toy_ref/ask_plain"
NOTE = "toy_ref/ask_note"
KEYS = frozenset({REF, PLAIN, NOTE})
NOBODY_CONFIRMED = CarryScope(confirmed=None)


def answer(
    key: str, value: str = "D-55", *, at: datetime = NOW, given: bool = False
) -> PlacedAnswer:
    return PlacedAnswer(
        key=key, value=value, observed_at=at, max_age=HOUR, label=value, jump=True, given=given
    )


def earlier(
    *answers: PlacedAnswer,
    account: str | None = None,
    opened: datetime = NOW,
    live: bool = False,
    n: int = 1,
) -> EarlierObjective:
    return EarlierObjective(
        id=CaseId(UUID(int=n)),
        account=account,
        opened_at=opened,
        placed={a.key: a for a in answers},
        live=live,
    )


def confirmed(ref: str, at: datetime = NOW - HOUR) -> ConfirmedCustomer:
    return ConfirmedCustomer(ref=ref, confirmed_at=at)


def keys_of(answers: list[PlacedAnswer]) -> list[str]:
    return [a.key for a in answers]


# --- the selection rules -------------------------------------------------------------------


def test_an_unreached_fresh_answer_is_carried_once_as_kept_and_never_as_a_jump() -> None:
    source = earlier(answer(PLAIN, at=NOW - timedelta(minutes=12)))
    found = carried(
        source, reached=frozenset(), keys=KEYS, held=frozenset(), confirmed=None, now=NOW
    )
    assert keys_of(found) == [PLAIN]
    assert found[0].observed_at == NOW - timedelta(minutes=12)  # carrying never makes it younger
    assert found[0].jump is False


def test_an_answer_past_the_placed_age_is_not_carried() -> None:
    source = earlier(answer(PLAIN, at=NOW - HOUR - timedelta(seconds=1)))
    assert not carried(
        source, reached=frozenset(), keys=KEYS, held=frozenset(), confirmed=None, now=NOW
    )


def test_an_answer_to_a_question_the_earlier_run_reached_is_not_carried() -> None:
    source = earlier(answer(REF), answer(PLAIN))
    found = carried(
        source, reached=frozenset({REF}), keys=KEYS, held=frozenset(), confirmed=None, now=NOW
    )
    assert keys_of(found) == [PLAIN]


def test_a_message_value_follows_the_node_it_belongs_to() -> None:
    value_key = f"{REF}#payer"
    assert question_of(value_key) == REF
    source = earlier(answer(value_key))
    keys = KEYS | {value_key}
    assert not carried(
        source, reached=frozenset({REF}), keys=keys, held=frozenset(), confirmed=None, now=NOW
    )
    assert keys_of(
        carried(source, reached=frozenset(), keys=keys, held=frozenset(), confirmed=None, now=NOW)
    ) == [value_key]


def test_the_current_message_wins_and_unmapped_or_given_answers_stay_behind() -> None:
    source = earlier(
        answer(REF), answer(PLAIN), answer(NOTE, given=True), answer("toy_ref/confirm")
    )
    found = carried(
        source, reached=frozenset(), keys=KEYS, held=frozenset({REF}), confirmed=None, now=NOW
    )
    assert keys_of(found) == [PLAIN]


def test_the_account_rule_of_the_given_values() -> None:
    tagged = earlier(answer(PLAIN), account="ref:1")
    assert source_of([tagged], None) is None
    assert source_of([tagged], confirmed("ref:2")) is None
    assert source_of([tagged], confirmed("ref:1")) == tagged
    untagged = earlier(answer(PLAIN, at=NOW - timedelta(minutes=30)))
    assert source_of([untagged], confirmed("ref:2")) == untagged
    # Untagged: only what was said after the current confirmation.
    before = confirmed("ref:2", at=NOW - timedelta(minutes=10))
    assert not carried(
        untagged, reached=frozenset(), keys=KEYS, held=frozenset(), confirmed=before, now=NOW
    )
    after = confirmed("ref:2", at=NOW - timedelta(minutes=40))
    assert carried(
        untagged, reached=frozenset(), keys=KEYS, held=frozenset(), confirmed=after, now=NOW
    )


def test_only_the_newest_earlier_objective_is_read_and_never_a_live_one() -> None:
    older = earlier(answer(PLAIN), opened=NOW - timedelta(minutes=20), n=1)
    newer = earlier(opened=NOW - timedelta(minutes=5), n=2)
    assert source_of([older, newer], None) == newer  # what the newer one used is not revived
    live = earlier(answer(PLAIN), opened=NOW - timedelta(minutes=5), live=True, n=3)
    assert source_of([older, live], None) is None  # "another one" beside a live request
    other_account = earlier(opened=NOW - timedelta(minutes=1), account="ref:9", n=4)
    assert source_of([older, other_account], None) == older


# --- the objectives book (memory and Postgres) -------------------------------------------------


def _book(chat: ChatHarness, ids: IdGenerator) -> ObjectiveBook:
    return ObjectiveBook(
        uow_factory=chat.uow_factory,
        runtime=chat.engine.runtime.runtime,
        clock=chat.clock,
        ids=ids,
        tenant_id="default",
        repeat_window=timedelta(hours=24),
        maps=WorkflowMaps(chat.engine.runtime.graphs).of,
    )


async def _conversation(chat: ChatHarness) -> ConversationId:
    return ConversationId((await chat.start()).conversation_id)


async def _objective(
    book: ObjectiveBook,
    conversation_id: ConversationId,
    ids: IdGenerator,
    *answers: PlacedAnswer,
    intent: str = "TOY_REF",
    account: str | None = None,
) -> CaseId:
    recorded = await book.record(
        intent, {}, conversation_id=conversation_id, customer_ref=account, turn=TurnId(ids.new())
    )
    await book.place(recorded.id, list(answers))
    return recorded.id


async def _start(
    book: ObjectiveBook,
    objective: CaseId,
    conversation_id: ConversationId,
    ids: IdGenerator,
    *,
    carry: CarryScope | None = NOBODY_CONFIRMED,
) -> TraversalId:
    started = await book.start(
        objective,
        "toy_ref@1",
        turn=Turn(id=TurnId(ids.new()), button=intent_payload("TOY_REF")),
        conversation_id=conversation_id,
        carry=carry,
    )
    assert isinstance(started, Started)
    return started.traversal_id


async def _placed(chat: ChatHarness, objective: CaseId) -> dict[str, str]:
    async with chat.uow_factory() as uow:
        case = await uow.cases.get(objective)
    assert case is not None
    return {key: a.value for key, a in placed_answers(case.details).items()}


async def test_the_book_carries_what_an_ended_run_never_reached(
    visiting: ChatHarness, seeded_ids: IdGenerator
) -> None:
    book = _book(visiting, seeded_ids)
    conversation_id = await _conversation(visiting)
    now = visiting.clock.now()
    first = await _objective(book, conversation_id, seeded_ids)
    run = await _start(book, first, conversation_id, seeded_ids)  # waits at ask_ref
    await book.place(first, [answer(REF, "07/52384/26", at=now), answer(PLAIN, at=now)])
    await visiting.engine.runtime.runtime.cancel(run, "test: ended")

    second = await _objective(book, conversation_id, seeded_ids)
    await _start(book, second, conversation_id, seeded_ids)
    assert await _placed(visiting, second) == {PLAIN: "D-55"}  # ask_ref was reached


async def test_the_book_carries_nothing_from_another_workflow_or_past_the_age(
    visiting: ChatHarness, seeded_ids: IdGenerator
) -> None:
    book = _book(visiting, seeded_ids)
    conversation_id = await _conversation(visiting)
    now = visiting.clock.now()
    await _objective(book, conversation_id, seeded_ids, answer(PLAIN, at=now), intent="TOY_STATUS")
    other = await _objective(book, conversation_id, seeded_ids)
    await _start(book, other, conversation_id, seeded_ids)
    assert await _placed(visiting, other) == {}

    old = await _objective(book, conversation_id, seeded_ids, answer(NOTE, at=now))
    assert old
    visiting.clock.advance(HOUR + timedelta(seconds=1))
    late = await _objective(book, conversation_id, seeded_ids)
    await _start(book, late, conversation_id, seeded_ids)
    assert await _placed(visiting, late) == {}


async def test_the_book_never_crosses_accounts(
    visiting: ChatHarness, seeded_ids: IdGenerator
) -> None:
    book = _book(visiting, seeded_ids)
    now = visiting.clock.now()
    for contact, confirmed_now, kept in (
        ("5550000011", confirmed("ref:2"), {}),
        ("5550000012", None, {}),
        ("5550000013", confirmed("ref:1"), {PLAIN: "D-55"}),
    ):
        conversation_id = ConversationId((await visiting.start(contact=contact)).conversation_id)
        await _objective(book, conversation_id, seeded_ids, answer(PLAIN, at=now), account="ref:1")
        later = await _objective(book, conversation_id, seeded_ids)
        await _start(
            book, later, conversation_id, seeded_ids, carry=CarryScope(confirmed=confirmed_now)
        )
        assert await _placed(visiting, later) == kept


async def test_the_book_keeps_the_current_message_and_carries_once(
    visiting: ChatHarness, seeded_ids: IdGenerator
) -> None:
    book = _book(visiting, seeded_ids)
    conversation_id = await _conversation(visiting)
    now = visiting.clock.now()
    await _objective(
        book, conversation_id, seeded_ids, answer(PLAIN, at=now), answer(NOTE, "x", at=now)
    )
    second = await _objective(book, conversation_id, seeded_ids, answer(NOTE, "said now", at=now))
    run = await _start(book, second, conversation_id, seeded_ids)
    assert await _placed(visiting, second) == {PLAIN: "D-55", NOTE: "said now"}

    # The second run reaches the ticket and note questions (it uses both), then ends.
    await visiting.engine.runtime.runtime.deliver_turn(
        run, Turn(id=TurnId(seeded_ids.new()), text=REFERENCE)
    )
    await visiting.engine.runtime.runtime.cancel(run, "test: ended")
    third = await _objective(book, conversation_id, seeded_ids)
    await _start(book, third, conversation_id, seeded_ids)
    assert await _placed(visiting, third) == {}  # the second run used both: carried once


async def test_another_one_of_a_kind_carries_nothing(
    visiting: ChatHarness, seeded_ids: IdGenerator
) -> None:
    book = _book(visiting, seeded_ids)
    conversation_id = await _conversation(visiting)
    await _objective(book, conversation_id, seeded_ids, answer(PLAIN, at=visiting.clock.now()))
    another = await _objective(book, conversation_id, seeded_ids)
    await _start(book, another, conversation_id, seeded_ids, carry=None)
    assert await _placed(visiting, another) == {}


# --- a whole chat ---------------------------------------------------------------------------


async def test_a_request_ended_before_its_question_carries_the_answer_to_the_tapped_one(
    visiting: ChatHarness,
) -> None:
    """The opening message answers a later question; the request ends
    before reaching it; the same request tapped later uses that answer (keep-or-change for
    free text, as the original placement would have), and the question is not asked plainly."""
    await visiting.start()
    visiting.placer.placements.append(
        Placement(
            request="show my reference",
            answers=[ProposedAnswer(question=PLAIN, value="D-55", quote="D-55")],
        )
    )
    opened = await visiting.say(
        "show my reference, ticket D-55",
        reading=Reading(requests=[Request(intent="TOY_REF", when=When.NOW, confidence=0.9)]),
    )
    assert "Which application reference?" in texts(opened.messages)
    assert opened.understanding is not None
    assert opened.understanding.placement is not None
    assert [a.key for a in opened.understanding.placement.answers] == [PLAIN]
    await visiting.say("stop", reading=Reading(control=Control.STOP))

    visiting.clock.advance(timedelta(minutes=11))
    tapped = await visiting.say(button=intent_payload("TOY_REF"))
    assert "Which application reference?" in texts(tapped.messages)
    reached = await visiting.say(REFERENCE, reading=value(REFERENCE))
    shown = texts(reached.messages)
    assert 'I noticed you said "D-55". Is that the one to use?' in shown
    assert "Which ticket number?" not in shown
