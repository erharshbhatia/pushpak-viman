"""The warning rules, V019 and up.

Each fixture reproduces a mistake an author makes in the builder. The rules only warn: every
fixture still validates, so no stored graph can be refused by them. The demo graphs raise
none of the logic warnings, and of the authoring ones only the leftovers named here.
"""

from dataclasses import dataclass
from pathlib import Path

import pytest

from engine.bootstrap import build_graph_validation_env
from engine.graph.diagnostics import Severity
from engine.graph.validation import validate_path
from tests.graph.conftest import EXAMPLES, RULES, make_env
from tests.reserve.extension import install

LOGIC_CODES = frozenset({"V019", "V020", "V021", "V022", "V023", "V024", "V025"})
AUTHORING_CODES = frozenset(
    {"V026", "V027", "V028", "V029", "V030", "V031", "V032", "V034", "V035"}
)
START_INPUT_CODES = frozenset({"V041"})
HUMAN_REQUEST_CODES = frozenset({"V038"})  # V038 warns when no HANDOFF follows
WARNING_CODES = LOGIC_CODES | AUTHORING_CODES | HUMAN_REQUEST_CODES | START_INPUT_CODES
STORED_LEFTOVERS = {
    ("emergency", "V031", "types.AccountRef"),
    ("check_hardware", "V031", "context.next_question"),
    ("check_job_settings", "V031", "context.next_question"),
}
"""Declared and never used in the demo graphs, on purpose: a stored version is immutable, so
such a leftover stays until a new version removes it."""


@dataclass(frozen=True)
class Case:
    fixture: str
    code: str
    yaml_path: str
    says: str


CASES = [
    Case("v019_switch_case_never_matches", "V019", "nodes.route.edges.PAYED",
         "case 'PAYED' can never match: ctx.status is one of PENDING, PAID"),
    Case("v019_switch_case_never_matches", "V019", "nodes.check_flag.edges.yes",
         "ctx.flag is true or false"),
    Case("v020_policy_stray_output", "V020", "policies.triage.rules[0].then.result",
         "sets 'result', which is not one of its outputs (route)"),
    Case("v020_policy_stray_output", "V020", "policies.triage.rules[0].then.route",
         "sets route to 'NETWROK' (text), but route is one of NETWORK, COST"),
    Case("v020_policy_stray_output", "V020", "policies.triage.on_unknown.route",
         "sets route to true (true/false)"),
    Case("v021_subgraph_wrong_types", "V021", "nodes.call.input.account",
         "input 'account' of sub@1 is one reserve.Account, but ctx.concern is text"),
    Case("v021_subgraph_wrong_types", "V021", "nodes.call.input.note",
         "input 'note' of sub@1 is text, but 42 is a number"),
    Case("v021_subgraph_wrong_types", "V021", "nodes.call.save_as",
         "ctx.result is an int, so it cannot hold the outputs of sub@1"),
    Case("v022_ignored_timeout", "V022", "nodes.init.timeout",
         "sets a timeout, but a SET node ignores it"),
    Case("v023_type_wrong_expression", "V023", "nodes.route.edges.next[0].when",
         "count() counts the items of a list, a map or text, but ctx.thing is one local.Thing"),
    Case("v023_type_wrong_expression", "V023", "nodes.route.edges.next[1].when",
         "ctx.items is a list of string and the other side is text"),
    Case("v023_type_wrong_expression", "V023", "nodes.route.edges.next[2].when",
         "'OPNE' is not one of them, so this comparison is never true"),
    Case("v023_type_wrong_expression", "V023", "nodes.route.edges.next[3].when",
         "first() needs a list, but ctx.thing.name is text"),
    Case("v023_type_wrong_expression", "V023", "nodes.route.edges.next[4].when",
         "'OPNE' is not one of them, so this comparison is always true"),
    Case("v024_undeclared_business_error", "V024", "nodes.lookup.edges.business_error.NOT_FUOND",
         "routes on business error 'NOT_FUOND', which none of its tools declares"),
    Case("v025_duplicate_title", "V025", "nodes.greet_again.title",
         "node 'greet_again' has the same title as node 'greet': 'say HELLO'"),
    Case("v026_template_reads_missing_field", "V026", "responses.tell.text.en.default",
         "reads 'ctx.update.ticket.ticket_number', but local.Ticket has no field 'ticket_number'"),
    Case("v026_template_reads_missing_field", "V026", "responses.tell.text.en.web",
         "reads 'ctx.update.stauts', but local.Update has no field 'stauts'"),
    Case("v027_unknown_channel", "V027", "requires.channels[1]",
         "unknown channel 'Chatbot': the graph is never offered there"),
    Case("v027_unknown_channel", "V027", "responses.ask.text.en.WhatsApp",
         "unknown channel 'WhatsApp': this wording is never used"),
    Case("v028_empty_intent", "V028", "intents[1].description",
         "intent 'REPORT_FAULT' has an empty description"),
    Case("v028_empty_intent", "V028", "intents[1].examples",
         "intent 'REPORT_FAULT' has no example phrases"),
    Case("v029_empty_message", "V029", "responses.blank", "response 'blank' is empty"),
    Case("v029_empty_message", "V029", "responses.phrased",
         "AI-phrased response 'phrased' has no instructions and no text"),
    Case("v029_empty_message", "V029", "responses.phrased.fallback",
         "the fallback of AI-phrased response 'phrased' is empty"),
    Case("v030_id_with_spaces", "V030", "intents[0].id", "'Report a fault' contains spaces"),
    Case("v030_id_with_spaces", "V030", "responses.ask me", "'ask me' contains spaces"),
    Case("v031_unused_entries", "V031", "context.placeholder",
         "context slot 'placeholder' is not used"),
    Case("v031_unused_entries", "V031", "params.spare", "param 'spare' is not used"),
    Case("v031_unused_entries", "V031", "types.Leftover", "type 'Leftover' is not used"),
    Case("v031_unused_entries", "V031", "policies.unused_rule",
         "policy 'unused_rule' is not used"),
    Case("v031_unused_entries", "V031", "responses.never_sent",
         "response 'never_sent' is not used"),
    Case("v031_unused_entries", "V031", "prompts.spare_prompt",
         "prompt 'spare_prompt' is not used"),
    Case("v032_wait_source_not_linked", "V032", "nodes.await_restart.source",
         "node 'await_restart' waits for 'instance_operation' events, but no action before it links"),
    Case("v032_wait_source_not_linked", "V032", "nodes.await_early.source",
         "node 'await_early' waits for 'renewal' events"),
    Case("v032_wait_source_not_linked", "V032", "nodes.await_failed.source",
         "node 'await_failed' waits for 'renewal' events"),
    Case("v034_placeholders", "V034", "intents[0].id",
         "intent 'NEW_INTENT' still has the placeholder id"),
    Case("v034_placeholders", "V034", "intents[0].examples.Hindi",
         "'Hindi' is not a language code, so these phrases are never used"),
    Case("v034_placeholders", "V034", "params.limit", "param 'limit' is empty"),
    Case("v034_placeholders", "V034", "params.param", "'param' still has the placeholder name"),
    Case("v034_placeholders", "V034", "responses.response",
         "'response' still has the placeholder name"),
    Case("v034_placeholders", "V034", "responses.ask.text.en_2",
         "'en_2' is not a language code, so this wording is never used"),
    Case("v035_menu_labels", "V035", "intents[0].menu_label.en",
         "menu label 'Report a GPU Fault or Slow Job' (en) has 30 characters: WhatsApp shows "
         "at most 20 on a menu button, so customers see 'Report a GPU Fault…'"),
    Case("v035_menu_labels", "V035", "intents[0].menu_label.bn",
         "intent 'REPORT_FAULT' has an empty menu label (bn)"),
    Case("v035_menu_labels", "V034", "intents[0].menu_label.Hindi",
         "'Hindi' is not a language code, so this menu label is never used"),
    Case("v038_human_without_handoff", "V038", "defaults.on_human_request",
         "no HANDOFF is reachable from node 'done'"),
    Case("v041_skip_before_confirmed_act", "V041", "nodes.ask.when_known.mode",
         "node 'ask' skips a carried 'subject', which the confirmed write 'reset' reads"),
]  # fmt: skip


@pytest.mark.parametrize("case", CASES, ids=[f"{c.fixture}:{c.yaml_path}" for c in CASES])
def test_warning_fixture_reports_code_at_yaml_path(case: Case) -> None:
    (report,) = validate_path(RULES / case.fixture / "main", make_env())

    found = {(d.code, d.yaml_path): d for d in report.diagnostics}
    assert (case.code, case.yaml_path) in found, [d.render() for d in report.diagnostics]
    diagnostic = found[(case.code, case.yaml_path)]
    assert diagnostic.severity is Severity.WARNING
    assert case.says in diagnostic.message, diagnostic.message
    assert diagnostic.hint
    assert diagnostic.line is not None


@pytest.mark.parametrize("fixture", sorted({c.fixture for c in CASES}))
def test_a_warning_never_makes_a_graph_invalid(fixture: str) -> None:
    (report,) = validate_path(RULES / fixture / "main", make_env())

    assert report.is_valid, [d.render() for d in report.diagnostics if d.is_error]
    assert {d.code for d in report.diagnostics} <= WARNING_CODES


def test_each_fixture_reports_only_the_expected_findings() -> None:
    """No false positives inside the fixtures: e.g. the valid `PAID` case, `count(ctx.items)`
    and `status == 'OPEN'` are not reported."""
    for fixture in sorted({c.fixture for c in CASES}):
        (report,) = validate_path(RULES / fixture / "main", make_env())
        expected = {(c.code, c.yaml_path) for c in CASES if c.fixture == fixture}
        assert {(d.code, d.yaml_path) for d in report.diagnostics} == expected, fixture


def test_the_stored_graphs_still_validate_and_raise_no_new_warning() -> None:
    """All demo graphs with their connector's catalog, as `rengine graph import` and the builder
    validate them: no errors, no logic warnings, and only the known leftovers."""
    env = build_graph_validation_env(extension_hooks=[install])

    reports = validate_path(EXAMPLES, env)

    assert len(reports) == 10
    found: set[tuple[str, str, str]] = set()
    for report in reports:
        assert report.is_valid, [d.render() for d in report.diagnostics]
        assert not [d for d in report.diagnostics if d.code in LOGIC_CODES], report.diagnostics
        assert report.graph is not None
        found |= {
            (report.graph.id, d.code, d.yaml_path)
            for d in report.diagnostics
            if d.code in AUTHORING_CODES
        }
    assert found == STORED_LEFTOVERS


def test_a_question_timeout_points_to_prompt_ttl(tmp_path: Path) -> None:
    """V022: a CONFIRM ignores `timeout` (its expiry is `prompt_ttl` + the `timeout` edge)."""
    graph = tmp_path / "main"
    graph.mkdir()
    (graph / "graph.yaml").write_text(
        (RULES / "valid_minimal" / "main" / "graph.yaml")
        .read_text()
        .replace(
            "    prompt: ask\n    edges: {yes: done, no: done}",
            "    prompt: ask\n    timeout: 5m\n    edges: {yes: done, no: done, timeout: done}",
        )
    )

    (report,) = validate_path(graph, make_env())

    [diagnostic] = report.diagnostics
    assert (diagnostic.code, diagnostic.yaml_path) == ("V022", "nodes.ask.timeout")
    assert diagnostic.hint is not None
    assert "prompt_ttl" in diagnostic.hint


@pytest.mark.parametrize(("field", "valid"), [("id", True), ("channel", True), ("nope", False)])
def test_graphs_may_read_the_conversation_id(tmp_path: Path, field: str, valid: bool) -> None:
    """`conversation.id` is a graph input like `channel`; unknown fields stay errors."""
    graph = tmp_path / "main"
    graph.mkdir()
    (graph / "graph.yaml").write_text(
        (RULES / "valid_minimal" / "main" / "graph.yaml")
        .read_text()
        .replace(
            "    edges: {yes: done, no: done}",
            f"    edges: {{yes: route, no: done}}\n  route:\n    type: BRANCH\n    edges:\n"
            f'      next:\n        - {{when: "has(conversation.{field})", to: done}}\n'
            f"        - {{to: done}}",
        )
    )

    (report,) = validate_path(graph, make_env())

    assert report.is_valid is valid, [d.render() for d in report.diagnostics]
