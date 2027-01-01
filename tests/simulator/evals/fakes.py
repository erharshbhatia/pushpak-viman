"""A scripted orchestrator behind the eval port: replies come from a queue, no engine and no
model, so the harness itself is tested (scoring, runner, report)."""

from collections import deque
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import timedelta

from pydantic import JsonValue

from simulator.evals.port import (
    AskedQuestion,
    EndState,
    ObjectivesView,
    OrchestratorInfo,
    Routing,
    TurnObservation,
    Unavailable,
)
from simulator.evals.results import CaseResult, RunOutcome, RunStatus, TurnStat
from simulator.evals.spec import CaseKind, EvalCase, Since


def observed(
    routing: Routing = Routing.ANSWER,
    *,
    started: tuple[str, ...] = (),
    asked: AskedQuestion | None = None,
    model_calls: int = 1,
    language: str | None = "en",
    objectives: ObjectivesView | None = None,
    went_to: str | None = None,
    record: Mapping[str, JsonValue] | None = None,
    replies: tuple[str, ...] = (),
    sent: tuple[str, ...] = (),
    menu: bool = False,
    question_last: bool | None = None,
    lines: tuple[Mapping[str, JsonValue], ...] = (),
) -> TurnObservation:
    return TurnObservation(
        routing=routing,
        raw=routing.value,
        went_to=went_to,
        started=started,
        asked=asked,
        model_calls=model_calls,
        reading_calls=model_calls,
        latency_ms=100,
        language=language,
        objectives=objectives or ObjectivesView(),
        record=record or {},
        replies=replies,
        sent=sent,
        menu=menu,
        question_last=question_last,
        lines=lines,
    )


@dataclass
class ScriptedSession:
    replies: deque[TurnObservation]
    end: EndState
    log: list[str] = field(default_factory=list)
    closed: bool = False
    timer_lines: tuple[str, ...] = ()

    async def say(self, text: str) -> TurnObservation:
        self.log.append(f"say:{text}")
        return self.replies.popleft()

    async def tap(self, *, label: str | None = None, intent: str | None = None) -> TurnObservation:
        self.log.append(f"tap:{label or intent}")
        return self.replies.popleft()

    async def advance(self, delta: timedelta) -> tuple[str, ...]:
        self.log.append(f"advance:{int(delta.total_seconds())}")
        return self.timer_lines

    async def end_state(self) -> EndState:
        return self.end

    async def aclose(self) -> None:
        self.closed = True


@dataclass
class ScriptedOrchestrator:
    """Every `open` returns a session with a copy of `replies`; `unavailable` makes it NA."""

    replies: list[TurnObservation] = field(default_factory=list)
    end: EndState = field(default_factory=lambda: EndState(runs=(), operation_calls={}))
    unavailable: str | None = None
    session_type: type[ScriptedSession] = ScriptedSession
    sessions: list[ScriptedSession] = field(default_factory=list)

    @property
    def info(self) -> OrchestratorInfo:
        return OrchestratorInfo(name="scripted", model_id="none", prompt_ref="none")

    async def open(
        self,
        graphs: str,
        *,
        fixture: str | None = None,
        channel: str | None = None,
        contact: str | None = None,
        key: str = "",
    ) -> ScriptedSession | Unavailable:
        if self.unavailable is not None:
            return Unavailable(self.unavailable)
        session = self.session_type(deque(self.replies), self.end)
        self.sessions.append(session)
        return session


def case(
    case_id: str = "c1",
    *,
    family: str = "f",
    kind: CaseKind = CaseKind.SCORE,
    since: Since = Since.TODAY,
    script: list[dict[str, object]] | None = None,
) -> EvalCase:
    return EvalCase.model_validate(
        {
            "id": case_id,
            "family": family,
            "title": case_id,
            "since": since.value,
            "kind": kind.value,
            "script": script or [{"say": "hello"}],
        }
    )


def result(
    case_id: str = "c1",
    statuses: tuple[RunStatus, ...] = (RunStatus.PASS,),
    *,
    family: str = "f",
    kind: CaseKind = CaseKind.SCORE,
    since: Since = Since.TODAY,
) -> CaseResult:
    turn = TurnStat(typed=True, model_calls=1, reading_calls=1, latency_ms=100, routing="ANSWER")
    runs = tuple(
        RunOutcome(
            status=status,
            problems=() if status is RunStatus.PASS else (f"{status} problem",),
            turns=(turn,),
        )
        for status in statuses
    )
    return CaseResult(case(case_id, family=family, kind=kind, since=since), runs)
