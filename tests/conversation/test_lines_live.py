"""Lines about another request worded by the real model with the
production prompt, chain and limits.

Marked `model`: needs GOOGLE_API_KEY. Outcomes, not wording: the model's line passes
every code check (no internal name but the line's own requests' titles, grounded, no claim,
within the length limit) in most runs, inside the production limit.
"""

from pathlib import Path
from uuid import uuid4

import pytest

from engine.bootstrap import build_model_chain, build_tier_table
from engine.conversation.line_phraser import ModelLinePhraser
from engine.conversation.lines import Goal, LineAsk, LineKind, LineRequest
from engine.domain.clock import SystemClock
from engine.models.adk_agent_runner import AdkAgentRunner
from engine.models.audit import NoOpModelCallRecorder
from engine.models.genai_client import GenAIModelClient
from engine.response.claims import load_claim_rules
from engine.response.validator import ResponseValidator
from engine.settings import Settings

pytestmark = pytest.mark.model

ROOT = Path(__file__).resolve().parents[2]
RUNS = 3
PAY = Goal(about="Customer wants to pay their GPU invoice online", own=frozenset({"pay invoice"}))
REPORT = Goal(
    about="Customer wants to register to get their usage report by email",
    own=frozenset({"register for e-report"}),
)
SITE = Goal(
    about="Customer wants to find the nearest data centre they can visit",
    own=frozenset({"site finder"}),
)
INTERNAL = frozenset({"pay invoice", "register for e-report", "site finder", "view usage"})

CASES = {
    "start_with_also": (
        "settle my invoice, and which data centre is closest?",
        LineAsk(kind=LineKind.START, fallback="F", goal=PAY, also=(SITE,)),
    ),
    "start_with_two_and_more": (
        "settle my invoice, send reports by mail, find a data centre and check my quota",
        LineAsk(kind=LineKind.START, fallback="F", goal=PAY, also=(REPORT, SITE), more=True),
    ),
    "hand_over": ("", LineAsk(kind=LineKind.HAND_OVER, fallback="F", goal=REPORT)),
    "next_queued": ("", LineAsk(kind=LineKind.NEXT_QUEUED, fallback="F?", goal=SITE)),
}


def _phraser() -> tuple[ModelLinePhraser, float]:
    settings = Settings()
    tiers = build_tier_table(settings.models)
    recorder, clock = NoOpModelCallRecorder(), SystemClock()
    key = settings.models.google_api_key
    client = GenAIModelClient(api_key=key, tiers=tiers, recorder=recorder, clock=clock)
    runner = AdkAgentRunner(
        api_key=key, tiers=tiers, fallback=client, recorder=recorder, clock=clock
    )
    lines = settings.conversation.lines
    phraser = ModelLinePhraser(
        runner,
        chain=build_model_chain(settings.models),
        clock=clock,
        validator=ResponseValidator(load_claim_rules(ROOT / "config/response/claims.en.yaml")),
        primary_attempt_s=lines.primary_attempt_s,
    )
    return phraser, lines.timeout_s


@pytest.mark.parametrize("case", list(CASES))
async def test_a_line_about_another_request_passes_the_code_checks(case: str) -> None:
    message, ask = CASES[case]
    phraser, timeout_s = _phraser()
    sources: list[str] = []
    for _ in range(RUNS):
        worded = await phraser.word(
            LineRequest(
                tenant_id="t",
                conversation_id=uuid4(),
                turn_id=None,
                message=message,
                lines=(ask,),
                internal=INTERNAL,
                timeout_s=timeout_s,
            )
        )
        (record,) = worded.records
        sources.append(f"{record.source}:{record.failure}:{','.join(record.problems)}")
    assert sum(s.startswith("model:") for s in sources) >= RUNS - 1, sources
