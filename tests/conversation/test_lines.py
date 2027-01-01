"""The checks on a model-worded conversation line, the internal
names it must never contain, and the configured lines (no model). Lines about another request (kept requests, own titles, the `about` fallbacks, the second
model). The model adapter itself is exercised with the real model in `test_lines_live.py`; here only through a runner that fails."""

import dataclasses
import json
from datetime import UTC, datetime
from uuid import uuid4

import pytest

from engine.conversation.line_phraser import ModelLinePhraser, line_problems, render_input
from engine.conversation.lines import (
    ConfiguredLines,
    Goal,
    LineAsk,
    LineKind,
    LineRequest,
    goal_of,
    internal_names,
    names_in,
)
from engine.conversation.messages import load_messages
from engine.conversation.replies import Replies
from engine.domain.clock import FrozenClock
from engine.models.tiers import Tier, TierConfig
from engine.response.claims import load_claim_rules
from engine.response.validator import ResponseValidator
from engine.routing.catalog import IntentEntry
from tests.conversation.failing_runner import NEVER_IN_TIME, FailingAgentRunner
from tests.conversation.harness import GRAPHS, REPO
from tests.graph_fixtures import load_registry

VALIDATOR = ResponseValidator(load_claim_rules(REPO / "config" / "response" / "claims.en.yaml"))
GOAL = Goal(about="Customer wants to see an invoice")
START = LineAsk(kind=LineKind.START, fallback="Of course, let me help you with that.", goal=GOAL)
INTERNAL = frozenset({"region finder", "view_invoice", "ask_pay_online"})


def problems(text: str, line: LineAsk = START) -> list[str]:
    return line_problems(text, line, INTERNAL, VALIDATOR)


def test_a_plain_line_about_the_goal_passes() -> None:
    assert problems("Sure, let me pull up your invoice for you.") == []


def test_a_line_with_an_internal_name_is_rejected_whatever_the_case() -> None:
    assert problems("Okay, I've stopped Region Finder.") == ["internal_name"]
    assert problems("Starting VIEW_INVOICE now.") == ["internal_name"]
    assert problems("Let's look at ask_pay_online.") == ["internal_name"]


def test_an_internal_name_inside_a_longer_word_is_not_a_match() -> None:
    assert not names_in("the region finders are open", frozenset({"region finder"}))


def test_a_raw_number_from_the_message_is_rejected_a_masked_one_grounds() -> None:
    masked = LineAsk(kind=LineKind.START, fallback="x", goal=GOAL, understood=("••••0002",))
    assert problems("Sure, I'll check the invoice for 5550000002.", masked) == ["ungrounded:NUMBER"]
    assert problems("Sure, I'll check the invoice for the number ending 0002.", masked) == []
    assert problems("Sure, I'll check the invoice for ••••0002.", masked) == []


def test_a_claim_that_something_was_done_is_rejected() -> None:
    assert problems("I've opened a ticket and I'll help.") == ["claim:ticket_opened"]


def test_question_marks_follow_the_kind() -> None:
    assert problems("Shall I help with your invoice?") == ["question"]
    asked = LineAsk(kind=LineKind.NEXT_PAUSED, fallback="x", goal=GOAL)
    assert problems("Shall we go back to your invoice?", asked) == []
    assert problems("Let's go back to your invoice.", asked) == ["not_a_question"]


def test_form_checks() -> None:
    assert problems("") == ["empty"]
    assert problems("Sure.\nLet me help.") == ["lines"]
    assert problems("Sure, " + "very " * 40 + "happy to help.") == ["too_long"]


def test_internal_names_cover_titles_ids_nodes_and_responses_but_not_plain_words() -> None:
    graphs = load_registry(GRAPHS)
    entry = IntentEntry(
        intent="TOY_PAY",
        description="pay",
        graph="toy_pay@1",
        graph_id="toy_pay",
        title="Toy payment",
    )
    names = internal_names(graphs, [entry])
    assert {"toy payment", "toy_pay", "toy_explain", "toy explanation"} <= names
    assert "is_clear" in names  # a node id
    assert "explain" not in names  # a plain-word node id is an ordinary word


async def test_configured_lines_are_the_fallbacks_with_no_model() -> None:
    request = LineRequest(
        tenant_id="t",
        conversation_id=uuid4(),
        turn_id=uuid4(),
        message="",
        lines=(START,),
        internal=frozenset(),
        timeout_s=1.0,
    )
    worded = await ConfiguredLines().word(request)
    assert worded.texts == ("Of course, let me help you with that.",)
    assert [(r.kind, r.source) for r in worded.records] == [("start", "configured")]


def test_the_model_input_carries_only_what_code_checked() -> None:
    line = LineAsk(
        kind=LineKind.START,
        fallback="x",
        goal=GOAL,
        understood=("Previous Invoice", "••••0002"),
        switched=True,
    )
    rendered = json.loads(render_input("show my invoice 5550000002", (line,)))
    assert rendered["lines"] == [
        {
            "kind": "start",
            "goal": GOAL.about,
            "understood": ["Previous Invoice", "••••0002"],
            "switched": True,
        }
    ]


def test_the_prompt_has_no_sample_utterances() -> None:
    """Owner rule: principles only (no quoted example lines)."""
    from engine.conversation.lines_prompt import LINES_INSTRUCTIONS

    assert '"' not in LINES_INSTRUCTIONS


# --- lines about another request ---------------------------------

PAY = Goal(
    about="Customer wants to pay an invoice", phrase="paying your invoice", own=frozenset({"pay"})
)
EXPLAIN = Goal(about="Customer wants something explained", own=frozenset({"toy explanation"}))
TITLES = frozenset({"pay", "toy explanation", "region finder", "toy_pay"})


def test_a_line_may_say_its_own_requests_title_but_no_other_title_or_id() -> None:
    noted = LineAsk(kind=LineKind.NOTED, fallback="x", goal=PAY)
    assert (
        line_problems("Noted, we'll help you pay once this is done.", noted, TITLES, VALIDATOR)
        == []
    )
    assert line_problems(
        "Noted, we'll look at the region finder after this.", noted, TITLES, VALIDATOR
    ) == ["internal_name"]
    assert line_problems("Noted, we'll come to toy_pay after this.", noted, TITLES, VALIDATOR) == [
        "internal_name"
    ]


def test_a_start_line_covers_its_kept_requests_by_their_own_titles_and_goals() -> None:
    start = LineAsk(kind=LineKind.START, fallback="x", goal=PAY, also=(EXPLAIN,))
    text = "Sure, let's pay now, and we'll get to the toy explanation once this is done."
    assert line_problems(text, start, TITLES, VALIDATOR) == []
    alone = LineAsk(kind=LineKind.START, fallback="x", goal=PAY)
    assert line_problems(text, alone, TITLES, VALIDATOR) == ["internal_name"]


def test_a_covering_line_may_be_longer_than_a_plain_one() -> None:
    text = "Sure, I can help you with that now, " + "and with the rest " * 8 + "after."
    assert 160 < len(text) <= 280
    plain = LineAsk(kind=LineKind.START, fallback="x", goal=PAY)
    covering = LineAsk(kind=LineKind.START, fallback="x", goal=PAY, more=True)
    assert line_problems(text, plain, TITLES, VALIDATOR) == ["too_long"]
    assert line_problems(text, covering, TITLES, VALIDATOR) == []


def test_the_model_input_carries_the_kept_requests_and_more_but_never_the_about_phrase() -> None:
    start = LineAsk(kind=LineKind.START, fallback="x", goal=EXPLAIN, also=(PAY,), more=True)
    rendered = json.loads(render_input("explain and pay and more", (start,)))
    assert rendered["lines"] == [
        {"kind": "start", "goal": EXPLAIN.about, "also": [PAY.about], "more": True}
    ]
    assert "paying your invoice" not in json.dumps(rendered)


def test_lines_about_another_request_are_worded_on_every_turn() -> None:
    assert LineAsk(kind=LineKind.NOTED, fallback="x").about_others
    assert LineAsk(kind=LineKind.HAND_OVER, fallback="x").about_others
    assert LineAsk(kind=LineKind.NEXT_QUEUED, fallback="x").about_others
    assert LineAsk(kind=LineKind.START, fallback="x", also=(PAY,)).about_others
    assert LineAsk(kind=LineKind.START, fallback="x", more=True).about_others
    assert not LineAsk(kind=LineKind.START, fallback="x").about_others
    assert not LineAsk(kind=LineKind.STILL_NEEDED, fallback="x").about_others
    assert not LineAsk(kind=LineKind.STOPPED, fallback="x").about_others


def test_a_goal_carries_the_about_phrase_and_the_names_it_may_say() -> None:
    entry = IntentEntry(
        intent="TOY_PAY",
        description="Customer wants  to pay",
        graph="toy_pay@1",
        graph_id="toy_pay",
        title="Toy payment",
        menu_label="Pay my invoice",
        about="paying your invoice",
    )
    goal = goal_of(entry)
    assert goal is not None
    assert goal.about == "Customer wants to pay"
    assert goal.phrase == "paying your invoice"
    assert goal.own == frozenset({"toy payment", "pay my invoice", "paying your invoice"})


def test_a_line_never_names_a_request_it_was_not_given() -> None:
    """With more requests than are kept, the start line names
    only its goal and the kept ones; another intent's menu label or `about` phrase (a request
    the reading did not keep) is refused, and the configured fallback is said instead."""
    graphs = load_registry(GRAPHS)
    pay = IntentEntry(
        intent="TOY_PAY",
        description="Customer wants to pay",
        graph="toy_pay@1",
        graph_id="toy_pay",
        title="Toy payment",
        menu_label="Pay my invoice",
        about="paying your invoice",
    )
    paper = IntentEntry(
        intent="TOY_PAPERLESS",
        description="Customer wants invoices by email",
        graph="toy_paperless@1",
        graph_id="toy_paperless",
        title="Toy paperless",
        menu_label="Go paperless",
        about="getting your invoices by email",
    )
    internal = internal_names(graphs, [pay, paper])
    assert {
        "pay my invoice",
        "paying your invoice",
        "go paperless",
        "getting your invoices by email",
    } <= (internal)
    start = LineAsk(kind=LineKind.START, fallback="x", goal=goal_of(pay), more=True)
    kept = "Sure, let's start on paying your invoice; you can ask about the rest once it's done."
    assert line_problems(kept, start, internal, VALIDATOR) == []
    dropped = "Sure, paying your invoice first, then getting your invoices by email after this."
    assert line_problems(dropped, start, internal, VALIDATOR) == ["internal_name"]
    assert line_problems("Sure, and we'll Go Paperless next.", start, internal, VALIDATOR) == [
        "internal_name"
    ]
    paperless = goal_of(paper)
    assert paperless is not None
    covering = dataclasses.replace(start, also=(paperless,))
    assert line_problems(dropped, covering, internal, VALIDATOR) == []


def test_a_detail_that_is_the_customers_own_question_is_said_as_a_topic() -> None:
    """A free-text answer can be the customer's question; its label reaches the
    line without its question mark, so a line that says it as written passes the `question`
    check, while a question the line asks itself still fails it."""
    start = LineAsk(kind=LineKind.START, fallback="x", goal=GOAL, understood=("••••iff?", "?"))
    assert start.understood == ("••••iff",)
    assert problems("Sure, I can help you understand ••••iff.", start) == []
    assert problems("Sure, shall I explain ••••iff?", start) == ["question"]


REPLIES = Replies(load_messages(REPO / "config" / "conversation"))


def test_a_fallback_names_one_request_by_its_about_phrase_else_stays_plain() -> None:
    text = REPLIES.text
    plain = Goal(about="Customer wants something explained")
    assert REPLIES.about_fallback(LineKind.NOTED, PAY) == (
        "Got it. We'll get to paying your invoice after this one."
    )
    assert REPLIES.about_fallback(LineKind.NOTED, plain) == text.noted
    assert REPLIES.about_fallback(LineKind.NOTED, PAY, (plain,)) == text.noted
    assert REPLIES.about_fallback(LineKind.ALREADY_NOTED, PAY) == (
        "I have paying your invoice down already. We'll get to it after this one."
    )
    assert REPLIES.about_fallback(LineKind.NEXT_QUEUED, PAY) == (
        "Earlier you also mentioned paying your invoice. Do you want to start on it now?"
    )
    assert REPLIES.about_fallback(LineKind.NEXT_PAUSED, PAY) == (
        "Do you want to go back to paying your invoice now?"
    )
    assert (
        REPLIES.about_fallback(LineKind.HAND_OVER, PAY) == "Let's move on to paying your invoice."
    )
    assert REPLIES.about_fallback(LineKind.HAND_OVER, None) == text.hand_over
    assert REPLIES.about_fallback(LineKind.STOPPED, PAY) is None
    assert "{" not in "".join(
        str(REPLIES.about_fallback(kind, plain)) for kind in LineKind if kind is not LineKind.START
    )


def test_a_start_fallback_covers_the_kept_requests_and_the_rest() -> None:
    text = REPLIES.text
    plain = Goal(about="Customer wants something explained")
    assert REPLIES.about_fallback(LineKind.START, None) == text.starting
    assert REPLIES.about_fallback(LineKind.START, None, (PAY,)) == (
        "Of course. Let's start with this, and then get to paying your invoice."
    )
    assert REPLIES.about_fallback(LineKind.START, None, (PAY, plain)) == text.starting_also
    assert REPLIES.about_fallback(LineKind.START, None, (plain,), more=True) == (
        f"{text.starting_also} {text.more_later}"
    )


def test_no_about_line_names_a_workflow_or_describes_the_bots_work() -> None:
    text = REPLIES.text
    lines = (
        text.noted_about,
        text.already_noted_about,
        text.next_paused_about,
        text.next_queued_about,
        text.hand_over,
        text.hand_over_about,
        text.starting_also,
        text.starting_also_about,
        text.more_later,
    )
    inside = ("stop", "paus", "queue", "resum", "cancel", "workflow", "process", "{title}")
    assert [line for line in lines if any(w in line.casefold() for w in inside)] == []


PRIMARY = TierConfig(
    tier=Tier.BINDING,
    model_id="primary",
    thinking_level="low",
    temperature=0.0,
    max_output_tokens=256,
    timeout_s=5.0,
    safety_threshold="BLOCK_ONLY_HIGH",
)
SECOND = dataclasses.replace(PRIMARY, model_id="second")
THIRD = dataclasses.replace(PRIMARY, model_id="third")


def _request(timeout_s: float) -> LineRequest:
    return LineRequest(
        tenant_id="t",
        conversation_id=uuid4(),
        turn_id=None,
        message="",
        lines=(LineAsk(kind=LineKind.HAND_OVER, fallback="Let's move on to it.", goal=PAY),),
        internal=frozenset(),
        timeout_s=timeout_s,
    )


async def test_a_late_first_model_leaves_time_for_the_second_and_no_third() -> None:
    clock = FrozenClock(datetime(2026, 12, 26, tzinfo=UTC))
    runner = FailingAgentRunner.failing(clock, [NEVER_IN_TIME])
    phraser = ModelLinePhraser(
        runner,
        chain=(PRIMARY, SECOND, THIRD),
        clock=clock,
        validator=VALIDATOR,
        primary_attempt_s=1.3,
    )
    worded = await phraser.word(_request(2.5))
    assert worded.texts == ("Let's move on to it.",)
    assert [(r.kind, r.source, r.failure) for r in worded.records] == [
        ("handover", "configured", "TIMEOUT")
    ]
    assert [r.model.model_id for r in runner.runs if r.model is not None] == ["primary", "second"]
    assert [r.budget.timeout_s for r in runner.runs] == pytest.approx([1.3, 1.2])


async def test_a_single_model_gets_the_whole_limit() -> None:
    clock = FrozenClock(datetime(2026, 12, 26, tzinfo=UTC))
    runner = FailingAgentRunner.failing(clock, [NEVER_IN_TIME])
    phraser = ModelLinePhraser(
        runner, chain=(PRIMARY,), clock=clock, validator=VALIDATOR, primary_attempt_s=1.3
    )
    await phraser.word(_request(2.5))
    assert [r.budget.timeout_s for r in runner.runs] == pytest.approx([2.5])


async def test_a_line_record_names_the_graphs_it_is_about_never_the_text() -> None:
    pay = Goal(about="pay", graph="toy_pay")
    explain = Goal(about="explain", graph="toy_explain")
    request = LineRequest(
        tenant_id="t",
        conversation_id=uuid4(),
        turn_id=None,
        message="",
        lines=(LineAsk(kind=LineKind.START, fallback="x", goal=pay, also=(explain,), more=True),),
        internal=frozenset(),
        timeout_s=1.0,
    )
    (record,) = (await ConfiguredLines().word(request)).records
    assert record.model_dump(exclude_defaults=True) == {
        "kind": "start",
        "source": "configured",
        "graph": "toy_pay",
        "also": ["toy_explain"],
        "more": True,
    }
