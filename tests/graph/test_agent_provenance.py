"""V046 and V047: where an `AGENT` tool's identity comes from, and what its input gives away."""

from pathlib import Path

import pytest

from connectors_gpucloud.extension import install
from engine.bootstrap import build_graph_validation_env
from engine.graph.diagnostics import Diagnostic
from engine.graph.registry import GraphRegistry
from tests.nodes.depot import install_depot

GRAPH = """
graph: {{id: g, version: 1, kind: ROOT, title: Test, connectors: [depot, gpucloud]}}
intents: [{{id: g, description: Test, examples: {{en: [test]}}}}]
defaults: {{prompt_ttl: 24h, on_prompt_expired: end}}
context:
  typed:   {{type: string, source: CUSTOMER}}
  copied:  {{type: string, source: COMPUTED}}
  instance_id: {{type: string, source: CUSTOMER}}
  secret:  {{type: string, source: CUSTOMER, pii: true}}
  account: {{type: gpucloud.Account, source: ENTERPRISE}}
  picked:  {{type: string, source: CUSTOMER}}
  finding: {{type: "map<string, string>", source: MODEL}}
accepts: {{instance_id: {{}}}}
entry: ask
nodes:
  ask:
    type: COLLECT
    prompt: ask
    slot: {{name: typed, type: string, extract: none}}
    max_attempts: 1
    save_as: ctx.typed
    edges: {{next: find, exhausted: end}}
  find:
    type: FETCH
    calls: {{account: {{tool: accounts.find, input: {{identifier: conversation.contact.mobile}}, save_as: ctx.account}}}}
    edges: {{next: copy, error: end}}
  copy:
    type: SET
    set: {{ctx.copied: {copied}, ctx.secret: "'x'"}}
    edges: {{next: pick}}
  pick:
    type: CHOOSE
    prompt: ask
    options: {options}
    option_id: "item"
    option_label: ask
    save_as: ctx.picked
    edges: {{next: look}}
  look:
    type: AGENT
    goal: g
    input: {{seen: {seen}}}
    tools: [{{tool: depot.held, bind: {{holder_id: {holder}}}}}]
    max_iterations: 2
    token_budget: 100
    output: {{cause: {{type: string}}}}
    save_as: ctx.finding
    edges: {{next: end, error: end}}
  end: {{type: COMPLETE, outcome: DONE}}
prompts: {{g: Find out.}}
responses: {{ask: {{mode: TEMPLATE, text: {{en: {{default: Which?}}}}}}}}
"""


def findings(
    tmp_path: Path,
    *,
    holder: str = "ctx.account.account_id",
    seen: str = "\"'nothing'\"",
    copied: str = "\"'x'\"",
    options: str = "\"['a', 'b']\"",
) -> list[Diagnostic]:
    (tmp_path / "g").mkdir()
    text = GRAPH.format(holder=holder, seen=seen, copied=copied, options=options)
    (tmp_path / "g" / "graph.yaml").write_text(text)
    env = build_graph_validation_env(extension_hooks=[install_depot, install])
    (report,) = GraphRegistry().load_dir(tmp_path, env)
    assert [d for d in report.diagnostics if d.code in {"V001", "V005"}] == []
    return [d for d in report.diagnostics if d.code in {"V046", "V047"}]


@pytest.mark.parametrize(
    ("holder", "copied", "options"),
    [
        ("ctx.account.account_id", "\"'x'\"", "\"['a', 'b']\""),
        ("conversation.contact.mobile", "\"'x'\"", "\"['a', 'b']\""),
        ("ctx.copied", "ctx.account.account_id", "\"['a', 'b']\""),
        ("ctx.picked", "\"'x'\"", '"[ctx.account.account_id]"'),
        # What the customer said only picks between two values of the server's.
        (
            '"has(ctx.typed) ? ctx.account.account_id : conversation.contact.mobile"',
            "\"'x'\"",
            "\"['a', 'b']\"",
        ),
    ],
)
def test_an_identity_the_server_returned_is_fine(
    tmp_path: Path, holder: str, copied: str, options: str
) -> None:
    assert findings(tmp_path, holder=holder, copied=copied, options=options) == []


@pytest.mark.parametrize(
    ("holder", "copied", "options", "reason"),
    [
        ("ctx.typed", "\"'x'\"", "\"['a']\"", "'ask' saves what the customer says"),
        ("ctx.instance_id", "\"'x'\"", "\"['a']\"", "a message may fill it at start"),
        ("turn.text", "\"'x'\"", "\"['a']\"", "it is the customer's message"),
        ("ctx.copied", "ctx.typed", "\"['a']\"", "'copy' copies it"),
        ("ctx.picked", "\"'x'\"", '"[ctx.typed]"', "'pick' copies it"),
        ("\"'h-' + ctx.typed\"", "\"'x'\"", "\"['a']\"", "'ask' saves"),
    ],
)
def test_an_identity_the_customer_said_is_reported(
    tmp_path: Path, holder: str, copied: str, options: str, reason: str
) -> None:
    (found,) = findings(tmp_path, holder=holder, copied=copied, options=options)

    assert (found.code, found.severity.value) == ("V046", "warning")
    assert found.yaml_path == "nodes.look.tools[0].bind.holder_id"
    assert reason in found.message


@pytest.mark.parametrize("seen", ["ctx.account.plan", "ctx.typed", '"size(ctx.account.company)"'])
def test_an_input_without_personal_data_is_fine(tmp_path: Path, seen: str) -> None:
    assert findings(tmp_path, seen=seen) == []


@pytest.mark.parametrize(
    ("seen", "copied", "reason"),
    [
        ("ctx.secret", "\"'x'\"", "'secret' is declared pii"),
        ("\"'about ' + ctx.secret\"", "\"'x'\"", "'secret' is declared pii"),
        ("ctx.copied", "ctx.secret", "'copy' copies it"),
        ("ctx.copied", "ctx.account.phone", "'copy' copies it"),
        ('"[ctx.account]"', "\"'x'\"", "marked personal"),
        ("\"{'who': ctx.account}\"", "\"'x'\"", "marked personal"),
        ("ctx.account.email", "\"'x'\"", "email marked personal"),
        ("ctx.account", "\"'x'\"", "contact_name, email, phone marked personal"),
        ("conversation.contact.mobile", "\"'x'\"", "contact address"),
        ("conversation.contact", "\"'x'\"", "contact address"),
    ],
)
def test_personal_data_in_an_input_is_an_error(
    tmp_path: Path, seen: str, copied: str, reason: str
) -> None:
    (found,) = findings(tmp_path, seen=seen, copied=copied)

    assert (found.code, found.severity.value) == ("V047", "error")
    assert found.yaml_path == "nodes.look.input.seen"
    assert reason in found.message
