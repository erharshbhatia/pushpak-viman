"""`TurnReader`: the model chain inside the reading's budget.

Model-down behaviour only, through a stub runner that only fails; readings
themselves are tested live (`test_reading_cases_live.py`).
"""

from dataclasses import replace
from datetime import UTC, datetime
from uuid import uuid4

import pytest

from engine.conversation.consent import ConsentRequest, ModelConsentCheck
from engine.conversation.reader import ReadingBudget, ReadingRequest, TurnReader, Unread
from engine.conversation.reading_input import CustomerSummary, ReadingInput
from engine.conversation.reading_prompt import READING_INSTRUCTIONS, READING_PROMPT_VERSION
from engine.domain.clock import FrozenClock
from engine.models.port import ModelFailureKind, ModelNotConfigured
from engine.models.tiers import Tier, TierConfig
from tests.conversation.failing_runner import NEVER_IN_TIME, FailingAgentRunner

PRIMARY = TierConfig(
    tier=Tier.BINDING,
    model_id="primary",
    thinking_level="low",
    temperature=0.0,
    max_output_tokens=2048,
    timeout_s=5.0,
    safety_threshold="BLOCK_ONLY_HIGH",
)
FALLBACK = replace(PRIMARY, model_id="fallback")
SECOND = replace(PRIMARY, model_id="second")


def request() -> ReadingRequest:
    return ReadingRequest(
        tenant_id="t",
        conversation_id=uuid4(),
        turn_id=uuid4(),
        text="hello",
        input=ReadingInput(
            question=None,
            objectives=(),
            intents=(),
            recent=(),
            customer=CustomerSummary(),
            hazard_definition="danger",
        ),
    )


@pytest.fixture
def clock() -> FrozenClock:
    return FrozenClock(datetime(2026, 12, 8, tzinfo=UTC))


async def test_every_model_is_tried_in_order_after_a_fast_failure(clock: FrozenClock) -> None:
    runner = FailingAgentRunner.failing(clock, [ModelFailureKind.UNAVAILABLE])
    reader = TurnReader(
        runner, chain=(PRIMARY, FALLBACK, SECOND), budget=ReadingBudget(), clock=clock
    )

    result = await reader.read(request())

    assert isinstance(result, Unread)
    assert [a.model_id for a in result.attempts] == ["primary", "fallback", "second"]
    assert [a.position for a in result.attempts] == [0, 1, 2]
    assert {a.failure for a in result.attempts} == {ModelFailureKind.UNAVAILABLE}
    assert result.model_calls == 3
    assert [r.model.model_id for r in runner.runs if r.model is not None] == [
        "primary",
        "fallback",
        "second",
    ]
    assert {r.tier for r in runner.runs} == {Tier.BINDING}
    assert {r.budget.max_tool_calls for r in runner.runs} == {0}


@pytest.mark.parametrize("spoken", [False, True], ids=["typed", "voice"])
async def test_only_a_phone_call_adds_transcript_rules_to_the_same_single_reading(
    clock: FrozenClock, spoken: bool
) -> None:
    from engine.conversation.reader import VOICE_INSTRUCTIONS, VOICE_PROMPT_VERSION

    runner = FailingAgentRunner.failing(clock, [ModelFailureKind.UNAVAILABLE])
    reader = TurnReader(runner, chain=(PRIMARY,), budget=ReadingBudget(), clock=clock)
    ordinary = request()
    await reader.read(replace(ordinary, input=replace(ordinary.input, spoken=spoken)))

    (run,) = runner.runs
    assert run.instructions == READING_INSTRUCTIONS + (VOICE_INSTRUCTIONS if spoken else "")
    assert run.scope.prompt_ref == (VOICE_PROMPT_VERSION if spoken else READING_PROMPT_VERSION)
    assert run.input == ordinary.input.render(ordinary.text)


async def test_the_primary_is_capped_and_the_fallback_gets_what_is_left(
    clock: FrozenClock,
) -> None:
    runner = FailingAgentRunner.failing(clock, [NEVER_IN_TIME])
    reader = TurnReader(runner, chain=(PRIMARY, FALLBACK), budget=ReadingBudget(), clock=clock)

    result = await reader.read(request())

    assert isinstance(result, Unread)
    assert [r.budget.timeout_s for r in runner.runs] == [3.0, 5.0]
    assert {a.failure for a in result.attempts} == {ModelFailureKind.TIMEOUT}


async def test_no_attempt_starts_with_less_than_the_minimum_left(clock: FrozenClock) -> None:
    budget = ReadingBudget(timeout_s=5.0, primary_attempt_s=4.5, min_attempt_s=0.8)
    runner = FailingAgentRunner.failing(clock, [NEVER_IN_TIME])
    reader = TurnReader(runner, chain=(PRIMARY, FALLBACK), budget=budget, clock=clock)

    result = await reader.read(request())

    assert isinstance(result, Unread)
    assert [a.model_id for a in result.attempts] == ["primary"]  # 0.5 s left: no fallback


@pytest.mark.parametrize(
    "kind",
    [
        ModelFailureKind.INVALID_OUTPUT,
        ModelFailureKind.SAFETY_BLOCKED,
        ModelFailureKind.REJECTED,
        ModelFailureKind.BUDGET_EXCEEDED,
        ModelFailureKind.TRUNCATED,
    ],
)
async def test_any_typed_failure_moves_to_the_next_model(
    clock: FrozenClock, kind: ModelFailureKind
) -> None:
    runner = FailingAgentRunner.failing(clock, [kind, ModelFailureKind.UNAVAILABLE])
    reader = TurnReader(runner, chain=(PRIMARY, FALLBACK), budget=ReadingBudget(), clock=clock)

    result = await reader.read(request())

    assert isinstance(result, Unread)
    assert [a.failure for a in result.attempts] == [kind, ModelFailureKind.UNAVAILABLE]


async def test_a_configuration_fault_still_raises(clock: FrozenClock) -> None:
    class Unconfigured(FailingAgentRunner):
        async def run(self, req, tools):  # type: ignore[no-untyped-def]
            raise ModelNotConfigured("no key")

    reader = TurnReader(
        Unconfigured(clock=clock), chain=(PRIMARY,), budget=ReadingBudget(), clock=clock
    )

    with pytest.raises(ModelNotConfigured):
        await reader.read(request())


def test_a_reader_needs_a_model() -> None:
    with pytest.raises(ValueError, match="at least one model"):
        TurnReader(
            FailingAgentRunner(clock=FrozenClock(datetime(2026, 1, 1, tzinfo=UTC))),
            chain=(),
            budget=ReadingBudget(),
            clock=FrozenClock(datetime(2026, 1, 1, tzinfo=UTC)),
        )


def consent_request(spent_s: float = 0.0) -> ConsentRequest:
    return ConsentRequest(
        tenant_id="t",
        conversation_id=uuid4(),
        turn_id=uuid4(),
        question="Shall I send it?",
        options=("Yes", "No"),
        text="yes",
        spent_s=spent_s,
    )


async def test_a_failed_consent_check_is_not_consent(clock: FrozenClock) -> None:
    """`verified`: every model failing is no consent (the question is asked again)."""
    runner = FailingAgentRunner.failing(clock, [ModelFailureKind.UNAVAILABLE])
    check = ModelConsentCheck(
        runner, chain=(PRIMARY, FALLBACK), budget=ReadingBudget(), clock=clock
    )
    checked = await check.check(consent_request())
    assert (checked.consents, checked.verdict, len(checked.attempts)) == (False, None, 2)


async def test_no_consent_check_runs_when_the_reading_used_the_budget(clock: FrozenClock) -> None:
    """Review A-4: with less than `min_attempt_s` left after the reading, no model is called
    and the typed yes is not consent (it behaves as `form_only` for that turn)."""
    runner = FailingAgentRunner.failing(clock, [ModelFailureKind.UNAVAILABLE])
    check = ModelConsentCheck(runner, chain=(PRIMARY,), budget=ReadingBudget(), clock=clock)
    checked = await check.check(consent_request(spent_s=7.5))
    assert (checked.consents, checked.attempts) == (False, ())


def test_the_one_reading_prompt_carries_every_principle() -> None:
    """Covers, refusals and go-back are always in the prompt; the
    rejected bare-message and customer-facts principles are not."""
    from engine.conversation.reading_prompt import READING_INSTRUCTIONS, READING_PROMPT_VERSION

    assert READING_PROMPT_VERSION == (
        "engine.reading@10+covers2+refuse1+back1+serving1+timing1+refuses1+guard1+value1+more1"
        "+means1"
    )
    assert "covers, when an intent lists it" in READING_INSTRUCTIONS
    assert '"instead" when they want it now' in READING_INSTRUCTIONS
    assert '"back" when' in READING_INSTRUCTIONS
    assert "greets: true when" in READING_INSTRUCTIONS
    assert "requested_language: only when" in READING_INSTRUCTIONS
    assert "bare: true when" not in READING_INSTRUCTIONS
    assert "customer.facts" not in READING_INSTRUCTIONS
    # "now" by default, quoted after/instead, another, excludes.
    assert "- when: decide it from what the message means" in READING_INSTRUCTIONS
    assert 'when_quote: for "after" and "instead"' in READING_INSTRUCTIONS
    assert '"after" when they want it as well' not in READING_INSTRUCTIONS
    assert "- another: when the request is for the intent of a listed objective" in (
        READING_INSTRUCTIONS
    )
    assert "excludes the ids of the options ruled out" in READING_INSTRUCTIONS
    # S2b (+serving1): another compares with what the run serves; timing by meaning in any
    # script (Bengali-script deferral words were read as "now").
    assert "An objective's serving, when shown, is what its run works on" in READING_INSTRUCTIONS
    assert "whatever language or script it is in" in READING_INSTRUCTIONS
    assert "never leave that undecided" in READING_INSTRUCTIONS
    # S2 round 2 (+timing1): also/too is wanting both.
    assert "Wanting it also or too is wanting both" in READING_INSTRUCTIONS
    # Review 3: the rules check whole words, so a timing suffix is quoted as its whole word.
    assert "the whole word that carries it" in READING_INSTRUCTIONS
    # (+refuses1): a refusal of a paused or queued objective is read.
    assert "refuses: a listed objective that is not the ACTIVE one" in READING_INSTRUCTIONS
    # (+value1): a message that is only a value answers the pending question.
    assert "A message that only supplies a value" in READING_INSTRUCTIONS
    # (+means1): each request says in plain English what the message tells.
    assert "- means: what this message says about the request" in READING_INSTRUCTIONS


async def test_the_reading_is_forced_through_a_schema_listing_this_calls_intents(
    clock: FrozenClock,
) -> None:
    """Every model of the chain gets the same narrowed schema, the id check and
    function-calling mode ANY."""
    from engine.conversation.reading import Reading, Request
    from engine.models.agent_run import inline_schema_refs
    from engine.routing.catalog import IntentEntry

    view = IntentEntry(intent="VIEW", description="v", graph="v@1", graph_id="v", title="V")
    runner = FailingAgentRunner.failing(clock, [ModelFailureKind.UNAVAILABLE])
    reader = TurnReader(runner, chain=(PRIMARY, FALLBACK), budget=ReadingBudget(), clock=clock)
    ordinary = request()
    await reader.read(replace(ordinary, input=replace(ordinary.input, intents=(view,))))

    first, second = runner.runs
    assert first.forced_submit
    assert second.forced_submit
    assert first.declared_schema == second.declared_schema
    declared = inline_schema_refs(dict(first.declared_schema or {}))
    request_items = declared["properties"]["requests"]["items"]["properties"]
    assert request_items["intent"]["enum"] == ["VIEW", "other"]
    assert first.check is not None
    assert first.check(Reading(requests=[Request(intent="VIEW", confidence=1.0)])) is None
    flagged = first.check(Reading(requests=[Request(intent="VIEW_VIEW", confidence=1.0)]))
    assert flagged is not None
    assert "VIEW_VIEW" in flagged
