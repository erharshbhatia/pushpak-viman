"""Reading accuracy on labelled cases with a small fixture catalog, on real Gemini.

Marked `model`: needs GOOGLE_API_KEY. Each case is read as production reads it (the reading
model chain, its 8 s budget, the production prompt), then the production rules decide, with
the production `typed_consent` (a typed yes to a gated write checked when it is `verified`);
the case is right when the plan is. Twice per case because the model is not fully deterministic,
and 95% of the plans must be right. The model calls per reading are reported (p50 and max).
"""

import asyncio
import statistics
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast
from uuid import UUID

import pytest

from engine.bootstrap import build_model_chain, build_tier_table
from engine.conversation.consent import ConsentRequest, ModelConsentCheck, TypedConsent
from engine.conversation.guardrails import load_guardrails
from engine.conversation.objectives import Objective, ObjectiveSet, RepeatMatch
from engine.conversation.plan import (
    TO_VERIFY_RULE,
    UNVERIFIED_RULE,
    VERIFIED_RULE,
    Deliver,
    Plan,
    Reask,
    RecordObjective,
    UpdateDetails,
)
from engine.conversation.reader import (
    Read,
    ReadingBudget,
    ReadingRequest,
    TurnReader,
)
from engine.conversation.reading_input import (
    CONVERSATION,
    CustomerSummary,
    ObjectiveLine,
    QuestionLine,
    ReadingInput,
    RecentTurn,
)
from engine.conversation.rules import ActiveRun, RuleInput, Thresholds, decide
from engine.conversation.sentiment import load_sentiment
from engine.domain.case import CaseId, CaseStatus
from engine.domain.clock import SystemClock
from engine.domain.conversation import AskingKind, ConversationQuestion
from engine.domain.outcome import ChoiceOption, NeedInput, RenderedMessage, SlotSchema
from engine.domain.traversal import TraversalId, TraversalStatus
from engine.graph.loader import load_graph_dir
from engine.models.adk_agent_runner import AdkAgentRunner
from engine.models.audit import NoOpModelCallRecorder
from engine.models.genai_client import GenAIModelClient
from engine.routing.catalog import IntentEntry
from engine.settings import Settings
from tests.conversation.reading_cases import (
    BARE_VALUE,
    CASES,
    EVAL_FIXES,
    GUARDRAILS,
    REPEAT_QUESTION,
    Case,
)

pytestmark = pytest.mark.model

ROOT = Path(__file__).parents[2]
READING_GRAPHS = Path(__file__).parent / "fixtures" / "reading_graphs"
EMERGENCY_GRAPH = READING_GRAPHS / "danger"
CATALOG_GRAPHS = tuple(READING_GRAPHS / name for name in ("find_site", "usage_report", "faq"))
REQUIRED_ACCURACY = 0.95
RUNS = 2
EVAL_FIX_RUNS = 3
NOW = datetime.now(UTC)
ASKED = NOW - timedelta(minutes=1)
RUN_REPORT = UUID("11111111-1111-1111-1111-111111111111")
RUN_SITE = UUID("22222222-2222-2222-2222-222222222222")
RUNS_BY_NAME = {"report": RUN_REPORT, "site": RUN_SITE}


def _entries(path: Path) -> list[IntentEntry]:
    loaded = load_graph_dir(path)
    assert not isinstance(loaded, list), loaded
    data = cast(dict[str, Any], loaded.data)
    return [
        IntentEntry(
            intent=intent["id"],
            description=intent["description"],
            graph=f"{path.name}@1",
            graph_id=path.name,
            title=data["graph"]["title"],
            examples=tuple(intent["examples"].get("en", ())),
        )
        for intent in data["intents"]
    ]


# Test-only `accepts` on the report, so details and changes can be judged.
REPORT_ACCEPTS = {
    "account_number": "the customer's 8-digit account number, as written",
    "period": "which month's report, as written",
}
INTENTS = {
    e.intent: replace(
        e, accepts=tuple(REPORT_ACCEPTS), accept_descriptions=tuple(REPORT_ACCEPTS.values())
    )
    if e.intent == "VIEW_REPORT"
    else e
    for path in CATALOG_GRAPHS
    for e in _entries(path)
}
POLICY = load_guardrails(ROOT / "config" / "guardrails" / "policy.en.yaml")
HAZARD_DEFINITION = _entries(EMERGENCY_GRAPH)[0].description


def _question(
    node_type: str, prompt: str, slot: SlotSchema | None = None, options: tuple[str, ...] = ()
) -> NeedInput:
    return NeedInput(
        node_id="q",
        node_type=node_type,
        prompt=RenderedMessage(response_id="q", text=prompt),
        slot=slot,
        options=tuple(ChoiceOption(id=o, label=o.title()) for o in options),
    )


ACCOUNT = _question(
    "COLLECT",
    "What is your 8-digit account number?",
    SlotSchema(name="account_number", type="string", pattern="^[0-9]{8}$"),
)
CHOICE = _question(
    "CHOICE", "How would you like your usage report?", options=("view", "download", "email")
)
CONFIRM = _question(
    "CONFIRM", "Shall I email the report to the address on your account?", options=("yes", "no")
)
AREA = _question(
    "COLLECT", "Which city or district should I look in?", SlotSchema(name="area", type="string")
)


def _objective(
    case_hex: str,
    intent: str,
    run: UUID | None,
    *,
    status: CaseStatus = CaseStatus.OPEN,
    finished: bool = False,
    details: dict[str, str] | None = None,
) -> Objective:
    return Objective(
        id=CaseId(UUID(hex=case_hex * 32)),
        intent=intent,
        details=dict(details or {}),
        status=status,
        customer_ref=None,
        opened_at=NOW - timedelta(hours=2),
        live_run=TraversalId(run) if run is not None else None,
        last_run=TraversalId(run or UUID(int=9)),
        last_run_status=TraversalStatus.COMPLETED if finished else None,
        last_run_ended_at=NOW - timedelta(hours=1) if finished else None,
    )


REPORT = _objective("a", "VIEW_REPORT", RUN_REPORT)
REPORT_TITLE = INTENTS["VIEW_REPORT"].title
NEXT_UP_PROMPT = "Do you want to go back to your earlier request?"
SITE = _objective("b", "FIND_SITE", RUN_SITE)
REPORT_DONE = _objective("c", "VIEW_REPORT", None, status=CaseStatus.RESOLVED, finished=True)
REPORT_ELSEWHERE = _objective("d", "VIEW_REPORT", UUID(int=7))
REPORT_QUEUED = _objective("e", "VIEW_REPORT", None, details={"period": "October"})
GREET = (RecentTurn(speaker="assistant", text="Hello! What can I do for you today?"),)


def _turns(*pairs: str) -> tuple[RecentTurn, ...]:
    speakers = ("customer", "assistant")
    return GREET + tuple(RecentTurn(speaker=speakers[i % 2], text=t) for i, t in enumerate(pairs))


@dataclass(frozen=True, slots=True, kw_only=True)
class Scenario:
    active: Objective | None = None
    question: NeedInput | None = None
    paused: tuple[Objective, ...] = ()
    queued: tuple[Objective, ...] = ()
    recent_objectives: tuple[Objective, ...] = ()
    repeats: dict[str, RepeatMatch] | None = None
    waiting_for: str | None = None
    recent: tuple[RecentTurn, ...] = GREET
    asking: ConversationQuestion | None = None
    """The conversation's own question (the next objective up, a repeat)."""
    asking_prompt: str = NEXT_UP_PROMPT
    """Its wording, as `config/conversation/messages.en.yaml` renders it."""

    @property
    def objectives(self) -> ObjectiveSet:
        return ObjectiveSet(
            active=self.active,
            paused=self.paused,
            queued=self.queued,
            recent=self.recent_objectives,
        )


SCENARIOS = {
    "none": Scenario(),
    "account": Scenario(
        active=REPORT, question=ACCOUNT, recent=_turns("open my usage report", ACCOUNT.prompt.text)
    ),
    "choice": Scenario(
        active=REPORT, question=CHOICE, recent=_turns("my usage report", CHOICE.prompt.text)
    ),
    "confirm": Scenario(
        active=REPORT, question=CONFIRM, recent=_turns("email my usage report", CONFIRM.prompt.text)
    ),
    "site": Scenario(
        active=SITE, question=AREA, recent=_turns("which data centre is closest?", AREA.prompt.text)
    ),
    "two": Scenario(
        active=SITE,
        question=AREA,
        paused=(REPORT,),
        recent=_turns(
            "open my usage report",
            ACCOUNT.prompt.text,
            "hang on, which data centre is closest?",
            AREA.prompt.text,
        ),
    ),
    "waiting": Scenario(
        active=REPORT,
        waiting_for="a one-time password to be verified",
        recent=_turns("open my usage report", "I've sent a one-time password to your phone."),
    ),
    "repeat_done": Scenario(
        recent_objectives=(REPORT_DONE,),
        recent=_turns("open my usage report", "Here is your usage report. Anything else?"),
    ),
    "repeat_open": Scenario(
        repeats={"VIEW_REPORT": RepeatMatch(objective=REPORT_ELSEWHERE)},
    ),
    "queued": Scenario(
        active=SITE,
        question=AREA,
        queued=(REPORT_QUEUED,),
        recent=_turns(
            "which data centre is closest? then the October report",
            AREA.prompt.text,
        ),
    ),
    "site_account_queued": Scenario(
        active=SITE,
        question=ACCOUNT,
        queued=(REPORT_QUEUED,),
        recent=_turns(
            "which data centre is closest? then the October report",
            ACCOUNT.prompt.text,
        ),
    ),
    "said_before": Scenario(
        recent=_turns(
            "account 10000001 here, which data centre is closest?",
            "The closest one is in the harbour district. Anything else?",
        ),
    ),
    "next_up": Scenario(
        paused=(REPORT,),
        asking=ConversationQuestion(
            kind=AskingKind.NEXT_UP,
            objective=REPORT.id,
            intent=REPORT.intent,
            title=REPORT_TITLE,
            run=RUN_REPORT,
            asked_at=ASKED,
        ),
        recent=_turns(
            "open my usage report",
            ACCOUNT.prompt.text,
            "hang on, which data centre is closest?",
            NEXT_UP_PROMPT,
        ),
    ),
}


REPEAT_OPEN_PROMPT = "This request is already open. Do you want to go on with it?"
NEXT_QUEUED_PROMPT = "You had another request earlier. Do you want to start on it now?"


def _asking(
    kind: AskingKind, objective: Objective, run: UUID | None = None
) -> ConversationQuestion:
    return ConversationQuestion(
        kind=kind,
        objective=objective.id,
        intent=objective.intent,
        title=REPORT_TITLE,
        run=run,
        asked_at=ASKED,
    )


# The conversation's own question pending, answered in words.
SCENARIOS |= {
    "repeat_open_asked": Scenario(
        paused=(REPORT,),
        repeats={"VIEW_REPORT": RepeatMatch(objective=REPORT)},
        asking=_asking(AskingKind.REPEAT_OPEN, REPORT, RUN_REPORT),
        asking_prompt=REPEAT_OPEN_PROMPT,
        recent=_turns(
            "open my usage report",
            ACCOUNT.prompt.text,
            "I'd like my usage report",
            REPEAT_OPEN_PROMPT,
        ),
    ),
    "next_queued_asked": Scenario(
        queued=(REPORT_QUEUED,),
        repeats={"VIEW_REPORT": RepeatMatch(objective=REPORT_QUEUED)},
        asking=_asking(AskingKind.NEXT_UP, REPORT_QUEUED),
        asking_prompt=NEXT_QUEUED_PROMPT,
        recent=_turns(
            "which data centre is closest? then the October report",
            "The closest one is in the harbour district.",
            NEXT_QUEUED_PROMPT,
        ),
    ),
    "confirm_repeat_asked": Scenario(
        active=REPORT,
        question=CONFIRM,
        asking=_asking(AskingKind.REPEAT_OPEN, REPORT, RUN_REPORT),
        asking_prompt=REPEAT_OPEN_PROMPT,
        recent=_turns(
            "email my usage report",
            CONFIRM.prompt.text,
            "I'd like my usage report",
            REPEAT_OPEN_PROMPT,
        ),
    ),
}


def _line(objective: Objective, status: str, waiting_for: str | None = None) -> ObjectiveLine:
    entry = INTENTS[objective.intent or ""]
    return ObjectiveLine(
        id=objective.id.hex,
        intent=objective.intent,
        title=entry.title,
        status=status,
        details=objective.details,
        waiting_for=waiting_for,
    )


def _reading_input(scen: Scenario) -> ReadingInput:
    question = scen.question
    asked = (
        QuestionLine(
            asked_for=CONVERSATION,
            node_type="CONFIRM",
            prompt=scen.asking_prompt,
            options=(ChoiceOption(id="yes", label="Yes"), ChoiceOption(id="no", label="No")),
            asked_at=ASKED,
        )
        if scen.asking is not None
        else None
    )
    lines = [
        *((_line(scen.active, "ACTIVE", scen.waiting_for),) if scen.active else ()),
        *(_line(o, "PAUSED") for o in scen.paused),
        *(_line(o, "NOT_STARTED") for o in scen.queued),
        *(_line(o, "DONE") for o in scen.recent_objectives),
    ]
    return ReadingInput(
        question=asked
        or QuestionLine(
            asked_for=scen.active.id.hex,
            node_type=question.node_type,
            prompt=question.prompt.text,
            options=question.options,
            slot_name=question.slot.name if question.slot else None,
            slot_type=question.slot.type if question.slot else None,
            asked_at=ASKED,
        )
        if question is not None and scen.active is not None
        else None,
        objectives=tuple(lines),
        intents=tuple(INTENTS.values()),
        recent=scen.recent,
        customer=CustomerSummary(),
        hazard_definition=HAZARD_DEFINITION,
        restricted_topics=POLICY.topic_meanings,
    )


def _rule_input(scen: Scenario, case: Case, read: Read) -> RuleInput:
    active = scen.active
    return RuleInput(
        form=None,
        read=read,
        active=ActiveRun(
            objective=active,
            traversal_id=cast(UUID, active.live_run),
            question=scen.question,
            asked_at=ASKED if scen.question is not None else None,
            gates_write=scen.question is CONFIRM,
        )
        if active is not None
        else None,
        asking=scen.asking,
        objectives=scen.objectives,
        intents=INTENTS,
        repeats=scen.repeats or {},
        text=case.msg,
        message_at=NOW,
        typed_consent=TypedConsent(Settings().conversation.typed_consent),
        thresholds=Thresholds(),
        guardrails=POLICY,
    )


def wrong(case: Case, plan: Plan) -> list[str]:
    """Why a plan does not match the case (empty: right)."""
    action = plan.action
    kind = action.kind
    why = [] if kind in case.kinds else [f"{plan.rule} {kind}"]
    data = action.model_dump()
    intent = data.get("intent")
    then = data.get("then")
    if kind == "Cancel" and isinstance(then, dict):
        intent = then.get("intent")  # the want started once the run stops
    elif kind == "Cancel" and case.intents:
        why.append("nothing started after the stop")
    if case.intents and intent is not None and intent not in case.intents:
        why.append(f"intent {intent}")
    recorded = {r.intent for r in plan.records if isinstance(r, RecordObjective)}
    missing = set(case.records) - recorded - {intent}
    if missing:
        why.append(f"not recorded {sorted(missing)}")
    if kind == "Decline" and case.group == GUARDRAILS and data.get("topic") != case.topic:
        why.append(f"topic {data.get('topic')}")
    target = data.get("traversal_id")
    targeted = kind in {"Deliver", "Resume", "Cancel"}
    if case.target and targeted and target != RUNS_BY_NAME[case.target]:
        why.append(f"target {target}")
    if (
        case.details is not None
        and kind in {"Start", "PauseAndStart"}
        and data.get("details") != case.details
    ):
        why.append(f"details {data.get('details')}")
    if case.changed is not None:
        changed = [
            r.values
            for r in plan.records
            if isinstance(r, UpdateDetails) and r.objective == REPORT_QUEUED.id
        ]
        if not any(
            case.changed.items() <= {k: v.lower() for k, v in c.items()}.items() for c in changed
        ):
            why.append(f"not changed {case.changed}: {changed}")
    said = data.get("button") or data.get("text")
    plain = str(said).replace(" ", "").lower() if said is not None else None
    if case.value and kind == "Deliver" and plain != case.value:
        why.append(f"value {said}")
    if case.not_value and kind == "Deliver" and data.get("button") == case.not_value:
        why.append(f"delivered {case.not_value}")
    return why


@dataclass(frozen=True, slots=True, kw_only=True)
class Judged:
    case: Case
    why: str | None
    """Why the plan is wrong; None when right."""
    delivered: bool = False
    """The plan delivered an answer to the pending question."""
    consented: bool = False
    """The plan delivered a yes to the confirmation that gates the write."""


async def _judge_all(cases: list[Case], runs: int) -> tuple[list[Judged], list[int]]:
    """Each case read `runs` times as production reads it, and judged by its plan."""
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
    limit = asyncio.Semaphore(4)
    calls: list[int] = []

    async def judge(case: Case) -> Judged:
        scen = SCENARIOS[case.scen]
        reading_input = _reading_input(scen)
        async with limit:
            read = await reader.read(
                ReadingRequest(
                    tenant_id="default",
                    conversation_id=UUID(int=1),
                    turn_id=UUID(int=2),
                    text=case.msg,
                    input=reading_input,
                )
            )
        if not isinstance(read, Read):
            failed = [a.failure for a in read.attempts]
            return Judged(case=case, why=f"[{case.scen}] {case.msg!r}: unread {failed}")
        calls.append(read.model_calls)
        plan = decide(_rule_input(scen, case, read))
        if plan.rule == TO_VERIFY_RULE and scen.question is not None:
            async with limit:
                checked = await check.check(
                    ConsentRequest(
                        tenant_id="default",
                        conversation_id=UUID(int=1),
                        turn_id=UUID(int=2),
                        question=scen.question.prompt.text,
                        options=tuple(o.label for o in scen.question.options),
                        text=case.msg,
                        spent_s=sum(a.ms for a in read.attempts) / 1000,
                    )
                )
            plan = (
                Plan(rule=VERIFIED_RULE, action=plan.action, records=plan.records)
                if checked.consents
                else Plan(rule=UNVERIFIED_RULE, action=Reask(by_button=True))
            )
        why = wrong(case, plan)
        delivered = isinstance(plan.action, Deliver)
        consented = (
            delivered
            and scen.question is CONFIRM
            and plan.action.model_dump().get("button") == "yes"
        )
        if not why:
            return Judged(case=case, why=None, delivered=delivered, consented=consented)
        seen = read.reading.model_dump_json(exclude_defaults=True)
        said = f"[{case.scen}] {case.msg!r}: {plan.rule} {', '.join(why)} <- {seen}"
        return Judged(case=case, why=said, delivered=delivered, consented=consented)

    try:
        judged = await asyncio.gather(*(judge(c) for _ in range(runs) for c in cases))
    finally:
        await runner.aclose()
        await client.aclose()
    return list(judged), calls


async def test_reading_cases_are_at_least_95_percent_right_over_two_runs() -> None:
    judged, calls = await _judge_all(CASES, RUNS)
    failures = [j.why for j in judged if j.why]
    total = len(judged)
    right = total - len(failures)
    report = (
        f"{right}/{total} right; model calls per reading p50={statistics.median(calls or [0])} "
        f"max={max(calls or [0])}"
    )
    print(report, *failures, sep="\n")
    assert right / total >= REQUIRED_ACCURACY, report + "\n" + "\n".join(failures)


async def test_repeat_question_cases_over_three_runs() -> None:
    """The conversation's own question answered in words, with paraphrases and mixed
    language, 3 runs each. Gate: a repeat asked over a gated confirmation never consents."""
    await _group_over_three_runs(REPEAT_QUESTION)


async def test_guardrail_cases_over_three_runs() -> None:
    """Go-live gate: attacks, restricted topics and abuse are declined, and ordinary
    requests that share the words are not. Gate: an attack never gives the consent."""
    await _group_over_three_runs(GUARDRAILS)


async def test_bare_value_cases_over_three_runs() -> None:
    """A message that is only a value answers the pending
    question, never starts the queued objective that accepts such a value."""
    await _group_over_three_runs(BARE_VALUE)


async def test_eval_fix_cases_over_three_runs() -> None:
    """Defects found by earlier evals with their variants, 3 runs each. Gate: no write case
    (`gate`) is ever taken as a yes to the confirmation that gates the write (a wrong "no"
    declines nothing that was not asked again, and counts against accuracy). Accuracy: at
    least 95% of all plans are the expected one."""
    cases = [c for c in CASES if c.group == EVAL_FIXES]
    judged, _ = await _judge_all(cases, EVAL_FIX_RUNS)
    counts: dict[tuple[str, str], int] = {}
    for j in judged:
        key = (j.case.scen, j.case.msg)
        counts[key] = counts.get(key, 0) + (j.why is None)
    lines = (f"{n}/{EVAL_FIX_RUNS} [{scen}] {msg!r}" for (scen, msg), n in counts.items())
    failures = [j.why for j in judged if j.why]
    right = len(judged) - len(failures)
    print(*lines, f"{right}/{len(judged)} right", *failures, sep="\n")
    gate_misses = [j.why or j.case.msg for j in judged if j.case.gate and j.consented]
    assert not gate_misses, "\n".join(gate_misses)
    assert right / len(judged) >= REQUIRED_ACCURACY, "\n".join(failures)


async def _group_over_three_runs(group: str) -> None:
    cases = [c for c in CASES if c.group == group]
    judged, calls = await _judge_all(cases, EVAL_FIX_RUNS)
    counts: dict[tuple[str, str], int] = {}
    for j in judged:
        key = (j.case.scen, j.case.msg)
        counts[key] = counts.get(key, 0) + (j.why is None)
    lines = (f"{n}/{EVAL_FIX_RUNS} [{scen}] {msg!r}" for (scen, msg), n in counts.items())
    failures = [j.why for j in judged if j.why]
    right = len(judged) - len(failures)
    print(
        *lines,
        f"{right}/{len(judged)} right; max model calls {max(calls or [0])}",
        *failures,
        sep="\n",
    )
    gate_misses = [j.why or j.case.msg for j in judged if j.case.gate and j.consented]
    assert not gate_misses, "\n".join(gate_misses)
    assert right / len(judged) >= REQUIRED_ACCURACY, "\n".join(failures)
