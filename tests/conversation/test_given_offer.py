"""Values given earlier, offered on every start and every return, at the `GivenOffer` layer: a start with no message to place (a tap, a yes to
"next up", a queued objective started) and a run's pending question (a paused run resumed,
a reply that does not fit it, a held question brought to the front). The placement reading is
the harness's constructed one (no fake model adapters)."""

from typing import Any
from uuid import UUID

from engine.conversation.given_offer import GivenOffer, OfferScope
from engine.conversation.given_values import GivenValue, value_form
from engine.conversation.placement import Placement, ProposedAnswer, ProposedReuse
from engine.domain.conversation import ConfirmedCustomer
from engine.graph.analysis.question_map import MapOption, MapQuestion, WorkflowMap
from engine.graph.compiled import GraphRef
from tests.conversation.harness import ConstructedPlacer
from tests.persistence.contracts.builders import AT

REF = GraphRef("w", 1)
RUN = UUID(int=1)
OTHER_RUN = UUID(int=2)
CASE = UUID(int=11)
TURN = UUID(int=21)
CONVERSATION = UUID(int=31)
ASK_ID = "w/ask_id"
ASK_NOTE = "w/ask_note"
PICK = "w/pick"


def _question(node: str, slot: str, **extra: Any) -> MapQuestion:
    return MapQuestion(
        key=f"w/{node}",
        graph=REF,
        node_id=node,
        node_type=extra.pop("node_type", "COLLECT"),
        prompt=f"{node}?",
        slot_type=extra.pop("slot_type", "string"),
        save_as=f"ctx.{slot}",
        customer=extra.pop("customer", True),
        **extra,
    )


MAP = WorkflowMap(
    root=REF,
    questions=(
        _question("ask_id", "identifier", slot_pattern=r"^[0-9]{10}$", pii=True),
        _question("ask_note", "note", slot_type="int"),
        _question(
            "pick",
            "kind",
            node_type="CHOOSE",
            slot_type=None,
            options=(MapOption("A", "A"), MapOption("B", "B")),
        ),
    ),
)


def _given(
    value: str, *, gid: str = "g1", run: UUID = OTHER_RUN, source: str = "v/ask"
) -> GivenValue:
    return GivenValue(
        id=gid,
        value=value,
        form=value_form(value),
        slot_type="string",
        source=source,
        asks="Your mobile?",
        pii=True,
        observed_at=AT,
        traversal_id=run,
        objective=CASE,
    )


class Remembered:
    """Implements `GivenValues` with a fixed recall; keeps the account each recall used."""

    def __init__(self, *values: GivenValue) -> None:
        self.values = values
        self.confirmed: list[ConfirmedCustomer | None] = []

    async def recall(
        self, conversation_id: UUID, *, confirmed: ConfirmedCustomer | None
    ) -> tuple[GivenValue, ...]:
        self.confirmed.append(confirmed)
        return self.values


def _offer(remembered: Remembered, placer: ConstructedPlacer) -> GivenOffer:
    return GivenOffer(
        given=remembered,
        placer=placer,
        maps=lambda ref: MAP if ref == "w@1" else None,
        tenant_id="t",
        timeout_s=2.5,
    )


def _scope(text: str = "") -> OfferScope:
    return OfferScope(conversation_id=CONVERSATION, turn_id=TURN, confirmed=None, text=text)


def _reuse(key: str = ASK_ID, *, quote: str = "", means_other: bool = False) -> Placement:
    return Placement(
        reuse=[
            ProposedReuse(question=key, given="g1", same=True, quote=quote, means_other=means_other)
        ]
    )


# --- a start with no message to place ---------------------------------------------------------


async def test_a_start_with_no_message_sends_only_the_questions_a_value_fits() -> None:
    placer = ConstructedPlacer()
    placer.placements.append(_reuse())
    offer = _offer(Remembered(_given("5550000001")), placer)
    record = await offer.at_start(_scope(), graph="w@1", intent="W", objective=CASE)
    assert record is not None
    (request,) = placer.requests
    assert request.text == ""
    assert [q.key for q in request.map.questions] == [ASK_ID]
    assert [(a.key, a.origin, a.shown) for a in record.answers] == [(ASK_ID, "given", "••••0001")]
    assert (record.trigger, record.intent, record.objective) == ("start", "W", CASE)
    assert record.offered_at is None


async def test_a_start_makes_no_model_call_when_no_value_fits() -> None:
    placer = ConstructedPlacer()
    offer = _offer(Remembered(_given("not a number")), placer)
    assert await offer.at_start(_scope("yes"), graph="w@1", intent="W") is None
    assert placer.requests == []


async def test_at_a_start_an_answer_in_the_message_wins_over_the_value_given_earlier() -> None:
    placer = ConstructedPlacer()
    placer.placements.append(
        Placement(
            request="yes",
            answers=[ProposedAnswer(question=ASK_ID, value="5550000002", quote="5550000002")],
            reuse=[ProposedReuse(question=ASK_ID, given="g1", same=True)],
        )
    )
    offer = _offer(Remembered(_given("5550000001")), placer)
    record = await offer.at_start(
        _scope("yes, use 5550000002"), graph="w@1", intent="W", objective=CASE
    )
    assert record is not None
    assert [(a.key, a.origin, a.value) for a in record.answers] == [
        (ASK_ID, "message", "5550000002")
    ]
    assert f"{ASK_ID}:given.answered" in record.dropped


# --- the pending question of a run ------------------------------------------------------------


async def test_a_return_offers_the_value_at_the_pending_question_itself() -> None:
    """A paused run resumed (or a held question brought to the front): the question the run
    waits at is sent as an ordinary question, not as the one on screen, so it can be offered."""
    placer = ConstructedPlacer()
    placer.placements.append(_reuse())
    offer = _offer(Remembered(_given("5550000001")), placer)
    record = await offer.at_question(
        _scope(), graph="w@1", node_id="ask_id", run=RUN, objective=CASE, trigger="return"
    )
    assert record is not None
    (request,) = placer.requests
    assert request.pending is None
    assert [q.key for q in request.map.questions] == [ASK_ID]
    assert request.timeout_s == 2.5
    assert [(a.key, a.origin) for a in record.answers] == [(ASK_ID, "given")]
    assert (record.trigger, record.objective, record.offered_at) == ("return", CASE, ASK_ID)


async def test_an_unfit_reply_is_offered_the_value_only_when_it_points_to_it() -> None:
    """A reply that does not fit the pending question gets the offer only when it points to
    the value given earlier ("the earlier one"); any other unfit reply keeps today's re-ask."""
    remembered = Remembered(_given("5550000001"))
    placer = ConstructedPlacer()
    placer.placements.append(_reuse(quote="the earlier one"))
    offer = _offer(remembered, placer)
    pointed = await offer.at_question(
        _scope("use the earlier one"),
        graph="w@1",
        node_id="ask_id",
        run=RUN,
        objective=CASE,
        trigger="unfit",
    )
    assert pointed is not None
    assert pointed.offered_at == ASK_ID
    assert placer.requests[-1].timeout_s == 2.5
    placer.placements.append(_reuse(quote=""))
    unpointed = await offer.at_question(
        _scope("what is this for?"),
        graph="w@1",
        node_id="ask_id",
        run=RUN,
        objective=CASE,
        trigger="unfit",
    )
    assert unpointed is None


async def test_a_value_meant_as_another_one_is_not_offered() -> None:
    placer = ConstructedPlacer()
    placer.placements.append(_reuse(quote="my other number", means_other=True))
    offer = _offer(Remembered(_given("5550000001")), placer)
    record = await offer.at_question(
        _scope("my other number"),
        graph="w@1",
        node_id="ask_id",
        run=RUN,
        objective=CASE,
        trigger="unfit",
    )
    assert record is None


async def test_the_runs_own_answer_to_that_question_is_never_offered_back() -> None:
    """What the run itself was told at this very question (then refused or routed back) is
    not "given earlier"; a value from another question or another run is."""
    placer = ConstructedPlacer()
    own = _given("5550000001", run=RUN, source=ASK_ID)
    offer = _offer(Remembered(own), placer)
    assert (
        await offer.at_question(
            _scope(), graph="w@1", node_id="ask_id", run=RUN, objective=CASE, trigger="return"
        )
        is None
    )
    assert placer.requests == []


async def test_no_offer_at_a_question_no_value_fits_or_that_is_unknown() -> None:
    placer = ConstructedPlacer()
    offer = _offer(Remembered(_given("5550000001")), placer)
    for node in ("pick", "ask_note", "missing"):
        assert (
            await offer.at_question(
                _scope(), graph="w@1", node_id=node, run=RUN, objective=CASE, trigger="return"
            )
            is None
        )
    assert placer.requests == []


async def test_no_offer_when_no_model_answers() -> None:
    placer = ConstructedPlacer()
    placer.placements.append(None)
    offer = _offer(Remembered(_given("5550000001")), placer)
    record = await offer.at_question(
        _scope(), graph="w@1", node_id="ask_id", run=RUN, objective=CASE, trigger="return"
    )
    assert record is None


async def test_the_confirmed_account_is_what_recall_applies() -> None:
    """The account rule lives in the recall: the offer passes the account
    confirmed now, so values of another account never reach this one."""
    remembered = Remembered()
    confirmed = ConfirmedCustomer(ref="acct:1", confirmed_at=AT)
    offer = _offer(remembered, ConstructedPlacer())
    scope = OfferScope(conversation_id=CONVERSATION, turn_id=TURN, confirmed=confirmed)
    await offer.at_question(
        scope, graph="w@1", node_id="ask_id", run=RUN, objective=CASE, trigger="return"
    )
    assert remembered.confirmed == [confirmed]
