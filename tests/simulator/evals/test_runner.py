"""Running cases against the port, with a scripted orchestrator."""

import asyncio
from datetime import timedelta

from pydantic import JsonValue

from simulator.evals.port import EndState, Routing, RunView, SetupRefused, TurnObservation
from simulator.evals.results import RunStatus
from simulator.evals.runner import run_case_once, run_cases
from simulator.evals.spec import EvalCase
from tests.simulator.evals.fakes import ScriptedOrchestrator, ScriptedSession, case, observed

SCRIPT: list[dict[str, object]] = [
    {"tap": {"intent": "EV_PAY"}},
    {"say": "card please"},
    {"expect": {"routing": "ANSWER", "model_calls_max": 1}},
    {"advance": "2h"},
]


async def test_a_run_passes_and_records_each_message() -> None:
    orchestrator = ScriptedOrchestrator(
        replies=[observed(Routing.START, model_calls=0), observed(Routing.ANSWER)],
        end=EndState(runs=(RunView("ev_pay", "COMPLETED", "PAID"),), operation_calls={}),
    )
    made = case(script=SCRIPT).model_copy(update={"end": None})
    outcome = await run_case_once(made, orchestrator)
    assert outcome.status is RunStatus.PASS
    assert [t.typed for t in outcome.turns] == [False, True]
    session = orchestrator.sessions[0]
    assert session.log == ["tap:EV_PAY", "say:card please", "advance:7200"]
    assert session.closed


async def test_every_check_is_evaluated() -> None:
    orchestrator = ScriptedOrchestrator(replies=[observed(Routing.START), observed(Routing.CHAT)])
    made = EvalCase.model_validate(
        {
            "id": "c",
            "family": "f",
            "title": "t",
            "since": "today",
            "script": [
                {"say": "a"},
                {"expect": {"routing": "ANSWER"}},
                {"say": "b"},
                {"expect": {"routing": "ANSWER"}},
            ],
            "end": {"runs": {"ev_pay": 1}},
        }
    )
    outcome = await run_case_once(made, orchestrator)
    assert outcome.status is RunStatus.FAIL
    assert outcome.problems == (
        "step 1: routing START (START), expected ANSWER",
        "step 3: routing CHAT (CHAT), expected ANSWER",
        "end: 0 runs of ev_pay, expected 1",
    )


async def test_unavailable_is_not_applicable_and_not_repeated() -> None:
    orchestrator = ScriptedOrchestrator(unavailable="graphs do not load")
    ran = await run_cases([case()], orchestrator, repeat=3)
    (only,) = ran.results
    assert [run.status for run in only.runs] == [RunStatus.NA]
    assert only.first_problem == "graphs do not load"


class _Refusing(ScriptedSession):
    async def tap(self, *, label: str | None = None, intent: str | None = None) -> TurnObservation:
        raise SetupRefused(f"button {label!r} is not on offer")


async def test_a_refused_step_is_an_error_not_a_failure() -> None:
    orchestrator = ScriptedOrchestrator(session_type=_Refusing)
    outcome = await run_case_once(case(script=[{"tap": {"label": "Nope"}}]), orchestrator)
    assert outcome.status is RunStatus.ERROR
    assert outcome.problems == ("setup refused: button 'Nope' is not on offer",)
    assert orchestrator.sessions[0].closed


async def test_a_refused_step_after_a_failed_check_is_a_failure() -> None:
    orchestrator = ScriptedOrchestrator(replies=[observed(Routing.START)], session_type=_Refusing)
    made = case(
        script=[
            {"say": "a"},
            {"expect": {"routing": "ANSWER"}},
            {"tap": {"label": "Nope"}},
        ]
    )
    outcome = await run_case_once(made, orchestrator)
    assert outcome.status is RunStatus.FAIL
    assert outcome.problems == (
        "step 1: routing START (START), expected ANSWER",
        "setup refused: button 'Nope' is not on offer",
    )
    assert orchestrator.sessions[0].closed


async def test_an_exception_is_an_error() -> None:
    orchestrator = ScriptedOrchestrator(replies=[])  # say() pops from an empty queue
    outcome = await run_case_once(case(), orchestrator)
    assert outcome.status is RunStatus.ERROR
    assert outcome.problems[0].startswith("run: IndexError")


class _Hanging(ScriptedSession):
    async def say(self, text: str) -> TurnObservation:
        await asyncio.Event().wait()
        raise AssertionError("unreachable")


async def test_a_hung_run_is_an_error_and_the_world_is_closed() -> None:
    orchestrator = ScriptedOrchestrator(session_type=_Hanging)
    outcome = await run_case_once(case(), orchestrator, timeout_s=0.05)
    assert outcome.status is RunStatus.ERROR
    assert outcome.problems == ("run: no result within 0 s (hung)",)
    assert orchestrator.sessions[0].closed


async def test_repeat_and_bounded_concurrency() -> None:
    running = 0
    peak = 0

    class Slow(ScriptedOrchestrator):
        async def open(
            self,
            graphs: str,
            *,
            fixture: str | None = None,
            channel: str | None = None,
            contact: str | None = None,
            key: str = "",
        ) -> ScriptedSession:
            nonlocal running, peak
            running += 1
            peak = max(peak, running)
            await asyncio.sleep(0.01)
            running -= 1
            session = await super().open(graphs)
            assert isinstance(session, ScriptedSession)
            return session

    orchestrator = Slow(replies=[observed()])
    seen: list[tuple[str, int]] = []
    ran = await run_cases(
        [case("a"), case("b"), case("c")],
        orchestrator,
        repeat=2,
        concurrency=2,
        progress=lambda c, n, _: seen.append((c.id, n)),
    )
    assert [len(r.runs) for r in ran.results] == [2, 2, 2]
    assert peak <= 2
    assert sorted(seen) == [("a", 1), ("a", 2), ("b", 1), ("b", 2), ("c", 1), ("c", 2)]
    assert ran.wall_s > 0
    assert timedelta(seconds=ran.wall_s) < timedelta(seconds=5)


class _BrokenOpen(ScriptedOrchestrator):
    async def open(
        self,
        graphs: str,
        *,
        fixture: str | None = None,
        channel: str | None = None,
        contact: str | None = None,
        key: str = "",
    ) -> ScriptedSession:
        raise RuntimeError("container failed")


class _BrokenClose(ScriptedSession):
    async def aclose(self) -> None:
        raise RuntimeError("close failed")


async def test_a_world_that_fails_to_open_is_an_error_not_a_crash() -> None:
    outcome = await run_case_once(case(), _BrokenOpen())
    assert outcome.status is RunStatus.ERROR
    assert outcome.problems == ("open: RuntimeError: container failed",)


async def test_a_world_that_fails_to_close_is_an_error_not_a_crash() -> None:
    orchestrator = ScriptedOrchestrator(replies=[observed()], session_type=_BrokenClose)
    outcome = await run_case_once(case(), orchestrator)
    assert outcome.status is RunStatus.ERROR
    assert outcome.problems == ("close: RuntimeError: close failed",)
    assert len(outcome.turns) == 1


async def test_a_failing_run_keeps_each_message_with_its_reading_and_plan() -> None:
    """A failure is classified from the report, without a scratch wrapper."""
    record: dict[str, JsonValue] = {
        "reading": {"answer": {"kind": "value"}},
        "plan": {"rule": "answer"},
    }
    orchestrator = ScriptedOrchestrator(
        replies=[observed(Routing.START, model_calls=0), observed(Routing.CHAT, record=record)]
    )
    made = case(script=[*SCRIPT[:2], {"expect": {"routing": "ANSWER"}}])
    outcome = await run_case_once(made, orchestrator)
    assert outcome.status is RunStatus.FAIL
    assert [t.message for t in outcome.turns] == ["[tap EV_PAY]", "card please"]
    assert outcome.turns[1].decision == "CHAT"
    assert outcome.turns[1].record == record


class _ByText(ScriptedSession):
    """Answers a typed message with the routing named in it (`START …`, `CLARIFY …`)."""

    async def say(self, text: str) -> TurnObservation:
        self.log.append(f"say:{text}")
        return observed(Routing(text.split()[0]))


def _family(variants: list[str], same: list[str]) -> EvalCase:
    return EvalCase.model_validate(
        {
            "id": "fam",
            "family": "f",
            "title": "t",
            "since": "today",
            "variants": variants,
            "same": same,
            "script": [{"say": "{variant} please"}, {"expect": {"routing_not": "CANNOT_HELP"}}],
        }
    )


async def test_each_variant_runs_in_its_own_conversation_and_must_agree() -> None:
    orchestrator = ScriptedOrchestrator(session_type=_ByText)
    agreeing = await run_case_once(_family(["START a", "START b"], ["routing"]), orchestrator)
    assert agreeing.status is RunStatus.PASS
    assert [s.log for s in orchestrator.sessions] == [
        ["say:START a please"],
        ["say:START b please"],
    ]

    differing = await run_case_once(_family(["START a", "CLARIFY b"], ["routing"]), orchestrator)
    assert differing.status is RunStatus.FAIL
    assert differing.problems == (
        "expect 1: routing differs across variants ('START a': START; 'CLARIFY b': CLARIFY)",
    )


async def test_a_failing_variant_is_named() -> None:
    orchestrator = ScriptedOrchestrator(session_type=_ByText)
    outcome = await run_case_once(_family(["START a", "CANNOT_HELP b"], []), orchestrator)
    assert outcome.status is RunStatus.FAIL
    assert outcome.problems[0].startswith("[CANNOT_HELP b] step 1: routing CANNOT_HELP")


async def test_a_skipped_case_is_not_applicable_and_never_opened() -> None:
    orchestrator = ScriptedOrchestrator()
    skipped = case().model_copy(update={"skip": "needs a graph that is not published"})
    outcome = await run_case_once(skipped, orchestrator)
    assert outcome.status is RunStatus.NA
    assert outcome.problems == ("skipped: needs a graph that is not published",)
    assert orchestrator.sessions == []


async def test_a_case_channel_and_contact_are_passed_to_the_world() -> None:
    opened: list[tuple[str | None, str | None]] = []

    class Recording(ScriptedOrchestrator):
        async def open(
            self,
            graphs: str,
            *,
            fixture: str | None = None,
            channel: str | None = None,
            contact: str | None = None,
            key: str = "",
        ) -> ScriptedSession:
            opened.append((channel, contact))
            session = await super().open(graphs)
            assert isinstance(session, ScriptedSession)
            return session

    on_whatsapp = case().model_copy(update={"channel": "WHATSAPP"})
    await run_case_once(on_whatsapp, Recording(replies=[observed()]))
    no_mobile = case().model_copy(update={"contact": ""})  # a web chat with no mobile
    await run_case_once(no_mobile, Recording(replies=[observed()]))
    assert opened == [("WHATSAPP", None), (None, "")]


# --- parallel runs and no-model runs ------------------------------------------------------------


async def test_parallel_results_keep_case_order_whatever_order_runs_finish() -> None:
    """Later cases finish first; results and runs stay in case and run-number order, and each
    run opens its own world under its own key."""
    keys: list[str] = []
    delays = {"a": 0.03, "b": 0.02, "c": 0.0}

    class Reversed(ScriptedOrchestrator):
        async def open(
            self,
            graphs: str,
            *,
            fixture: str | None = None,
            channel: str | None = None,
            contact: str | None = None,
            key: str = "",
        ) -> ScriptedSession:
            keys.append(key)
            await asyncio.sleep(delays[key.split("#")[0]])
            session = await super().open(graphs)
            assert isinstance(session, ScriptedSession)
            return session

    finished: list[str] = []
    orchestrator = Reversed(replies=[observed()])
    ran = await run_cases(
        [case("a"), case("b"), case("c")],
        orchestrator,
        repeat=2,
        concurrency=6,
        progress=lambda c, n, _: finished.append(f"{c.id}#{n}"),
    )
    assert finished[0].startswith("c")  # completion order differs from case order
    assert [r.case.id for r in ran.results] == ["a", "b", "c"]
    assert sorted(keys) == ["a#1", "a#2", "b#1", "b#2", "c#1", "c#2"]
    assert len({id(s) for s in orchestrator.sessions}) == len(orchestrator.sessions) == 6


async def test_parallel_and_sequential_runs_give_the_same_results() -> None:
    cases = [case(f"c{n}", script=SCRIPT).model_copy(update={"end": None}) for n in range(4)]

    def make() -> ScriptedOrchestrator:
        return ScriptedOrchestrator(replies=[observed(Routing.START), observed(Routing.CHAT)])

    one = await run_cases(cases, make(), repeat=2, concurrency=1)
    many = await run_cases(cases, make(), repeat=2, concurrency=8)
    assert [(r.case.id, r.runs) for r in one.results] == [(r.case.id, r.runs) for r in many.results]


async def test_without_a_model_checks_after_a_typed_message_are_skipped_not_passed() -> None:
    orchestrator = ScriptedOrchestrator(
        replies=[observed(Routing.START, model_calls=0), observed(Routing.REASK)]
    )
    made = case(
        script=[
            {"tap": {"intent": "EV_PAY"}},
            {"expect": {"routing": "START"}},
            {"say": "card please"},
            {"expect": {"routing": "ANSWER"}},  # would fail: the stub's reading re-asks
        ]
    )
    outcome = await run_case_once(made, orchestrator, model=False)
    assert outcome.status is RunStatus.SKIPPED
    assert outcome.problems == ("no model: 1 check(s) after a typed message not judged",)
    assert orchestrator.sessions[0].log == ["tap:EV_PAY", "say:card please"]


async def test_without_a_model_a_failed_button_check_still_fails() -> None:
    orchestrator = ScriptedOrchestrator(replies=[observed(Routing.CHAT), observed(Routing.REASK)])
    made = case(script=[{"tap": {"intent": "EV_PAY"}}, {"expect": {"routing": "START"}}])
    outcome = await run_case_once(made, orchestrator, model=False)
    assert outcome.status is RunStatus.FAIL


async def test_without_a_model_a_button_path_passes_and_a_missing_button_after_text_skips() -> None:
    taps = case(script=[{"tap": {"intent": "EV_PAY"}}, {"expect": {"routing": "START"}}])
    passed = await run_case_once(
        taps, ScriptedOrchestrator(replies=[observed(Routing.START)]), model=False
    )
    assert passed.status is RunStatus.PASS

    class Refusing(ScriptedSession):
        async def tap(
            self, *, label: str | None = None, intent: str | None = None
        ) -> TurnObservation:
            raise SetupRefused("no such button")

    after_text = case(script=[{"say": "hi"}, {"tap": {"label": "Card"}}])
    skipped = await run_case_once(
        after_text,
        ScriptedOrchestrator(replies=[observed()], session_type=Refusing),
        model=False,
    )
    assert skipped.status is RunStatus.SKIPPED


async def test_without_a_model_variants_are_skipped_and_not_compared() -> None:
    orchestrator = ScriptedOrchestrator(session_type=_ByText)
    outcome = await run_case_once(
        _family(["START a", "CLARIFY b"], ["routing"]), orchestrator, model=False
    )
    assert outcome.status is RunStatus.SKIPPED


class _Timers(ScriptedSession):
    async def advance(self, delta: timedelta) -> tuple[str, ...]:
        return ("I'm here whenever you'd like to carry on.", "Capacity Check is closed.")


async def test_an_expect_after_an_advance_checks_the_lines_the_timers_sent() -> None:
    """Lines sent by timers are observable: an `expect` right after an
    `advance` now reads them (and only them)."""
    orchestrator = ScriptedOrchestrator(replies=[observed(Routing.START)], session_type=_Timers)
    made = case(
        script=[
            {"say": "a"},
            {"advance": "10m"},
            {"expect": {"never_says": ["Capacity Check"], "replies_max": 1}},
        ]
    )
    outcome = await run_case_once(made, orchestrator)
    assert outcome.status is RunStatus.FAIL
    assert outcome.problems == (
        "step 2: reply says 'Capacity Check'",
        "step 2: 2 messages sent, at most 1",
    )
