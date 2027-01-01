"""Start inputs through the orchestrator: dispatch fills what the
starting graph accepts from the reading, the objective's details, the confirmed account and
the offers of the related finished run; the audit lands in `turn.understanding.start_inputs`.
Readings are constructed; the graphs are test-only (`fixtures/carry_graphs`)."""

from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import create_async_engine

from engine.conversation.manager import TurnReply
from engine.conversation.objectives import Objective
from engine.conversation.payloads import intent_payload
from engine.conversation.reading import Answer, AnswerKind, Reading, Request, When
from engine.conversation.start_inputs import StartFill, StartInputs
from engine.conversation.understanding import parse_understanding
from engine.domain.case import CaseId
from engine.domain.clock import FrozenClock
from engine.domain.conversation import ConversationId, ConversationState
from engine.domain.facts import Carried, CarriedFrom, Fact, FactSource, Provenance
from engine.domain.ids import IdGenerator
from engine.domain.traversal import TraversalStatus
from engine.domain.turn import Turn, TurnId
from engine.domain.values import JsonValue
from engine.observability.tracing import SpanKind, Tracer
from engine.routing.catalog import IntentEntry
from tests.conversation.carry_vocabulary import HOOK
from tests.conversation.harness import ChatHarness, chat_harness, texts
from tests.persistence.contracts.conftest import _truncate_engine_tables
from tests.runtime.test_tracing_spans import RecordingTracer

CARRY = Path(__file__).parent / "fixtures" / "carry_graphs"


@asynccontextmanager
async def carry_chat(
    clock: FrozenClock,
    ids: IdGenerator,
    *,
    database_url: str | None = None,
    start_inputs: StartInputs | None = None,
    tracer: Tracer | None = None,
) -> AsyncIterator[ChatHarness]:
    async with chat_harness(
        clock,
        ids,
        database_url=database_url,
        tracer=tracer,
        graphs_dir=CARRY,
        extension_hooks=[HOOK],
        start_inputs=start_inputs,
    ) as chat:
        yield chat


@pytest.fixture(params=["memory", "postgres"])
async def store(request: pytest.FixtureRequest) -> AsyncIterator[str | None]:
    """The database URL for the Postgres run (truncated afterwards), None for memory."""
    if request.param == "memory":
        yield None
        return
    url: str = request.getfixturevalue("postgres_url")
    try:
        yield url
    finally:
        engine = create_async_engine(url)
        try:
            await _truncate_engine_tables(engine)
        finally:
            await engine.dispose()


def _value(text: str) -> Reading:
    return Reading(
        answer=Answer(kind=AnswerKind.VALUE, value=text, whole_message=True, confidence=0.95)
    )


def _request(
    intent: str, details: Mapping[str, str], when: When = When.NOW, quote: str | None = None
) -> Reading:
    return Reading(
        requests=[
            Request(
                intent=intent,
                details=dict(details),
                when=when,
                when_quote=quote,
                confidence=0.95,
            )
        ]
    )


async def _audit(chat: ChatHarness, reply: TurnReply) -> Mapping[str, JsonValue]:
    """`turn.understanding.start_inputs` as stored at the turn's final save."""
    async with chat.uow_factory() as uow:
        turn = await uow.turns.get(TurnId(reply.turn_id))
    assert turn is not None
    understanding = parse_understanding(turn.understanding)
    assert understanding is not None
    return understanding.start_inputs


def _filled(audit: Mapping[str, JsonValue], name: str) -> dict[str, JsonValue] | None:
    filled = audit.get("filled", {})
    assert isinstance(filled, dict)
    record = filled.get(name)
    assert record is None or isinstance(record, dict)
    return record


async def _link(chat: ChatHarness, ref: str) -> None:
    """`toy_link` confirms `ref:<ref>` for the conversation (`engine.contact.link_customer`)."""
    asked = await chat.say(button=intent_payload("TOY_LINK"))
    assert "Which 4-digit reference?" in texts(asked.messages)
    await chat.say(ref, reading=_value(ref))


async def test_the_request_fills_both_inputs_and_both_questions_are_skipped(
    frozen_clock: FrozenClock, seeded_ids: IdGenerator, store: str | None
) -> None:
    async with carry_chat(frozen_clock, seeded_ids, database_url=store) as chat:
        reply = await chat.say(
            "statement for 1234, the previous period",
            reading=_request("TOY_STATEMENT", {"acct": "1234", "period": "PREVIOUS"}),
        )
        audit = await _audit(chat, reply)
        catalog = chat.reader.requests[-1].input.context()["intent_catalog"]

    assert "Statement for 1234, PREVIOUS." in texts(reply.messages)
    acct, period = _filled(audit, "acct"), _filled(audit, "period")
    assert acct is not None
    assert period is not None
    assert (acct["origin"], acct["source"]) == ("READING", "CUSTOMER")
    assert "value" not in acct  # PII: never in the audit
    assert (period["origin"], period["value"]) == ("READING", "PREVIOUS")
    assert isinstance(catalog, list)
    statement = next(i for i in catalog if isinstance(i, dict) and i["intent"] == "TOY_STATEMENT")
    assert statement["accepts"] == {
        "acct": "the customer's 4-digit reference, as they wrote it",
        "period": "which period",
    }


async def test_a_carried_value_the_slot_pattern_refuses_is_asked_for(
    frozen_clock: FrozenClock, seeded_ids: IdGenerator
) -> None:
    """A value from free text is never accepted where a typed answer would be refused."""
    async with carry_chat(frozen_clock, seeded_ids) as chat:
        reply = await chat.say(
            "statement for 12", reading=_request("TOY_STATEMENT", {"acct": "12"})
        )
        assert reply.understanding is not None
        run = await chat.traversal(reply.understanding.target_traversal_id)

    assert "Which 4-digit reference?" in texts(reply.messages)
    assert "acct" not in run.frames[0].ctx


@pytest.mark.parametrize(
    ("gap", "confirmed"), [(timedelta(minutes=59), True), (timedelta(minutes=61), False)]
)
async def test_the_confirmed_account_fills_while_it_lasts(
    frozen_clock: FrozenClock, seeded_ids: IdGenerator, gap: timedelta, confirmed: bool
) -> None:
    async with carry_chat(frozen_clock, seeded_ids) as chat:
        await _link(chat, "1234")
        chat.clock.advance(gap)
        reply = await chat.say(button=intent_payload("TOY_USAGE"))
        audit = await _audit(chat, reply)

    acct = _filled(audit, "acct")
    if confirmed:
        # A confirm-mode question restates the carried account (keep or change).
        assert "Use reference 1234?" in texts(reply.messages)
        assert acct is not None
        assert (acct["origin"], acct["source"]) == ("CUSTOMER_CONFIRMATION", "ENTERPRISE")
    else:
        assert "Which 4-digit reference?" in texts(reply.messages)
        assert acct is None


async def test_keeping_the_confirmed_account_moves_on(
    frozen_clock: FrozenClock, seeded_ids: IdGenerator
) -> None:
    async with carry_chat(frozen_clock, seeded_ids) as chat:
        await _link(chat, "1234")
        await chat.say(button=intent_payload("TOY_USAGE"))
        kept = await chat.say(button="Yes")
        assert kept.understanding is not None
        run = await chat.traversal(kept.understanding.target_traversal_id)

    assert "Which range?" in texts(kept.messages)
    assert run.frames[0].ctx["acct"].value == "1234"


@pytest.mark.parametrize(
    ("gap", "offered"), [(timedelta(hours=1), True), (timedelta(hours=25), False)]
)
async def test_a_finished_run_offers_its_values_to_the_next_start(
    frozen_clock: FrozenClock,
    seeded_ids: IdGenerator,
    store: str | None,
    gap: timedelta,
    offered: bool,
) -> None:
    async with carry_chat(frozen_clock, seeded_ids, database_url=store) as chat:
        await chat.say(button=intent_payload("TOY_STATEMENT"))
        await chat.say("5678", reading=_value("5678"))
        done = await chat.say(button="CURRENT")
        assert done.understanding is not None
        statement = await chat.traversal(done.understanding.target_traversal_id)
        assert statement.status is TraversalStatus.COMPLETED
        chat.clock.advance(gap)
        reply = await chat.say(button=intent_payload("TOY_USAGE"))
        audit = await _audit(chat, reply)

    acct = _filled(audit, "acct")
    if offered:
        assert "Use reference 5678?" in texts(reply.messages)
        assert acct is not None
        assert (acct["origin"], acct["ref"]) == ("OFFER", str(statement.id))
    else:
        # No start input after a day; the value itself is still offered.
        assert "Earlier you told me 5678. Is it all right to use it here?" in texts(reply.messages)
        assert acct is None


async def test_a_background_request_starts_at_once_with_its_details(
    frozen_clock: FrozenClock, seeded_ids: IdGenerator
) -> None:
    """The request kept beside the active one starts in the background in
    the same turn, with its objective's details; the account is not confirmed yet,
    so it holds its question. Decision 11: when the active request ends, having confirmed the
    account meanwhile, the quiet background run is started again and its fill skips the
    account question (`when_known: skip`): the statement is sent at once."""
    async with carry_chat(frozen_clock, seeded_ids) as chat:
        await chat.say(button=intent_payload("TOY_LINK"))
        noted = await chat.say(
            "also the statement for the previous period",
            reading=_request(
                "TOY_STATEMENT", {"period": "PREVIOUS"}, when=When.AFTER, quote="also"
            ),
        )
        assert texts(noted.messages).count("Which 4-digit reference?") == 1  # held
        audit = await _audit(chat, noted)
        done = await chat.say("1234", reading=_value("1234"))

    assert texts(done.messages).endswith("Statement for 1234, PREVIOUS.")
    assert "Which 4-digit reference?" not in texts(done.messages)
    background = audit.get("background")
    assert isinstance(background, dict)
    period = _filled(background, "period")
    assert period is not None
    assert period["origin"] == "OBJECTIVE"


class _Undeclared:
    """A fill that passes a name the graph does not accept: the runtime must refuse it."""

    async def fill(
        self,
        *,
        entry: IntentEntry,
        request: Request | None,
        objective: Objective,
        state: ConversationState,
        turn: Turn,
        conversation_id: ConversationId,
        now: datetime,
    ) -> StartFill:
        fact = Fact("x", Provenance(source=FactSource.CUSTOMER, observed_at=now))
        return StartFill(inputs={"nope": fact}, audit={"filled": {}})


async def test_inputs_the_runtime_refuses_start_the_run_without_them(
    frozen_clock: FrozenClock, seeded_ids: IdGenerator
) -> None:
    async with carry_chat(frozen_clock, seeded_ids, start_inputs=_Undeclared()) as chat:
        reply = await chat.say(button=intent_payload("TOY_STATEMENT"))
        audit = await _audit(chat, reply)

    assert "Which 4-digit reference?" in texts(reply.messages)
    assert audit["refused_at_start"] == {"nope": "NOT_ACCEPTED"}


class _OneUndeclared:
    """A fill with one good input and one the graph does not accept."""

    async def fill(
        self,
        *,
        entry: IntentEntry,
        request: Request | None,
        objective: Objective,
        state: ConversationState,
        turn: Turn,
        conversation_id: ConversationId,
        now: datetime,
    ) -> StartFill:
        carried = Carried(origin=CarriedFrom.READING, ref=str(turn.id))
        said = Provenance(source=FactSource.CUSTOMER, observed_at=now, carried=carried)
        record: dict[str, JsonValue] = {"origin": "READING", "source": "CUSTOMER"}
        return StartFill(
            inputs={"acct": Fact("1234", said), "nope": Fact("x", said)},
            audit={
                "filled": {
                    "acct": {**record, "slot": "acct"},
                    "nope": {**record, "slot": "nope"},
                }
            },
        )


async def test_only_the_refused_input_is_dropped_and_the_audit_says_so(
    frozen_clock: FrozenClock, seeded_ids: IdGenerator
) -> None:
    tracer = RecordingTracer()
    async with carry_chat(
        frozen_clock, seeded_ids, start_inputs=_OneUndeclared(), tracer=tracer
    ) as chat:
        reply = await chat.say(button=intent_payload("TOY_STATEMENT"))
        audit = await _audit(chat, reply)

    assert "Which period?" in texts(reply.messages)  # acct still skipped
    assert audit["refused_at_start"] == {"nope": "NOT_ACCEPTED"}
    assert _filled(audit, "acct") is not None
    assert _filled(audit, "nope") is None
    dropped = audit["dropped"]
    assert isinstance(dropped, dict)
    assert set(dropped) == {"nope"}
    metadata = tracer.of(SpanKind.TURN)[-1].handle.updates[-1]["metadata"]
    assert isinstance(metadata, dict)
    assert metadata["start_inputs.names"] == "acct:READING"


async def test_the_turn_span_names_the_inputs_and_their_origins_never_values(
    frozen_clock: FrozenClock, seeded_ids: IdGenerator
) -> None:
    tracer = RecordingTracer()
    async with carry_chat(frozen_clock, seeded_ids, tracer=tracer) as chat:
        await chat.say("statement for 1234", reading=_request("TOY_STATEMENT", {"acct": "1234"}))

    turn = tracer.of(SpanKind.TURN)[-1]
    metadata = turn.handle.updates[-1]["metadata"]
    assert isinstance(metadata, dict)
    assert metadata["start_inputs.names"] == "acct:READING"


# --- details from other runs ----------------------------------------------------------------


async def _statement_done(chat: ChatHarness) -> TurnReply:
    await chat.say(button=intent_payload("TOY_STATEMENT"))
    await chat.say("5678", reading=_value("5678"))
    done = await chat.say(button="CURRENT")
    assert done.understanding is not None
    finished = await chat.traversal(done.understanding.target_traversal_id)
    assert finished.status is TraversalStatus.COMPLETED
    return done


async def _objective_of(chat: ChatHarness, reply: TurnReply, intent: str) -> str:
    async with chat.uow_factory() as uow:
        record = await uow.conversation_states.load(ConversationId(reply.conversation_id))
        assert record is not None
        agenda = record.state.objectives
        lane = (agenda.background,) if agenda.background is not None else ()
        for objective in (*agenda.queued, *agenda.paused, *lane):
            case = await uow.cases.get(CaseId(objective))
            if case is not None and case.intent == intent:
                found: str = objective.hex
                return found
    raise AssertionError(f"no {intent} objective on the agenda")


async def test_a_queued_request_started_by_name_reads_the_run_that_just_finished(
    frozen_clock: FrozenClock, seeded_ids: IdGenerator, store: str | None
) -> None:
    """`start_input_from_objective_details`: the reading's
    `refers_to` names the queued objective itself, so it counts as none and the newest
    finished run of the conversation offers its values."""
    async with carry_chat(frozen_clock, seeded_ids, database_url=store) as chat:
        await chat.say(button=intent_payload("TOY_STATEMENT"))
        # The first request kept for after (the link) takes the background
        # lane and comes forward on its own; the usage is queued and offered.
        noted = await chat.say(
            "after this, link my reference and then the usage too",
            reading=Reading(
                requests=[
                    Request(
                        intent=intent, when=When.AFTER, when_quote="after this", confidence=0.95
                    )
                    for intent in ("TOY_LINK", "TOY_USAGE")
                ]
            ),
        )
        queued = await _objective_of(chat, noted, "TOY_USAGE")
        await chat.say("5678", reading=_value("5678"))
        handed = await chat.say(button="CURRENT")
        assert texts(handed.messages).endswith(
            "Earlier you told me 5678. Is it all right to use it here?"
        )
        await chat.say("5678", reading=_value("5678"))
        started = await chat.say(
            "yes, the usage now",
            reading=Reading(
                answer=Answer(
                    kind=AnswerKind.CONFIRM,
                    value="yes",
                    whole_message=False,
                    confidence=0.95,
                    quote="yes",
                ),
                requests=[
                    Request(intent="TOY_USAGE", refers_to=queued, when=When.NOW, confidence=0.95)
                ],
            ),
        )
        audit = await _audit(chat, started)

    assert "Use reference 5678?" in texts(started.messages)
    acct = _filled(audit, "acct")
    assert acct is not None
    # The link that came forward before it confirmed the account, which fills first.
    assert acct["origin"] == "CUSTOMER_CONFIRMATION"


async def test_another_intent_about_a_finished_objective_starts_with_its_values(
    frozen_clock: FrozenClock, seeded_ids: IdGenerator, store: str | None
) -> None:
    """`start_input_from_related_run`: "now the usage of that account" refers to the
    finished statement; it is a new request (not a repeat to confirm) whose related run is
    the statement's."""
    async with carry_chat(frozen_clock, seeded_ids, database_url=store) as chat:
        done = await _statement_done(chat)
        statement = await chat.traversal(done.understanding.target_traversal_id)  # type: ignore[union-attr]
        reply = await chat.say(
            "now show me the usage of that account too",
            reading=Reading(
                requests=[
                    Request(
                        intent="TOY_USAGE",
                        refers_to=statement.case_id.hex,
                        when=When.NOW,
                        confidence=0.9,
                    )
                ]
            ),
        )
        audit = await _audit(chat, reply)

    assert reply.understanding is not None
    assert reply.understanding.rule == "request.start"
    assert "Use reference 5678?" in texts(reply.messages)
    acct = _filled(audit, "acct")
    assert acct is not None
    assert (acct["origin"], acct["ref"]) == ("OFFER", str(statement.id))


async def test_a_value_the_message_does_not_say_is_not_a_start_input(
    frozen_clock: FrozenClock, seeded_ids: IdGenerator, store: str | None
) -> None:
    """`start_input_not_from_old_run`: the model put a reference from a turn 25 hours
    old into the request; it is not this message's, so it is not filled, and the old turns
    are not shown to the reading. The question itself offers the value given earlier."""
    async with carry_chat(frozen_clock, seeded_ids, database_url=store) as chat:
        await _statement_done(chat)
        chat.clock.advance(timedelta(hours=25))
        reply = await chat.say("show me my usage", reading=_request("TOY_USAGE", {"acct": "5678"}))
        audit = await _audit(chat, reply)
        shown = chat.reader.requests[-1].input.recent

    assert "Earlier you told me 5678. Is it all right to use it here?" in texts(reply.messages)
    assert _filled(audit, "acct") is None
    assert all("5678" not in line.text for line in shown)
