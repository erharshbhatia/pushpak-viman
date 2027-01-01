"""V044 and V045: an `AGENT` tool's bindings, checked before a graph can be published."""

from pathlib import Path

import pytest

from engine.bootstrap import build_graph_validation_env
from engine.graph.diagnostics import Diagnostic
from engine.graph.registry import GraphRegistry
from tests.nodes.depot import install_depot

GRAPH = """
graph: {{id: g, version: 1, kind: ROOT, title: Test, connectors: [depot]}}
intents: [{{id: g, description: Test, examples: {{en: [test]}}}}]
defaults: {{prompt_ttl: 24h, on_prompt_expired: end}}
context:
  holder:  {{type: string, source: COMPUTED}}
  count:   {{type: int, source: COMPUTED}}
  late:    {{type: string, source: COMPUTED}}
  finding: {{type: "map<string, string>", source: MODEL}}
entry: start
nodes:
  start: {{type: SET, set: {{ctx.holder: "'h-1'", ctx.count: "1"}}, edges: {{next: look}}}}
  look:
    type: AGENT
    goal: g
    tools: [{tools}]
    max_iterations: 2
    token_budget: 100
    output: {{cause: {{type: string}}}}
    save_as: ctx.finding
    edges: {{next: end, error: end}}
  end: {{type: COMPLETE, outcome: DONE}}
prompts: {{g: Find out.}}
"""


def findings(tmp_path: Path, tools: str) -> list[Diagnostic]:
    (tmp_path / "g").mkdir()
    (tmp_path / "g" / "graph.yaml").write_text(GRAPH.format(tools=tools))
    env = build_graph_validation_env(extension_hooks=[install_depot])
    (report,) = GraphRegistry().load_dir(tmp_path, env)
    return [d for d in report.diagnostics if "nodes.look" in d.yaml_path]


@pytest.mark.parametrize(
    ("tools", "expected"),
    [
        ("{tool: depot.held, bind: {holder_id: ctx.holder}}, depot.events", None),
        ("depot.events, depot.held", ("V044", "nodes.look.tools[1]")),
        ("{tool: depot.held, bind: {status: \"'STUCK'\"}}", ("V044", "nodes.look.tools[0]")),
        (
            "{tool: depot.held, bind: {holder_id: ctx.holder, who: ctx.holder}}",
            ("V045", "nodes.look.tools[0].bind.who"),
        ),
        (
            "{tool: depot.held, bind: {holder_id: ctx.count}}",
            ("V045", "nodes.look.tools[0].bind.holder_id"),
        ),
        (
            "{tool: depot.held, bind: {holder_id: 7}}",
            ("V045", "nodes.look.tools[0].bind.holder_id"),
        ),
        (
            "{tool: depot.held, bind: {holder_id: ctx.nope}}",
            ("V006", "nodes.look.tools[0].bind.holder_id"),
        ),
        (
            "{tool: depot.held, bind: {holder_id: ctx.late}}",
            ("V006", "nodes.look.tools[0].bind.holder_id"),
        ),
        (
            "{tool: depot.scrap, bind: {item_id: ctx.holder}}",
            ("V008", "nodes.look.tools[0].tool"),
        ),
    ],
)
def test_bindings_are_validated(
    tmp_path: Path, tools: str, expected: tuple[str, str] | None
) -> None:
    found = findings(tmp_path, tools)

    assert [(d.code, d.yaml_path) for d in found] == ([expected] if expected else [])
    assert all(d.severity.value == "error" for d in found)


def test_an_open_identity_input_says_how_to_fix_it(tmp_path: Path) -> None:
    (finding,) = findings(tmp_path, "depot.held")

    assert "the model could choose whose data 'depot.held' reads" in finding.message
    assert finding.hint is not None
    assert "{tool: depot.held, bind: {holder_id: <expression>}}" in finding.hint
