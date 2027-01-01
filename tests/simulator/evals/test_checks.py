"""Pure checks of an expectation against an observation or end state."""

from simulator.evals.checks import check_end, check_same, check_turn, same_language
from simulator.evals.port import (
    AskedQuestion,
    EndState,
    ObjectivesView,
    Routing,
    RunView,
    ToolCallView,
)
from simulator.evals.spec import EndSpec, ExpectSpec
from tests.simulator.evals.fakes import observed


def expect(**values: object) -> ExpectSpec:
    return ExpectSpec.model_validate(values)


def test_routing_one_of_and_none_of() -> None:
    seen = observed(Routing.START)
    assert check_turn(expect(routing=["START", "ASK_MISSING"]), seen) == []
    assert check_turn(expect(routing="ANSWER"), seen) == ["routing START (START), expected ANSWER"]
    assert check_turn(expect(routing_not="START"), seen) == ["routing START (START) is excluded"]


def test_started_is_compared_as_a_set_and_empty_means_none() -> None:
    seen = observed(started=("b", "a"))
    assert check_turn(expect(started=["a", "b"]), seen) == []
    assert check_turn(expect(started=[]), seen) == ["started ['b', 'a'], expected []"]


def test_asked() -> None:
    seen = observed(asked=AskedQuestion("ev_pay", "confirm", ("Yes", "No")))
    assert check_turn(expect(asked={"graph": "ev_pay", "node": "confirm"}), seen) == []
    assert check_turn(expect(asked={"has_options": False}), seen)
    assert check_turn(expect(asked="none"), seen) == ["asked ev_pay.confirm, expected nothing"]
    assert check_turn(expect(asked="none"), observed()) == []
    assert check_turn(expect(asked={"node": "x"}), observed()) == [
        "no question pending, expected one"
    ]


def test_model_calls_max() -> None:
    assert check_turn(expect(model_calls_max=0), observed(model_calls=0)) == []
    assert check_turn(expect(model_calls_max=0), observed(model_calls=2)) == [
        "2 model calls, at most 0"
    ]


def test_language_matches_on_the_primary_tag() -> None:
    assert same_language("hi-en", "hi")
    assert same_language("hi_IN", "HI")
    assert not same_language("en", "hi")
    assert not same_language(None, "en")
    assert same_language("hinglish", "hi")
    assert same_language("Banglish", "bn")


def test_objectives() -> None:
    view = ObjectivesView(
        active="ev_book",
        paused=("ev_pay",),
        queued=("a", "b"),
        details={"ev_statement": {"period": "October 2026"}},
    )
    seen = observed(objectives=view)
    ok = {"active": "ev_book", "paused": ["ev_pay"], "queued": ["a", "b"]}
    assert check_turn(expect(objectives=ok), seen) == []
    assert check_turn(expect(objectives={"queued": ["b", "a"]}), seen)  # order matters
    assert check_turn(expect(objectives={"active": "none"}), seen) == [
        "active objective ev_book, expected None"
    ]
    assert check_turn(expect(objectives={"active": "none"}), observed()) == []
    detail_ok = {"details": {"ev_statement": {"period": "~oct"}}}
    assert check_turn(expect(objectives=detail_ok), seen) == []
    detail_bad = {"details": {"ev_statement": {"period": "~sep"}}}
    assert check_turn(expect(objectives=detail_bad), seen)


def end(*runs: RunView, **calls: int) -> EndState:
    return EndState(runs=runs, operation_calls=calls)


def test_runs_and_ended() -> None:
    state = end(
        RunView("ev_pay", "COMPLETED", "PAID", {"method": "CARD"}),
        RunView("ev_pay", "AWAITING_INPUT", None),
    )
    spec = EndSpec.model_validate({"runs": {"ev_pay": 2, "ev_book": 0}})
    assert check_end(spec, state) == []
    assert check_end(EndSpec.model_validate({"ended": {"ev_pay": "AWAITING_INPUT"}}), state) == []
    assert check_end(EndSpec.model_validate({"ended": {"ev_pay": "PAID"}}), state) == [
        "last ev_pay run is AWAITING_INPUT/None, expected PAID"
    ]
    assert check_end(EndSpec.model_validate({"ended": {"ev_x": "PAID"}}), state)


def test_outcome_or_status_matches_ended() -> None:
    state = end(RunView("ev_pay", "COMPLETED", "PAID"))
    assert check_end(EndSpec.model_validate({"ended": {"ev_pay": "PAID"}}), state) == []
    assert check_end(EndSpec.model_validate({"ended": {"ev_pay": "COMPLETED"}}), state) == []


def test_calls_and_ctx() -> None:
    state = end(RunView("ev_status", "COMPLETED", "TOLD", {"ref": "482913", "n": 3}), op=1)
    spec = EndSpec.model_validate(
        {"calls": {"op": 1, "other": 0}, "ctx": {"ev_status": {"ref": " 482913 ", "n": 3.0}}}
    )
    assert check_end(spec, state) == []
    wrong = EndSpec.model_validate({"calls": {"op": 2}, "ctx": {"ev_status": {"ref": "1"}}})
    assert check_end(wrong, state) == [
        "op called 1 times, expected 2",
        "ev_status ctx.ref='482913', expected '1'",
    ]


def test_any_value_wildcard() -> None:
    state = end(RunView("g", "COMPLETED", None, {"a": "x", "b": None}))
    assert check_end(EndSpec.model_validate({"ctx": {"g": {"a": "*"}}}), state) == []
    assert check_end(EndSpec.model_validate({"ctx": {"g": {"b": "*"}}}), state)


def test_reply_differs_compares_only_with_the_previous_reply() -> None:
    menu = observed(replies=("first",))
    other = observed(replies=("second",))
    assert check_turn(expect(reply_differs=True), other, menu) == []
    assert check_turn(expect(reply_differs=True), menu, menu) == [
        "the reply repeats the previous reply word for word"
    ]
    assert check_turn(expect(reply_differs=True), menu, None) == []


def test_says_and_never_says_read_this_message_replies_without_case() -> None:
    seen = observed(replies=("Which usage would you like?", "Pick one."))
    assert check_turn(expect(says=["which USAGE", "pick one"]), seen) == []
    assert check_turn(expect(says=["OTP"]), seen) == ["reply does not say 'OTP'"]
    assert check_turn(expect(never_says=["otp"]), seen) == []
    assert check_turn(expect(never_says=["would you"]), seen) == ["reply says 'would you'"]


def test_asked_not_excludes_one_question_and_passes_with_none() -> None:
    seen = observed(asked=AskedQuestion("view_usage", "select_usage_type", ("Monthly",)))
    assert check_turn(expect(asked_not={"node": "choose_action"}), seen) == []
    assert check_turn(expect(asked_not={"node": "select_usage_type"}), seen) == [
        "asked view_usage.select_usage_type, which is excluded"
    ]
    assert check_turn(expect(asked_not={"node": "select_usage_type"}), observed()) == []


def test_tool_calls_count_every_connector_and_match_request_values() -> None:
    end = EndState(
        runs=(),
        operation_calls={},
        tool_calls=(
            ToolCallView("accounts.send_code", {"purpose": "ACCOUNT_ACTION", "channel": "WEB"}),
            ToolCallView("accounts.lookup", {"mobile": "[REDACTED]"}),
        ),
    )
    passing = EndSpec(
        tool_calls={"accounts.send_code": 1, "accounts.check_code": 0},
        tool_args={"accounts.send_code": {"purpose": "account_action"}},
        tool_args_not={"accounts.send_code": {"purpose": "LOGIN"}},
    )
    assert check_end(passing, end) == []
    failing = EndSpec(
        tool_calls={"accounts.send_code": 0},
        tool_args={"accounts.send_code": {"purpose": "LOGIN"}},
        tool_args_not={"accounts.send_code": {"channel": "~web"}},
    )
    problems = check_end(failing, end)
    assert problems[0] == "tool accounts.send_code called 1 times, expected 0"
    assert problems[1].startswith("no accounts.send_code call with {'purpose': 'LOGIN'}")
    assert problems[2] == "a accounts.send_code call has {'channel': '~web'}, which is excluded"


def test_same_compares_variants_step_by_step() -> None:
    start = observed(Routing.START, started=("view_usage",))
    other = observed(Routing.START, started=("faq",))
    assert check_same(["routing"], [("a", [start]), ("b", [other])]) == []
    assert check_same(["started"], [("a", [start]), ("b", [other])]) == [
        "expect 1: started differs across variants ('a': view_usage; 'b': faq)"
    ]


def test_lines_match_kind_source_and_what_they_are_about() -> None:
    seen = observed(
        lines=(
            {"kind": "start", "source": "model", "also": ["ev_book", "ev_status"], "more": True},
            {"kind": "handover", "source": "model", "graph": "ev_book"},
        )
    )
    wanted = [
        {"kind": "start", "source": "model", "also": ["ev_book"], "more": True},
        {"kind": "handover", "about": "ev_book"},
    ]
    assert check_turn(expect(lines=wanted), seen) == []
    assert check_turn(expect(lines_not=[{"kind": "noted"}]), seen) == []
    (problem,) = check_turn(expect(lines=[{"kind": "handover", "source": "configured"}]), seen)
    assert problem.startswith("no line handover, source configured (lines: ")
    assert "handover/model graph=ev_book" in problem
    assert check_turn(expect(lines_not=[{"kind": "start"}]), seen)
    assert check_turn(expect(lines=[{"kind": "start", "more": False}]), seen)


def test_a_line_key_the_engine_does_not_record_fails_cleanly() -> None:
    seen = observed(lines=({"kind": "start", "source": "model"},))
    (problem,) = check_turn(expect(lines=[{"kind": "start", "also": ["ev_book"]}]), seen)
    assert "no line start, also ['ev_book']" in problem
    assert check_turn(expect(lines=[{"kind": "start", "about": "ev_pay"}]), seen)
    assert check_turn(expect(lines=[{"kind": "start"}]), observed())


def test_sent_and_not_sent_compare_response_ids() -> None:
    seen = observed(sent=("", "incident_status", "pick_day"))
    assert check_turn(expect(sent=["incident_status"], not_sent=["outage_helpful"]), seen) == []
    assert check_turn(expect(sent=["hours"]), seen) == [
        "no message from response 'hours' (sent ['', 'incident_status', 'pick_day'])"
    ]
    assert check_turn(expect(not_sent=["pick_day"]), seen) == [
        "a message from response 'pick_day' was sent"
    ]


def test_question_last_and_menu() -> None:
    assert check_turn(expect(question_last=True), observed(question_last=True)) == []
    assert check_turn(expect(question_last=True), observed(question_last=False))
    assert check_turn(expect(question_last=True), observed()) == [
        "no question pending, expected one as the last message"
    ]
    assert check_turn(expect(question_last=False), observed(question_last=False)) == []
    assert check_turn(expect(menu=False), observed(menu=True)) == ["a menu was shown"]
    assert check_turn(expect(menu=True), observed()) == ["no menu was shown, expected one"]


def test_keep_or_change_question() -> None:
    offer = observed(asked=AskedQuestion("ev_register", "ask_account", ("Yes", "No"), True))
    plain = observed(asked=AskedQuestion("ev_register", "ask_account"))
    assert check_turn(expect(asked={"node": "ask_account", "keep_or_change": True}), offer) == []
    assert check_turn(expect(asked={"keep_or_change": True}), plain) == [
        "question ev_register.ask_account is not a keep-or-change"
    ]
    excluded = {"node": "ask_account", "keep_or_change": False}
    assert check_turn(expect(asked_not=excluded), offer) == []
    assert check_turn(expect(asked_not=excluded), plain)


def test_the_background_objective() -> None:
    lanes = observed(objectives=ObjectivesView(active="ev_pay", background="ev_book"))
    assert check_turn(expect(objectives={"background": "ev_book"}), lanes) == []
    assert check_turn(expect(objectives={"background": "none"}), observed()) == []
    # An engine without the lane reports none: the expectation fails, it never errors.
    assert check_turn(expect(objectives={"background": "ev_book"}), observed()) == [
        "background objective None, expected ev_book"
    ]
