"""One failing fixture per error rule, asserting the code and YAML path. The warning rules have
theirs in `test_warning_rules.py`, and the rules of `AGENT` tools in `test_agent_bindings.py`."""

from dataclasses import dataclass

import pytest

from engine.graph.linter import rules
from engine.graph.tools import TargetEnvironment
from engine.graph.validation import validate_path
from tests.graph.conftest import RULES, make_env
from tests.graph.test_warning_rules import CASES as WARNING_CASES

AGENT_CODES = frozenset({"V044", "V045", "V046", "V047"})
"""Covered by `test_agent_bindings.py` and `test_agent_provenance.py`."""


@dataclass(frozen=True)
class Case:
    fixture: str
    code: str
    yaml_path: str
    line: int | None = None
    graph: str = "main"
    target: TargetEnvironment = TargetEnvironment.LOCAL


CASES = [
    Case("v001_unknown_field", "V001", "nodes.ask.promt", line=13),
    Case("v001_unknown_node_type", "V001", "nodes.ask", line=10),
    Case("v002_dangling_edge", "V002", "nodes.ask.edges.yes", line=13),
    Case("v003_unreachable", "V003", "nodes.orphan", line=14),
    Case("v004_no_sink", "V004", "nodes.stuck", line=14),
    Case("v005_field_typo", "V005", "nodes.route.edges.next[0].when", line=21),
    Case("v005_unknown_type", "V005", "context.thing.type"),
    Case("v005_syntax_error", "V005", "nodes.compute.set.ctx.answer"),
    Case("v006_undeclared", "V006", "nodes.compute.set.ctx.missing"),
    Case("v006_read_before_write", "V006", "nodes.route.edges.next[0].when"),
    Case("v007_unknown_tool", "V007", "nodes.read.calls.data.tool"),
    Case("v007_bad_input", "V007", "nodes.read.calls.lock.input.subjekt"),
    Case("v008_write_in_fetch", "V008", "nodes.read.calls.lock.tool"),
    Case("v009_no_confirmation", "V009", "nodes.reset.requires_confirmation"),
    Case("v009_no_idempotency_key", "V009", "nodes.reset"),
    Case("v010_can_be_unknown", "V010", "nodes.route.edges.next[0].when"),
    Case("v010_stale_after_pause", "V010", "nodes.route.edges.next[0].when"),
    Case("v010_policy_without_on_unknown", "V010", "policies.check"),
    Case("v011_unknown_response", "V011", "nodes.ask.prompt"),
    Case("v011_undeclared_template_variable", "V011", "responses.ask.text.en.default"),
    Case("v011_llm_phrased_without_fallback", "V011", "responses.ask"),
    Case("v012_unpinned_version", "V012", "nodes.call.graph"),
    Case("v012_missing_outcome_edge", "V012", "nodes.call.edges"),
    Case("v012_recursive", "V012", "nodes.inner.graph", graph="sub"),
    Case("v013_root_without_intents", "V013", "graph.kind"),
    Case("v013_subgraph_without_interface", "V013", "graph.kind"),
    Case("v014_assumed_contract_in_uat", "V014", "nodes.read.calls.report.tool",
         target=TargetEnvironment.UAT),
    Case("v015_unbounded_cycle", "V015", "nodes.route"),
    Case("v016_missing_edge_label", "V016", "nodes.ask.edges.no"),
    Case("v016_turn_on_non_wait", "V016", "nodes.tell.edges.turn"),
    Case("v016_answer_without_exit", "V016", "nodes.ask.edges.next"),
    Case("v016_unknown_answer_exit", "V016", "nodes.ask.edges.choice.C"),
    Case("v017_root_without_defaults", "V017", "graph"),
    Case("v018_detour_enters_other_wait", "V018", "nodes.pause.edges.turn"),
    Case("v037_wait_key_required", "V037", "nodes.await_decision.key"),
    Case("v038_missing_human_node", "V038", "defaults.on_human_request"),
    Case("v039_accepts_offers", "V039", "accepts.name", line=10),
    Case("v040_when_known", "V040", "nodes.ask.when_known", line=18),
    Case("v042_chat_status_in_subgraph", "V042", "nodes.a.chat_status", graph="sub"),
    Case("v043_intent_about", "V043", "intents[0].about", line=7),
]  # fmt: skip


@pytest.mark.parametrize("case", CASES, ids=[c.fixture for c in CASES])
def test_rule_fixture_reports_code_at_yaml_path(case: Case) -> None:
    (report,) = validate_path(RULES / case.fixture / case.graph, make_env(case.target))

    found = {(d.code, d.yaml_path): d for d in report.diagnostics}
    assert (case.code, case.yaml_path) in found, [d.render() for d in report.diagnostics]
    diagnostic = found[(case.code, case.yaml_path)]
    assert diagnostic.file is not None
    assert diagnostic.file.endswith(f"{case.fixture}/{case.graph}/graph.yaml")
    assert diagnostic.line is not None
    if case.line is not None:
        assert diagnostic.line == case.line
    assert not report.is_valid


def test_every_rule_has_a_fixture() -> None:
    codes = {case.code for case in CASES} | {case.code for case in WARNING_CASES}
    assert codes | AGENT_CODES == {rule.code for rule in rules()}
    assert len(rules()) == len(codes | AGENT_CODES)


def test_v037_names_only_the_linked_wait_without_a_key() -> None:
    (report,) = validate_path(RULES / "v037_wait_key_required" / "main", make_env())

    named = [d for d in report.diagnostics if d.code == "V037"]
    assert [d.yaml_path for d in named] == ["nodes.await_decision.key"]
    assert "names no `key`" in named[0].message
    assert named[0].hint


def test_valid_minimal_fixture_passes_every_rule() -> None:
    (report,) = validate_path(RULES / "valid_minimal" / "main", make_env())

    assert report.diagnostics == ()
    assert report.is_valid


def test_the_same_graph_passes_v014_locally() -> None:
    (report,) = validate_path(RULES / "v014_assumed_contract_in_uat" / "main", make_env())

    assert report.is_valid
