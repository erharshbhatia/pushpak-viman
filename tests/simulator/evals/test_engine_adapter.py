"""The engine behind the eval port, driven by buttons only (no model call), and the
reading of stored records before and after the redesign."""

import asyncio
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import cast
from uuid import uuid4

import pytest
from pydantic import JsonValue

from engine.conversation.consent import CONSENT_PROMPT_VERSION
from engine.conversation.payloads import PayloadKind, intent_payload, objective_payload
from engine.models.audit import ModelCallRecord
from engine.response.composer_types import Choice, OutboundMessage
from simulator.evals.engine_adapter import (
    EngineOrchestrator,
    EngineSession,
    Pending,
    _ModelCalls,
    _offers_requests,
    detected_language,
    objectives_of_focus,
    question_last,
    routing_of,
)
from simulator.evals.port import AskedQuestion, Routing, SetupRefused, Unavailable
from simulator.evals.results import RunStatus
from simulator.evals.runner import run_case_once
from simulator.evals.spec import Connector, MockFixtureSpec, WorldSpec
from tests.simulator.evals.fakes import case

REPO = Path(__file__).resolve().parents[3]
GRAPHS = REPO / "tests" / "fixtures" / "eval_graphs"


@pytest.fixture
def orchestrator() -> EngineOrchestrator:
    return EngineOrchestrator(repo=REPO, graphs_root=GRAPHS, model=False)


async def open_base(orchestrator: EngineOrchestrator) -> EngineSession:
    session = await orchestrator.open("base")
    assert isinstance(session, EngineSession)
    return session


async def test_a_tap_flow_is_observed_without_a_model(orchestrator: EngineOrchestrator) -> None:
    session = await open_base(orchestrator)
    try:
        started = await session.tap(intent="EV_PAY")
        assert started.routing is Routing.START
        assert started.started == ("ev_pay",)
        assert started.went_to == "ev_pay"
        assert started.asked is not None
        assert (started.asked.graph, started.asked.node) == ("ev_pay", "pick_method")
        assert started.asked.options == ("UPI", "Card", "Net banking")
        assert started.model_calls == 0
        assert started.objectives.active == "ev_pay"
        chosen = await session.tap(label="Card")
        assert chosen.routing is Routing.ANSWER
        assert chosen.started == ()
        assert chosen.asked is not None
        assert chosen.asked.node == "confirm"
        await session.tap(label="Yes")
        end = await session.end_state()
        assert [(r.graph, r.status, r.outcome) for r in end.runs] == [
            ("ev_pay", "COMPLETED", "PAID")
        ]
        assert end.runs[0].ctx["method"] == "CARD"
        assert end.operation_calls == {"evalfx.make_payment": 1}
    finally:
        await session.aclose()


async def test_a_button_not_shown_is_refused(orchestrator: EngineOrchestrator) -> None:
    session = await open_base(orchestrator)
    try:
        await session.tap(intent="EV_PAY")
        with pytest.raises(SetupRefused, match="Bitcoin"):
            await session.tap(label="Bitcoin")
    finally:
        await session.aclose()


async def test_reads_in_one_turn_reach_the_connector_once(orchestrator: EngineOrchestrator) -> None:
    made = case(
        script=[{"tap": {"intent": "EV_SUMMARY"}}, {"tap": {"label": "Yes"}}],
    ).model_copy(
        update={"end": None},
    )
    session = await open_base(orchestrator)
    try:
        seen = await session.tap(intent="EV_SUMMARY")
        assert seen.operations == {"evalfx.lookup_record": 1, "evalfx.live_amount": 2}
        assert seen.consent_calls == 0
        first = await session.end_state()
        assert first.operation_calls == {"evalfx.lookup_record": 1, "evalfx.live_amount": 2}
        await session.tap(label="Yes")
        second = await session.end_state()
        assert second.operation_calls["evalfx.lookup_record"] == 2
    finally:
        await session.aclose()
    assert (await run_case_once(made, orchestrator)).status is RunStatus.PASS


async def test_a_failed_objective_ends_failed(orchestrator: EngineOrchestrator) -> None:
    session = await open_base(orchestrator)
    try:
        seen = await session.tap(intent="EV_DOC")
        assert seen.started == ("ev_doc",)
        assert seen.asked is None
        (run,) = (await session.end_state()).runs
        assert run.status == "FAILED"
    finally:
        await session.aclose()


async def test_a_human_owned_chat_and_the_clock(orchestrator: EngineOrchestrator) -> None:
    session = await open_base(orchestrator)
    try:
        await session.tap(intent="EV_OWNED_SETUP")
        (run,) = (await session.end_state()).runs
        assert run.status == "WAITING_HUMAN"
        await session.advance(timedelta(hours=2))
    finally:
        await session.aclose()


async def test_the_conversation_question_and_its_answer(orchestrator: EngineOrchestrator) -> None:
    session = await open_base(orchestrator)
    try:
        await session.tap(intent="EV_PAY")
        # The first request kept for after takes the background lane; the
        # next one is queued and offered once the others are done.
        lane = await session.tap(intent="EV_BOOK")
        assert lane.objectives.background == "ev_book"
        queued = await session.tap(intent="EV_STATUS")
        assert queued.routing is Routing.QUEUED
        assert queued.objectives.queued == ("ev_status",)
        await session.tap(label="Card")
        handed = await session.tap(label="Yes")
        assert handed.asked is not None
        assert (handed.asked.graph, handed.asked.node) == ("ev_book", "pick_day")
        await session.tap(label="Monday")
        ended = await session.tap(label="Yes")
        assert ended.asked is not None
        assert (ended.asked.graph, ended.asked.node) == ("conversation", "next_up")
        assert ended.asked.options == ("Yes", "No")
        started = await session.tap(label="Yes")
        assert started.routing is Routing.START
        assert started.started == ("ev_status",)
        assert started.asked is not None
        assert started.asked.graph == "ev_status"
        assert started.objectives.active == "ev_status"
    finally:
        await session.aclose()


async def test_graphs_this_engine_cannot_load_are_unavailable(tmp_path: Path) -> None:
    (tmp_path / "common").symlink_to(GRAPHS / "common")
    broken = tmp_path / "broken" / "ev_x"
    broken.mkdir(parents=True)
    (broken / "graph.yaml").write_text("graph: {id: ev_x, version: 1, kind: ROOT}\nfuture: {}\n")
    orchestrator = EngineOrchestrator(repo=REPO, graphs_root=tmp_path)
    opened = await orchestrator.open("broken")
    assert isinstance(opened, Unavailable)
    assert "does not load on this engine" in opened.reason
    assert await orchestrator.open("broken") is opened


@pytest.mark.parametrize(
    ("record", "routing"),
    [
        ({"layer": "AGENT", "act": "ANSWER", "policy_rule": "answer"}, Routing.ANSWER),
        ({"layer": "AGENT", "act": "CORRECTION", "policy_rule": "correction"}, Routing.ANSWER),
        ({"layer": "SHORTCUT", "act": "NEW_INTENT", "policy_rule": "intent_button"}, Routing.START),
        ({"layer": "AGENT", "act": "RESUME", "policy_rule": "resume"}, Routing.RESUME),
        ({"layer": "AGENT", "act": "CANCEL", "policy_rule": "cancel"}, Routing.STOP),
        ({"layer": "AGENT", "act": "HUMAN_REQUEST", "policy_rule": "x"}, Routing.HUMAN),
        ({"layer": "SAFETY", "act": "HAZARD", "policy_rule": "safety_lexicon"}, Routing.SAFETY),
        ({"layer": "AGENT", "act": "SMALL_TALK", "policy_rule": "small_talk"}, Routing.CHAT),
        ({"layer": "AGENT", "act": "UNCLEAR", "policy_rule": "unclear"}, Routing.CLARIFY),
        ({"layer": "SHORTCUT", "act": "MENU", "policy_rule": "menu_keyword"}, Routing.CLARIFY),
        ({"layer": "AGENT_FAILED", "act": "REASK", "policy_rule": "x"}, Routing.REASK),
        ({"layer": "OWNER_AGENT", "act": "AGENT", "policy_rule": "owner_agent"}, Routing.AGENT),
        ({"layer": "AGENT", "act": "DECLINE", "policy_rule": "resume_offer"}, Routing.STOP),
        ({"layer": "AGENT", "act": "SOMETHING_NEW"}, Routing.OTHER),
        ({}, Routing.OTHER),
    ],
)
def test_routing_of_a_binding_record(record: dict[str, str], routing: Routing) -> None:
    assert routing_of(record)[0] is routing


@pytest.mark.parametrize(
    ("rule", "action", "routing"),
    [
        ("request.repeat", "ConfirmRepeat", Routing.CONFIRM_REPEAT),
        ("request.now", "PauseAndStart", Routing.START),
        ("request.after", "Reask", Routing.QUEUED),
        ("request.retry", "Retry", Routing.START),
        ("control.human_unavailable", "Reask", Routing.HUMAN_DECLINED),
        ("control.human_unavailable", "PersonUnavailable", Routing.HUMAN_DECLINED),
        ("control.human_passed", "PassHumanRequest", Routing.HUMAN),
        ("control.voice_handoff", "StartVoiceHandoff", Routing.HUMAN),
        ("control.stop", "Cancel", Routing.STOP),
        ("control.stop", "Reask", Routing.STOP),
        ("form.answer", "Resume", Routing.RESUME),
        ("form.answer", "StartObjective", Routing.START),
        ("answer", "Resume", Routing.RESUME),
        ("answer", "Start", Routing.START),
        ("answer", "Deliver", Routing.ANSWER),
        ("answer", "Reask", Routing.REASK),
        ("wait_turn", "Deliver", Routing.ANSWER),
        ("empty", "Reask", Routing.REASK),
        ("model_down", "Reask", Routing.REASK),
        ("unclear", "Clarify", Routing.CLARIFY),
        ("unclear.menu", "Menu", Routing.CLARIFY),
        ("owner_agent", "PostToAgent", Routing.AGENT),
        ("control.help", "Help", Routing.HELP),
        ("control.repeat", "Reask", Routing.REPEAT),
        ("hazard.model", "StartEmergency", Routing.SAFETY),
        ("answer.partial_yes", "Reask", Routing.REASK),
        ("answer.verified", "Deliver", Routing.ANSWER),
        ("answer.unverified", "Reask", Routing.REASK),
        ("answer.form_only", "Reask", Routing.REASK),
        ("answer.beside", "Reask", Routing.REASK),
        ("answer.claimed", "Reask", Routing.REASK),
        ("answer.same_request", "Start", Routing.START),
        ("answer.same_request", "PauseAndStart", Routing.START),
        ("answer.same_request", "Resume", Routing.RESUME),
        ("answer.same_request", "StartObjective", Routing.START),
        ("answer.same_request", "Cancel", Routing.STOP),
        ("answer.same_request", "Reask", Routing.REASK),
        ("asking.by_button", "Reask", Routing.REASK),
        ("no_intent", "CannotHelp", Routing.CANNOT_HELP),
        ("missing", "AskMissing", Routing.ASK_MISSING),
        ("changes", "Reask", Routing.CHANGE),
        ("changes", "Start", Routing.START),
        ("changes", "PauseAndStart", Routing.START),
        ("form.intent", "AskMissing", Routing.ASK_MISSING),
        ("form.intent", "CannotHelp", Routing.CANNOT_HELP),
        ("form.intent", "Start", Routing.START),
        ("form.topic", "Resume", Routing.RESUME),
        ("something.new", "Unknown", Routing.OTHER),
    ],
)
def test_routing_of_a_stored_plan(rule: str, action: str, routing: Routing) -> None:
    record: dict[str, JsonValue] = {
        "version": 2,
        "source": "model",
        "plan": {"rule": rule, "action": {"kind": action}},
    }
    assert routing_of(record)[0] is routing
    assert routing_of({"version": 2, "plan": {"rule": rule, "action": action}})[0] is routing


@pytest.mark.parametrize(
    ("action", "records", "routing"),
    [
        ({"kind": "Reask", "noted": True}, [], Routing.QUEUED),
        ({"kind": "Reask"}, [{"kind": "DropObjective", "objective": "x"}], Routing.STOP),
        ({"kind": "Reask"}, [], Routing.REASK),
    ],
)
@pytest.mark.parametrize("rule", ["answer", "answer.same_request"])
def test_a_reask_of_the_conversation_question(
    action: dict[str, JsonValue], records: list[JsonValue], routing: Routing, rule: str
) -> None:
    plan: dict[str, JsonValue] = {"rule": rule, "action": action, "records": records}
    assert routing_of({"version": 2, "source": "model", "plan": plan})[0] is routing


def test_objectives_from_the_focus_stack() -> None:
    state: dict[str, JsonValue] = {
        "focus_stack": [{"graph": "ev_pay@1"}, {"graph": "ev_book@1"}],
        "deferred_intents": [{"intent": "EV_STATUS", "graph": "ev_status@1"}],
    }
    view = objectives_of_focus(state)
    assert (view.active, view.paused, view.queued) == ("ev_book", ("ev_pay",), ("ev_status",))
    assert objectives_of_focus({}).active is None


def test_detected_language() -> None:
    assert detected_language({"proposed": {"language": "hi"}}) == "hi"
    assert detected_language({"version": 2, "reading": {"language": "bn"}}) == "bn"
    assert detected_language({"act": "ANSWER"}) is None
    assert detected_language(None) is None


def test_decision_record_keeps_the_reading_and_plan_not_reply_ids() -> None:
    from simulator.evals.engine_adapter import decision_record

    stored: dict[str, JsonValue] = {
        "version": 2,
        "source": "model",
        "reading": {"requests": []},
        "plan": {"rule": "no_intent", "action": {"kind": "Clarify"}},
        "consent": {"consents": False},
        "start_inputs": {},
        "replies": ["t1"],
        "target_traversal_id": "x",
    }
    assert decision_record(stored) == {
        "source": "model",
        "reading": {"requests": []},
        "plan": {"rule": "no_intent", "action": {"kind": "Clarify"}},
        "consent": {"consents": False},
    }
    assert decision_record(None) == {}


def _audit(prompt_ref: str, calls: int, *, in_run: bool = False) -> ModelCallRecord:
    scope = SimpleNamespace(prompt_ref=prompt_ref, traversal_id=uuid4() if in_run else None)
    usage = SimpleNamespace(input_tokens=100 * calls)
    return cast(
        ModelCallRecord,
        SimpleNamespace(scope=scope, response={"model_calls": calls}, usage=usage),
    )


async def test_the_consent_check_counts_as_the_orchestrators_and_on_its_own() -> None:
    refs: set[str] = set()
    calls = _ModelCalls(prompt_refs=refs)
    await calls.record(_audit("engine.reading@3", 1))
    await calls.record(_audit(CONSENT_PROMPT_VERSION, 1))
    await calls.record(_audit("ev_pay@1:extract", 2, in_run=True))
    assert (calls.total, calls.reading, calls.consent) == (4, 2, 1)
    assert calls.reading_input_tokens == 200  # the run's own call is not the orchestrator's
    assert refs == {"engine.reading@3", CONSENT_PROMPT_VERSION}


async def test_a_tenant_mock_world_runs_the_tenants_graphs_by_buttons() -> None:
    """`connector: tenant_mock` gives the world the tenant's connector on its in-process mock,
    with the named fixture loaded."""
    world = WorldSpec(
        connector=Connector.TENANT_MOCK,
        common="graphs",
        contact="5550100001",
        emergency_graph="emergency@1",
        handoff_graph="handoff@1",
        fixtures={"healthy": (MockFixtureSpec(base="healthy"),)},
    )
    tenant = EngineOrchestrator(repo=REPO, graphs_root=REPO, world=world, model=False)
    session = await tenant.open("tests/simulator/harness/graphs", fixture="healthy")
    assert isinstance(session, EngineSession), session
    try:
        started = await session.tap(intent="SIM_RESTART")
        assert started.started == ("sim_restart",)
        restarted = await session.tap(label="Yes")
        assert restarted.operations == {}  # counts the eval fixture's calls only
        (run,) = (await session.end_state()).runs
        assert run.status == "WAITING_EVENT"
        assert started.model_calls == restarted.model_calls == 0
    finally:
        await session.aclose()


async def test_without_a_model_text_is_read_empty_and_no_model_is_called() -> None:
    """`--no-model`: no key reaches the engine, typed text gets an empty reading (no call),
    and the run waits on its question."""
    offline = EngineOrchestrator(repo=REPO, graphs_root=GRAPHS, model=False)
    assert offline.info.model_id.startswith("none")
    session = await offline.open("base", key="c#1")
    assert isinstance(session, EngineSession)
    try:
        assert session.settings.models.google_api_key is None
        started = await session.tap(intent="EV_PAY")
        assert started.routing is Routing.START
        typed = await session.say("card please")
        assert typed.model_calls == 0
        assert typed.routing is Routing.CLARIFY  # an empty reading says nothing
        assert typed.asked is not None
        assert typed.asked.node == "pick_method"
    finally:
        await session.aclose()


async def test_parallel_worlds_share_nothing_that_changes() -> None:
    """Two worlds opened at once: their own clock, ids, connector, counters and tracker; the
    same key mints the same ids whichever world opened first."""
    shared = EngineOrchestrator(repo=REPO, graphs_root=GRAPHS)
    first, second = await asyncio.gather(
        shared.open("base", key="x#1"), shared.open("base", key="y#1")
    )
    assert isinstance(first, EngineSession)
    assert isinstance(second, EngineSession)
    try:
        assert first.clock is not second.clock
        assert first.tools is not second.tools
        assert first.tracker is not second.tracker
        assert first._calls is not second._calls
        assert first.seed != second.seed
        await asyncio.gather(first.tap(intent="EV_PAY"), second.tap(intent="EV_PAY"))
        await first.tap(label="Card")
        await first.tap(label="Yes")
        assert first.tools.calls == {"evalfx.make_payment": 1}
        assert dict(second.tools.calls) == {}
        first.clock.advance(timedelta(hours=1))
        assert second.clock.now() != first.clock.now()
    finally:
        await asyncio.gather(first.aclose(), second.aclose())
    again = EngineOrchestrator(repo=REPO, graphs_root=GRAPHS)
    reopened = await again.open("base", key="y#1")
    assert isinstance(reopened, EngineSession)
    try:
        assert reopened.seed == second.seed
        assert reopened._conversation == second._conversation
    finally:
        await reopened.aclose()


async def test_graph_sets_joined_by_plus_and_what_a_turn_sent() -> None:
    orchestrator = EngineOrchestrator(repo=REPO, graphs_root=GRAPHS)
    session = await orchestrator.open("base+sequencing")
    assert isinstance(session, EngineSession)
    try:
        started = await session.tap(intent="EV_CALLBACK")
        assert started.sent[-1] == "slot_pick"
        assert started.question_last is True
        assert started.menu is False
        assert [line["kind"] for line in started.lines] == ["start"]
        assert started.objectives.background is None
        chosen = await session.tap(label="Morning")
        assert chosen.went_to == "ev_callback"
        assert chosen.asked is not None
        # A question inside a subgraph is reported on its root graph.
        assert (chosen.asked.graph, chosen.asked.node) == ("ev_callback", "confirm_slot")
        assert chosen.asked.keep_or_change is False
        assert chosen.sent == ("slot_confirm",)
        done = await session.tap(label="Yes")
        assert done.sent == ("callback_done",)
        assert done.question_last is None
        paid = await session.tap(intent="EV_PAY")
        assert paid.started == ("ev_pay",)
    finally:
        await session.aclose()


def _message(
    text: str, response: str | None = None, choices: tuple[Choice, ...] = ()
) -> OutboundMessage:
    return OutboundMessage(text=text, response_id=response, choices=choices)


def test_question_last_finds_the_pending_question_among_the_messages() -> None:
    asked = AskedQuestion("ev_book", "pick_day")
    pending = Pending(asked, response="pick_day", text="Which day suits you?")
    question = _message("Which day suits you?", "pick_day")
    answer = _message("No incident right now.", "incident_status")
    assert question_last(None, [answer]) is None
    assert question_last(pending, []) is False
    assert question_last(pending, [answer, question]) is True
    assert question_last(pending, [question, answer]) is False
    assert question_last(pending, [_message("Sure.\n\nWhich day suits you?")]) is True
    yes = Choice(label="Yes", payload=objective_payload(PayloadKind.CONTINUE, uuid4()))
    own = Pending(AskedQuestion("conversation", "next_up"), conversation=True)
    assert question_last(own, [answer, _message("Shall we go on?", choices=(yes,))]) is True
    assert question_last(own, [answer]) is False


def test_a_menu_is_a_message_offering_requests() -> None:
    menu = Choice(label="Pay", payload=intent_payload("EV_PAY"))
    yes = Choice(label="Yes", payload=objective_payload(PayloadKind.CONTINUE, uuid4()))
    assert _offers_requests(_message("What can I do?", choices=(menu,)))
    assert not _offers_requests(_message("Shall we go on?", choices=(yes,)))
    assert not _offers_requests(_message("Hello"))
