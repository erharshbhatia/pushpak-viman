"""The eval file format: what loads and what is refused."""

from datetime import timedelta
from pathlib import Path

import pytest
from pydantic import ValidationError

from simulator.evals.loader import EvalFileError, load_eval_file
from simulator.evals.spec import (
    MODEL_ANSWER_REFUSED,
    AdvanceStep,
    EvalCase,
    ExpectSpec,
    TapTarget,
    parse_duration,
)
from tests.simulator.evals.fakes import case


def test_a_model_answer_in_a_case_is_refused() -> None:
    with pytest.raises(ValidationError, match="never gives the model's answer"):
        case(script=[{"say": {"text": "hi", "model": {"act": "ANSWER"}}}])
    with pytest.raises(ValidationError, match="never gives the model's answer"):
        case(script=[{"model": {"act": "ANSWER"}}])
    assert "never gives the model's answer" in MODEL_ANSWER_REFUSED


def test_say_takes_text_only() -> None:
    with pytest.raises(ValidationError):
        case(script=[{"say": {"text": "hi"}}])


def test_expect_before_any_message_is_refused() -> None:
    with pytest.raises(ValidationError, match="expect before any message"):
        case(script=[{"expect": {"routing": "ANSWER"}}, {"say": "hi"}])


def test_an_empty_expect_is_refused() -> None:
    with pytest.raises(ValidationError, match="at least one check"):
        ExpectSpec.model_validate({})


def test_unknown_step_and_unknown_check_are_refused() -> None:
    with pytest.raises(ValidationError, match="unknown step"):
        case(script=[{"click": "x"}])
    with pytest.raises(ValidationError):
        case(script=[{"say": "hi"}, {"expect": {"routed": "ANSWER"}}])


def test_tap_needs_exactly_one_target() -> None:
    with pytest.raises(ValidationError):
        TapTarget()
    with pytest.raises(ValidationError):
        TapTarget(label="Yes", intent="X")


def test_routing_accepts_one_value_or_a_list() -> None:
    assert ExpectSpec.model_validate({"routing": "START"}).routing == ("START",)
    assert ExpectSpec.model_validate({"routing": ["START", "ASK_MISSING"]}).routing == (
        "START",
        "ASK_MISSING",
    )
    with pytest.raises(ValidationError):
        ExpectSpec.model_validate({"routing": "MAYBE"})


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("90m", timedelta(minutes=90)), ("2h", timedelta(hours=2)), ("1d", timedelta(days=1))],
)
def test_durations(raw: str, expected: timedelta) -> None:
    assert parse_duration(raw) == expected
    step = case(script=[{"say": "x"}, {"advance": raw}]).script[1]
    assert isinstance(step, AdvanceStep)
    assert step.advance == expected


def test_a_bad_duration_is_refused() -> None:
    with pytest.raises(ValueError, match="duration"):
        parse_duration("soon")


def test_case_ids_are_unique_and_families_known(tmp_path: Path) -> None:
    (tmp_path / "graphs" / "common").mkdir(parents=True)
    (tmp_path / "graphs" / "base").mkdir()
    one = "  - {id: a, family: f, title: t, since: today, script: [{say: hi}]}\n"
    path = tmp_path / "x.evals.yaml"
    path.write_text("graphs_root: graphs\nfamilies: {f: {title: F}}\ncases:\n" + one + one)
    with pytest.raises(EvalFileError, match="duplicate case id"):
        load_eval_file(path)
    path.write_text(
        "graphs_root: graphs\nfamilies: {f: {title: F}}\ncases:\n"
        "  - {id: a, family: g, title: t, since: today, script: [{say: hi}]}\n"
    )
    with pytest.raises(EvalFileError, match="unknown family"):
        load_eval_file(path)


def test_a_missing_graph_set_is_refused(tmp_path: Path) -> None:
    (tmp_path / "graphs" / "common").mkdir(parents=True)
    path = tmp_path / "x.evals.yaml"
    path.write_text(
        "graphs_root: graphs\nfamilies: {f: {title: F}}\ncases:\n"
        "  - {id: a, family: f, title: t, since: today, graphs: nowhere, script: [{say: hi}]}\n"
    )
    with pytest.raises(EvalFileError, match="graph set 'nowhere'"):
        load_eval_file(path)


def test_select_filters_and_refuses_unknown_names(tmp_path: Path) -> None:
    for name in ("common", "base"):
        (tmp_path / "graphs" / name).mkdir(parents=True)
    path = tmp_path / "x.evals.yaml"
    row = "  - {id: %s, family: %s, title: t, since: today, tags: [%s], script: [{say: hi}]}\n"
    path.write_text(
        "graphs_root: graphs\nfamilies: {f: {title: F}, g: {title: G}}\ncases:\n"
        + row % ("a", "f", "hi")
        + row % ("b", "f", "en")
        + row % ("c", "g", "hi")
    )
    suite = load_eval_file(path)
    assert [c.id for c in suite.select(families=("f",), tags=("hi",))] == ["a"]
    with pytest.raises(EvalFileError, match="nope"):
        suite.select(cases=("nope",))


def test_typed_messages_are_counted() -> None:
    made: EvalCase = case(script=[{"tap": {"intent": "X"}}, {"say": "a"}, {"say": "b"}])
    assert made.typed_messages == 2


def test_a_world_names_its_common_directory_and_fixtures(tmp_path: Path) -> None:
    (tmp_path / "graphs" / "shared").mkdir(parents=True)
    (tmp_path / "graphs" / "base").mkdir()
    path = tmp_path / "x.evals.yaml"
    head = "graphs_root: graphs\nfamilies: {f: {title: F}}\n"
    one = "cases:\n  - {id: a, family: f, title: t, since: today, script: [{say: hi}]}\n"
    path.write_text(head + one)
    with pytest.raises(EvalFileError, match="no common/ directory"):
        load_eval_file(path)
    path.write_text(head + "world: {common: shared}\n" + one)
    assert load_eval_file(path).spec.world.common == "shared"
    path.write_text(head + "world: {fixtures: {x: [{base: b}]}}\n" + one)
    with pytest.raises(EvalFileError, match="fixtures need connector tenant_mock"):
        load_eval_file(path)
    path.write_text(
        head + "world: {connector: tenant_mock, common: shared, fixtures: {x: [{base: b}]}}\n"
        "cases:\n  - {id: a, family: f, title: t, since: today, fixture: y, script: [{say: hi}]}\n"
    )
    with pytest.raises(EvalFileError, match="unknown fixture 'y'"):
        load_eval_file(path)


def test_variants_need_the_placeholder_and_same_needs_two() -> None:
    base = {"id": "c", "family": "f", "title": "t", "since": "today"}
    with pytest.raises(ValidationError, match="variants need"):
        EvalCase.model_validate({**base, "variants": ["a"], "script": [{"say": "x"}]})
    with pytest.raises(ValidationError, match="needs variants"):
        EvalCase.model_validate({**base, "script": [{"say": "{variant}"}]})
    with pytest.raises(ValidationError, match="at least two"):
        EvalCase.model_validate(
            {**base, "variants": ["a"], "same": ["routing"], "script": [{"say": "{variant}"}]}
        )


def test_after_an_advance_only_the_timer_lines_are_checked() -> None:
    made = case(script=[{"say": "x"}, {"advance": "10m"}, {"expect": {"never_says": ["a"]}}])
    assert len(made.script) == 3
    with pytest.raises(ValidationError, match="after an advance only"):
        case(script=[{"say": "x"}, {"advance": "10m"}, {"expect": {"routing": "ANSWER"}}])


def test_graph_sets_are_joined_with_a_plus(tmp_path: Path) -> None:
    for name in ("common", "base", "extra"):
        (tmp_path / "graphs" / name).mkdir(parents=True)
    path = tmp_path / "x.evals.yaml"
    row = "  - {id: a, family: f, title: t, since: today, graphs: %s, script: [{say: hi}]}\n"
    head = "graphs_root: graphs\nfamilies: {f: {title: F}}\ncases:\n"
    path.write_text(head + row % "base+extra")
    assert load_eval_file(path).spec.cases[0].graph_sets == ("base", "extra")
    path.write_text(head + row % "base+nowhere")
    with pytest.raises(EvalFileError, match="graph set 'nowhere'"):
        load_eval_file(path)
    with pytest.raises(ValidationError):
        EvalCase.model_validate(
            {
                "id": "a",
                "family": "f",
                "title": "t",
                "since": "today",
                "graphs": "base+",
                "script": [{"say": "hi"}],
            }
        )


def test_line_and_lane_expectations_load() -> None:
    made = ExpectSpec.model_validate(
        {
            "lines": [{"kind": "handover", "source": "model", "about": "ev_book"}],
            "lines_not": [{"kind": "noted"}],
            "sent": ["hours"],
            "not_sent": ["pick_day"],
            "question_last": True,
            "menu": False,
            "asked": {"node": "ask_account", "keep_or_change": True},
            "objectives": {"background": "none"},
        }
    )
    assert made.lines is not None
    assert made.lines[0].about == "ev_book"
    with pytest.raises(ValidationError):
        ExpectSpec.model_validate({"lines": [{"kind": "start", "source": "llm"}]})
    with pytest.raises(ValidationError):
        ExpectSpec.model_validate({"lines": [{"kind": "start", "text": "hello"}]})
