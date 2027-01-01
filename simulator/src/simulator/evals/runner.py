"""Run one eval case once, and a set of cases with bounded concurrency.

Each run opens a fresh world through the port, replays the script, checks each `expect`
against the latest message's observation and `end` against the end state. Every check of a
run is evaluated (a failed check does not stop the script), so a report shows all that went
wrong. A refused step after a failed check is `FAIL` (the refusal follows from the failure); a
refused step otherwise, or an exception, is `ERROR`; a world the orchestrator cannot build for
the case's graphs is `NA`.

Without a model (`model=False`, `--no-model`) typed messages are read by a stub, so every check
from the first typed message on would judge the stub, not the orchestrator: those checks are
not evaluated and the run is `SKIPPED` (never `PASS`) unless an earlier check failed. The
script still plays to the end, so the graphs and the engine are exercised; an exception is
`ERROR`.

Runs are independent conversations: each opens its own world under a stable `key` (case, run
number, variant), so the ids it mints do not depend on which run opened first, and results
keep the case order whatever order runs finish in.
"""

import asyncio
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from simulator.evals.checks import check_end, check_same, check_turn
from simulator.evals.port import (
    EvalSession,
    ObjectivesView,
    OrchestratorUnderTest,
    Routing,
    SetupRefused,
    TurnObservation,
    Unavailable,
)
from simulator.evals.results import CaseResult, RunOutcome, RunStatus, TurnStat
from simulator.evals.spec import (
    DEFAULT_REPEAT,
    VARIANT,
    AdvanceStep,
    EvalCase,
    ExpectStep,
    SayStep,
    TapStep,
)

type Progress = Callable[[EvalCase, int, RunOutcome], None]

RUN_TIMEOUT_S = 180.0
"""A run with no result by then is an ERROR, so one hung run cannot stall the suite (a case
has a handful of messages; one reading is capped at 8 s)."""


async def run_case_once(
    case: EvalCase,
    orchestrator: OrchestratorUnderTest,
    *,
    timeout_s: float = RUN_TIMEOUT_S,
    model: bool = True,
    number: int = 1,
) -> RunOutcome:
    """One run: one conversation, or with `variants` one conversation per variant (the run
    passes when every variant passes and they agree on `same`)."""
    if case.skip is not None:
        return RunOutcome(status=RunStatus.NA, problems=(f"skipped: {case.skip}",))
    if not case.variants:
        outcome, _ = await _conversation(
            case, orchestrator, None, timeout_s, model=model, key=f"{case.id}#{number}"
        )
        return outcome
    turns: list[TurnStat] = []
    problems: list[str] = []
    seen: list[tuple[str, list[TurnObservation]]] = []
    worst = RunStatus.PASS
    skipped = False
    for variant in case.variants:
        outcome, observed = await _conversation(
            case,
            orchestrator,
            variant,
            timeout_s,
            model=model,
            key=f"{case.id}#{number}#{variant}",
        )
        if outcome.status is RunStatus.NA:
            return outcome
        turns.extend(outcome.turns)
        seen.append((variant, observed))
        if outcome.status is RunStatus.SKIPPED:
            skipped = True  # its only problem is the note that checks were not judged
            continue
        problems.extend(f"[{variant}] {problem}" for problem in outcome.problems)
        if outcome.status is RunStatus.ERROR:
            worst = RunStatus.ERROR
    if worst is RunStatus.PASS and not skipped:
        problems.extend(check_same(case.same, seen))
    status: RunStatus
    if worst is RunStatus.ERROR:
        status = worst
    elif problems:
        status = RunStatus.FAIL
    elif skipped:
        status = RunStatus.SKIPPED
        problems.append("no model: checks after a typed message not judged")
    else:
        status = worst
    return RunOutcome(status=status, problems=tuple(problems), turns=tuple(turns))


@dataclass(slots=True)
class _Judging:
    """Without a model: whether a message was typed yet, and the checks not evaluated."""

    model: bool
    typed: bool = False
    skipped: int = 0

    @property
    def judged(self) -> bool:
        """Checks judge the orchestrator: with a model, or before any typed message."""
        return self.model or not self.typed


async def _conversation(
    case: EvalCase,
    orchestrator: OrchestratorUnderTest,
    variant: str | None,
    timeout_s: float,
    *,
    model: bool = True,
    key: str = "",
) -> tuple[RunOutcome, list[TurnObservation]]:
    """The script in a fresh world; also the observation at each `expect` step."""
    observed: list[TurnObservation] = []
    judging = _Judging(model=model)
    try:
        opened = await orchestrator.open(
            case.graphs, fixture=case.fixture, channel=case.channel, contact=case.contact, key=key
        )
    except Exception as error:  # reporting boundary: a world that fails to open is an ERROR
        return RunOutcome(status=RunStatus.ERROR, problems=(_detail("open", error),)), observed
    if isinstance(opened, Unavailable):
        return RunOutcome(status=RunStatus.NA, problems=(opened.reason,)), observed
    session = opened
    turns: list[TurnStat] = []
    problems: list[str] = []
    failed: RunOutcome | None = None
    try:
        async with asyncio.timeout(timeout_s):
            await _play(case, session, turns, problems, variant, observed, judging)
    except SetupRefused as refused:
        if not judging.judged and not problems:
            # Without a model the run went where the stub's reading led; a button missing
            # there says nothing about the orchestrator.
            judging.skipped += 1
        else:
            failed = _refused(problems, refused, turns)
    except TimeoutError:
        failed = RunOutcome(
            status=RunStatus.ERROR,
            problems=(f"run: no result within {timeout_s:.0f} s (hung)",),
            turns=tuple(turns),
        )
    except Exception as error:  # reporting boundary: a broken run is an ERROR, never raised
        failed = RunOutcome(
            status=RunStatus.ERROR, problems=(_detail("run", error),), turns=tuple(turns)
        )
    finally:
        closed = await _close(session, timeout_s)
    if failed is not None:
        return failed, observed
    if closed is not None:
        return RunOutcome(status=RunStatus.ERROR, problems=(closed,), turns=tuple(turns)), observed
    if problems:
        status = RunStatus.FAIL
    elif judging.skipped:
        status = RunStatus.SKIPPED
        problems.append(f"no model: {judging.skipped} check(s) after a typed message not judged")
    else:
        status = RunStatus.PASS
    return RunOutcome(status=status, problems=tuple(problems), turns=tuple(turns)), observed


def _refused(problems: list[str], refused: SetupRefused, turns: list[TurnStat]) -> RunOutcome:
    """A refusal after a failed check is that failure's consequence (the button is missing
    because the run went elsewhere): the run FAILs with the check first. A refusal with every
    check so far passing is a broken script: ERROR."""
    status = RunStatus.FAIL if problems else RunStatus.ERROR
    return RunOutcome(
        status=status, problems=(*problems, f"setup refused: {refused}"), turns=tuple(turns)
    )


async def _play(
    case: EvalCase,
    session: EvalSession,
    turns: list[TurnStat],
    problems: list[str],
    variant: str | None = None,
    observed: list[TurnObservation] | None = None,
    judging: _Judging | None = None,
) -> None:
    judging = judging or _Judging(model=True)
    latest: TurnObservation | None = None
    previous: TurnObservation | None = None
    for index, step in enumerate(case.script):
        match step:
            case SayStep(say=text):
                if variant is not None:
                    text = text.replace(VARIANT, variant)
                judging.typed = True
                previous, latest = latest, await session.say(text)
                turns.append(_stat(latest, typed=True, message=text))
            case TapStep(tap=target):
                previous, latest = (
                    latest,
                    await session.tap(label=target.label, intent=target.intent),
                )
                tapped = f"[tap {target.label or target.intent}]"
                turns.append(_stat(latest, typed=False, message=tapped))
            case AdvanceStep(advance=delta):
                sent = await session.advance(delta)
                # An `expect` next checks only what the timers sent (the loader allows no
                # other check there); the next message's checks compare with the last one.
                timed = TurnObservation(
                    routing=Routing.OTHER,
                    raw="timers",
                    went_to=None,
                    started=(),
                    asked=None,
                    model_calls=0,
                    reading_calls=0,
                    latency_ms=0,
                    language=None,
                    objectives=ObjectivesView(),
                    replies=sent,
                )
                latest = timed
            case ExpectStep(expect=expect):
                assert latest is not None  # the loader refuses expect before a message
                if observed is not None:
                    observed.append(latest)
                if not judging.judged:
                    judging.skipped += 1
                    continue
                problems.extend(f"step {index}: {p}" for p in check_turn(expect, latest, previous))
    if case.end is not None:
        state = await session.end_state()  # read even when not judged: it exercises the world
        if judging.judged:
            problems.extend(f"end: {p}" for p in check_end(case.end, state))
        else:
            judging.skipped += 1


async def _close(session: EvalSession, timeout_s: float) -> str | None:
    """Close the world; a failure to close (or a close that hangs) is the run's ERROR, not
    the suite's."""
    try:
        async with asyncio.timeout(timeout_s):
            await session.aclose()
    except Exception as error:  # reporting boundary, as above
        return _detail("close", error)
    return None


def _detail(stage: str, error: Exception) -> str:
    return f"{stage}: {type(error).__name__}: {error}"[:300]


def _stat(seen: TurnObservation, *, typed: bool, message: str) -> TurnStat:
    return TurnStat(
        typed=typed,
        model_calls=seen.model_calls,
        reading_calls=seen.reading_calls,
        latency_ms=seen.latency_ms,
        reading_input_tokens=seen.reading_input_tokens,
        routing=seen.routing.value,
        message=message,
        decision=seen.raw,
        record=seen.record,
        consent_calls=seen.consent_calls,
        operations=dict(seen.operations),
        asked="" if seen.asked is None else f"{seen.asked.graph}/{seen.asked.node}",
        replies=seen.replies,
    )


@dataclass(frozen=True, slots=True)
class SuiteRun:
    results: tuple[CaseResult, ...]
    wall_s: float


async def run_cases(
    cases: Sequence[EvalCase],
    orchestrator: OrchestratorUnderTest,
    *,
    repeat: int | None = None,
    concurrency: int = 1,
    model: bool = True,
    progress: Progress | None = None,
) -> SuiteRun:
    """Every case `repeat` times (or its own `repeat`, default 3), at most `concurrency` runs
    (conversations of a case, run or variant) at once. A case found not applicable on its first
    run is not run again. Results are in case order, runs in run-number order, whatever order
    they finish in (`gather` keeps the order it was given)."""
    gate = asyncio.Semaphore(concurrency)
    started = time.perf_counter()

    async def one_case(case: EvalCase) -> CaseResult:
        async with gate:
            first = await run_case_once(case, orchestrator, model=model, number=1)
        if progress is not None:
            progress(case, 1, first)
        if first.status is RunStatus.NA:
            return CaseResult(case, (first,))
        runs = repeat or case.repeat or DEFAULT_REPEAT

        async def again(number: int) -> RunOutcome:
            async with gate:
                outcome = await run_case_once(case, orchestrator, model=model, number=number)
            if progress is not None:
                progress(case, number, outcome)
            return outcome

        rest = await asyncio.gather(*(again(n) for n in range(2, runs + 1)))
        return CaseResult(case, (first, *rest))

    results = await asyncio.gather(*(one_case(case) for case in cases))
    return SuiteRun(results=tuple(results), wall_s=time.perf_counter() - started)
