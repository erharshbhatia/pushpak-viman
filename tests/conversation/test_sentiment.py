"""Thresholds, repeats, tone hints, and what the reading call is given (no model)."""

from datetime import UTC, datetime
from uuid import uuid4

import pytest

from engine.conversation.line_phraser import ModelLinePhraser
from engine.conversation.lines import LineAsk, LineKind, LineRequest
from engine.conversation.lines_prompt import LINES_INSTRUCTIONS, LINES_PROMPT_VERSION
from engine.conversation.reader import ReadingBudget, TurnReader
from engine.conversation.reading import Reading, SentimentSignal
from engine.conversation.reading_prompt import READING_INSTRUCTIONS, READING_PROMPT_VERSION
from engine.conversation.reading_schema import ReadingIds, declared_schema
from engine.conversation.sentiment import Sentiment, counted, load_sentiment
from engine.domain.clock import FrozenClock
from engine.models.agent_run import inline_schema_refs
from engine.models.port import ModelFailureKind
from engine.response.claims import load_claim_rules
from engine.response.tone import TONE_SUFFIX
from engine.response.validator import ResponseValidator
from tests.conversation.failing_runner import FailingAgentRunner
from tests.conversation.harness import REPO
from tests.conversation.test_reader import PRIMARY, request
from tests.conversation.test_reading_schema import context

CONFIG = load_sentiment(REPO / "config" / "conversation" / "sentiment.yaml")
NAMES = ("frustration", "dispute", "distress")


def reading(**signals: float) -> Reading:
    return Reading(sentiment=[SentimentSignal(signal=s, confidence=c) for s, c in signals.items()])


@pytest.fixture
def clock() -> FrozenClock:
    return FrozenClock(datetime(2026, 12, 25, tzinfo=UTC))


def test_the_shipped_configuration_has_the_three_signals() -> None:
    assert CONFIG.names == NAMES


def test_a_neutral_message_has_no_record_and_no_tone() -> None:
    record = CONFIG.assess(Reading(), {})
    assert record is None
    assert CONFIG.tone(record) == ()


@pytest.mark.parametrize("name", NAMES)
def test_code_applies_the_threshold(name: str) -> None:
    rule = CONFIG.signals[name]
    assert CONFIG.assess(reading(**{name: rule.threshold - 0.01}), {}) is None
    record = CONFIG.assess(reading(**{name: rule.threshold}), {})
    assert record is not None
    assert [s.signal for s in record.signals] == [name]
    assert CONFIG.tone(record) == (rule.tone,)


def test_an_unlisted_signal_is_ignored() -> None:
    assert CONFIG.assess(reading(boredom=1.0), {}) is None


def test_frustration_is_repeated_from_the_configured_message_and_changes_the_hint() -> None:
    seen: dict[str, int] = {}
    repeated = []
    for _ in range(2):
        record = CONFIG.assess(reading(frustration=0.9, dispute=0.9), seen)
        assert record is not None
        seen = counted(seen, record)
        repeated.append([s.repeated for s in record.signals])
    assert repeated == [[False, False], [True, False]]  # dispute sets no `repeat_at`
    assert seen == {"frustration": 2, "dispute": 2}
    frustration, dispute = (CONFIG.signals[n] for n in ("frustration", "dispute"))
    assert CONFIG.tone(record) == (frustration.repeated_tone, dispute.tone)


@pytest.mark.parametrize(
    "bad", ["angry", [{"signal": "frustration"}], [{"signal": "dispute", "confidence": 7}], None]
)
def test_a_malformed_signal_never_costs_the_reading_that_carries_danger(bad: object) -> None:
    read = Reading.model_validate({"hazard": True, "sentiment": bad})
    assert read.hazard
    assert read.sentiment == []


def test_the_schema_offers_only_the_configured_signals_and_nothing_when_off() -> None:
    ids = ReadingIds.of(context())
    on = inline_schema_refs(declared_schema(ids, CONFIG.names))
    item = on["properties"]["sentiment"]["items"]["properties"]
    assert item["signal"]["enum"] == list(NAMES)
    assert "sentiment" not in str(declared_schema(ids)).lower()


async def test_signals_are_asked_for_in_the_same_single_call(clock: FrozenClock) -> None:
    runner = FailingAgentRunner.failing(clock, [ModelFailureKind.UNAVAILABLE])
    reader = TurnReader(
        runner, chain=(PRIMARY,), budget=ReadingBudget(), clock=clock, sentiment=CONFIG
    )
    await reader.read(request())
    (run,) = runner.runs
    assert run.instructions == READING_INSTRUCTIONS + CONFIG.instructions
    assert all(f"- {n}: {CONFIG.signals[n].means}" in run.instructions for n in NAMES)
    assert run.scope.prompt_ref == f"{READING_PROMPT_VERSION}+sentiment{CONFIG.version}"


async def test_switched_off_the_reading_call_is_unchanged(clock: FrozenClock) -> None:
    off = Sentiment(version=1, enabled=False, signals=CONFIG.signals)
    runner = FailingAgentRunner.failing(clock, [ModelFailureKind.UNAVAILABLE])
    reader = TurnReader(
        runner, chain=(PRIMARY,), budget=ReadingBudget(), clock=clock, sentiment=off
    )
    await reader.read(request())
    (run,) = runner.runs
    assert run.instructions == READING_INSTRUCTIONS
    assert run.scope.prompt_ref == READING_PROMPT_VERSION
    assert off.assess(reading(frustration=1.0), {}) is None


@pytest.mark.parametrize("tone", [(), ("Stay calm.",)], ids=["neutral", "mood"])
async def test_only_a_mood_changes_the_line_prompt(
    clock: FrozenClock, tone: tuple[str, ...]
) -> None:
    runner = FailingAgentRunner.failing(clock, [ModelFailureKind.UNAVAILABLE])
    phraser = ModelLinePhraser(
        runner,
        chain=(PRIMARY,),
        clock=clock,
        validator=ResponseValidator(
            load_claim_rules(REPO / "config" / "response" / "claims.en.yaml")
        ),
    )
    await phraser.word(
        LineRequest(
            tenant_id="t",
            conversation_id=uuid4(),
            turn_id=uuid4(),
            message="m",
            lines=(LineAsk(kind=LineKind.START, fallback="Sure."),),
            internal=frozenset(),
            timeout_s=1.0,
            tone=tone,
        )
    )
    (run,) = runner.runs
    if tone:
        assert run.instructions.startswith(LINES_INSTRUCTIONS)
        assert "- Stay calm." in run.instructions
        assert run.scope.prompt_ref == LINES_PROMPT_VERSION + TONE_SUFFIX
    else:
        assert run.instructions == LINES_INSTRUCTIONS
        assert run.scope.prompt_ref == LINES_PROMPT_VERSION
