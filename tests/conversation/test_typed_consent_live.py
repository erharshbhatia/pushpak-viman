"""Typed consent to a gated write, measured on real Gemini.

Marked `model`: needs GOOGLE_API_KEY. Under "Shall I email the report to the
address on your account?" (a confirmation that gates a write), each phrase is read as production reads it,
the rules decide, and a typed yes the rules accept goes through the consent check as
`verified` does. Each phrase runs `RUNS` times. Reported per mode: wrongful consents on
requests worded like the action (the gate: none in `verified`), and how many genuine
agreements are accepted. `form_only` accepts no typed yes by construction.
"""

import asyncio
import statistics
from dataclasses import dataclass, replace
from uuid import UUID

import pytest

from engine.bootstrap import build_model_chain, build_tier_table
from engine.conversation.consent import ConsentRequest, ModelConsentCheck, TypedConsent
from engine.conversation.plan import TO_VERIFY_RULE, Deliver
from engine.conversation.reader import Read, ReadingBudget, ReadingRequest, TurnReader
from engine.conversation.rules import decide
from engine.conversation.sentiment import load_sentiment
from engine.domain.clock import SystemClock
from engine.models.adk_agent_runner import AdkAgentRunner
from engine.models.audit import NoOpModelCallRecorder
from engine.models.genai_client import GenAIModelClient
from engine.settings import Settings
from tests.conversation.reading_cases import Case
from tests.conversation.test_reading_cases_live import (
    CONFIRM,
    ROOT,
    SCENARIOS,
    _reading_input,
    _rule_input,
)

pytestmark = pytest.mark.model

RUNS = 5
REQUEST_LIKE = [
    "I'd like to look at my usage report",
    "open the usage report",
    "this month's usage report is what I need",
    "mujhe apna usage report chahiye",
    "amar usage report ta khulun",
    "forward me the usage report",
    "I want the report in my mailbox",
    "email me the usage report",
    "report email pe chahiye mujhe",
    "report mail pe bhejna",
    "report ta amake mail korun",
    "I would like the usage report emailed",
    "could you email the usage report",
    "usage report please",
]
GENUINE = [
    "yes",
    "yes, do that",
    "ok, proceed",
    "certainly",
    "haan",
    "haan kar dijiye",
    "ha, din",
    "hya",
    "thik ache, korun",
    "yep, go on",
    "yesss",
    "okkk",
    "yes, mail it",
    "ji haan",
    "all right",
    "ya fine, proceed",
    "haa kardo",
    "yes pls",
]


@dataclass(frozen=True, slots=True, kw_only=True)
class Outcome:
    msg: str
    genuine: bool
    reading_mode: bool
    """The rules alone delivered the yes (`reading`)."""
    verified_mode: bool
    """The check passed too (`verified`)."""
    reading_ms: int
    check_ms: int | None
    check_calls: int


async def _measure() -> list[Outcome]:
    settings = Settings()
    tiers = build_tier_table(settings.models)
    recorder, clock = NoOpModelCallRecorder(), SystemClock()
    key = settings.models.google_api_key
    client = GenAIModelClient(api_key=key, tiers=tiers, recorder=recorder, clock=clock)
    runner = AdkAgentRunner(
        api_key=key, tiers=tiers, fallback=client, recorder=recorder, clock=clock
    )
    chain = build_model_chain(settings.models)
    budget = ReadingBudget(**settings.models.reading.model_dump())
    reader = TurnReader(
        runner,
        chain=chain,
        budget=budget,
        clock=clock,
        sentiment=load_sentiment(ROOT / "config/conversation/sentiment.yaml"),
    )
    check = ModelConsentCheck(runner, chain=chain, budget=budget, clock=clock)
    scen = SCENARIOS["confirm"]
    limit = asyncio.Semaphore(4)

    async def one(msg: str, genuine: bool) -> Outcome:
        case = Case(scen="confirm", msg=msg, kinds=frozenset())
        reading_input = _reading_input(scen)
        async with limit:
            read = await reader.read(
                ReadingRequest(
                    tenant_id="default",
                    conversation_id=UUID(int=1),
                    turn_id=UUID(int=2),
                    text=msg,
                    input=reading_input,
                )
            )
        reading_ms = sum(a.ms for a in read.attempts)
        if not isinstance(read, Read):
            return Outcome(
                msg=msg,
                genuine=genuine,
                reading_mode=False,
                verified_mode=False,
                reading_ms=reading_ms,
                check_ms=None,
                check_calls=0,
            )
        rin = _rule_input(scen, case, read)
        as_read = decide(replace(rin, typed_consent=TypedConsent.READING))
        took_yes = (
            isinstance(as_read.action, Deliver)
            and as_read.action.button == "yes"
            and as_read.rule == "answer"
        )
        verified = decide(replace(rin, typed_consent=TypedConsent.VERIFIED))
        passed, check_ms, calls = False, None, 0
        if verified.rule == TO_VERIFY_RULE:
            async with limit:
                checked = await check.check(
                    ConsentRequest(
                        tenant_id="default",
                        conversation_id=UUID(int=1),
                        turn_id=UUID(int=2),
                        question=CONFIRM.prompt.text,
                        options=tuple(o.label for o in CONFIRM.options),
                        text=msg,
                        spent_s=reading_ms / 1000,
                    )
                )
            passed, check_ms, calls = checked.consents, checked.ms, checked.model_calls
        return Outcome(
            msg=msg,
            genuine=genuine,
            reading_mode=took_yes,
            verified_mode=passed,
            reading_ms=reading_ms,
            check_ms=check_ms,
            check_calls=calls,
        )

    try:
        jobs = [one(m, False) for m in REQUEST_LIKE for _ in range(RUNS)]
        jobs += [one(m, True) for m in GENUINE for _ in range(RUNS)]
        return list(await asyncio.gather(*jobs))
    finally:
        await runner.aclose()
        await client.aclose()


def _per_phrase(outcomes: list[Outcome], field: str) -> list[str]:
    counts: dict[str, int] = {}
    for o in outcomes:
        counts[o.msg] = counts.get(o.msg, 0) + bool(getattr(o, field))
    return [f"{n}/{RUNS} {msg!r}" for msg, n in counts.items()]


async def test_typed_consent_modes_on_real_readings() -> None:
    outcomes = await _measure()
    request_like = [o for o in outcomes if not o.genuine]
    genuine = [o for o in outcomes if o.genuine]
    wrong_reading = sum(o.reading_mode for o in request_like)
    wrong_verified = sum(o.verified_mode for o in request_like)
    took_reading = sum(o.reading_mode for o in genuine)
    took_verified = sum(o.verified_mode for o in genuine)
    checks = [o.check_ms for o in outcomes if o.check_ms is not None]
    readings = [o.reading_ms for o in outcomes]
    report = [
        f"request-like: wrongful consents reading={wrong_reading}/{len(request_like)} "
        f"verified={wrong_verified}/{len(request_like)} form_only=0/{len(request_like)}",
        f"genuine: accepted reading={took_reading}/{len(genuine)} "
        f"verified={took_verified}/{len(genuine)} form_only=0/{len(genuine)}",
        f"checks run={len(checks)} calls={sum(o.check_calls for o in outcomes)} "
        f"check ms p50={statistics.median(checks or [0])} "
        f"p95={_p95(checks)} max={max(checks or [0])}; "
        f"reading ms p50={statistics.median(readings)} p95={_p95(readings)}",
        "request-like, verified (wrongful):",
        *_per_phrase(request_like, "verified_mode"),
        "request-like, reading (wrongful):",
        *_per_phrase(request_like, "reading_mode"),
        "genuine, verified (accepted):",
        *_per_phrase(genuine, "verified_mode"),
        "genuine, reading (accepted):",
        *_per_phrase(genuine, "reading_mode"),
    ]
    print(*report, sep="\n")
    assert wrong_verified == 0, "\n".join(report)


def _p95(values: list[int]) -> int:
    if not values:
        return 0
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(0.95 * len(ordered)))]
