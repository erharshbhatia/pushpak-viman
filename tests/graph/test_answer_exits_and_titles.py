"""Per-answer exits on `CHOOSE` and node titles in the spec and linter."""

from pathlib import Path

from engine.graph.diagnostics import Diagnostic
from engine.graph.positions import SourceMap
from engine.graph.spec.graph import GraphSpec, parse_graph_spec
from engine.graph.spec.nodes.base import TITLE_MAX
from engine.graph.spec.nodes.choose import ChooseSpec
from engine.graph.validation import GraphReport, validate_path
from tests.graph.conftest import make_env

GRAPH = """\
graph: {{id: main, version: 1, kind: ROOT, title: answers}}
intents:
  - id: SAY_HELLO
    description: Customer says hello
    examples: {{en: ["hello"]}}
defaults: {{prompt_ttl: 24h, on_prompt_expired: expired}}
context:
  pick: {{type: string, source: CUSTOMER}}
  copy: {{type: string, source: COMPUTED}}
  items: {{type: "list<string>", source: COMPUTED}}
entry: start
nodes:
  start:
    type: SET
    set: {{ctx.items: "['x', 'y']"}}
    edges: {{next: ask}}
  ask:
    type: CHOOSE
    prompt: ask
{config}
    save_as: ctx.pick
    edges: {edges}
  copy_pick:
    type: SET
    set: {{ctx.copy: ctx.pick}}
    edges: {{next: done}}
  done: {{type: COMPLETE, outcome: DONE}}
  expired: {{type: COMPLETE, outcome: EXPIRED}}
responses:
  ask: {{mode: TEMPLATE, text: {{en: {{default: "Pick one"}}}}}}
"""
FIXED = "    choices: [A, B, C]"
FROM_DATA = '    options: ctx.items\n    option_id: "item"\n    option_label: ask'


def _validate(tmp_path: Path, edges: str, config: str = FIXED) -> GraphReport:
    graph = tmp_path / "main"
    graph.mkdir()
    (graph / "graph.yaml").write_text(GRAPH.format(config=config, edges=edges))
    (report,) = validate_path(graph, make_env())
    return report


def _findings(report: GraphReport) -> list[tuple[str, str]]:
    return [(d.code, d.yaml_path) for d in report.diagnostics]


def test_every_answer_with_its_own_exit_needs_no_next(tmp_path: Path) -> None:
    report = _validate(tmp_path, "{choice.A: copy_pick, choice.B: done, choice.C: done}")

    assert report.is_valid, [d.render() for d in report.diagnostics]
    assert _findings(report) == []


def test_answer_exits_and_next_together_and_the_answer_is_saved_on_its_exit(
    tmp_path: Path,
) -> None:
    """`copy_pick` reads `ctx.pick` after `choice.A`: the answer is written on its own exit
    as on `next` (V006 dataflow)."""
    report = _validate(tmp_path, "{choice.A: copy_pick, next: done}")

    assert report.is_valid, [d.render() for d in report.diagnostics]
    assert _findings(report) == []


def test_an_answer_with_neither_its_exit_nor_next_is_an_error_naming_it(tmp_path: Path) -> None:
    report = _validate(tmp_path, "{choice.A: copy_pick, choice.C: done}")

    [diagnostic] = report.diagnostics
    assert (diagnostic.code, diagnostic.yaml_path) == ("V016", "nodes.ask.edges.next")
    assert diagnostic.is_error
    assert diagnostic.hint is not None
    assert "'B'" in diagnostic.hint
    assert "'A'" not in diagnostic.hint


def test_without_answer_exits_next_is_required_as_before(tmp_path: Path) -> None:
    report = _validate(tmp_path, "{timeout: done}")

    [diagnostic] = [d for d in report.diagnostics if d.code == "V016"]
    assert (diagnostic.code, diagnostic.yaml_path) == ("V016", "nodes.ask.edges.next")
    assert diagnostic.hint is None


def test_an_exit_for_an_answer_not_listed_is_refused(tmp_path: Path) -> None:
    report = _validate(tmp_path, "{next: copy_pick, choice.D: done}")

    assert _findings(report) == [("V016", "nodes.ask.edges.choice.D")]


def test_options_from_data_take_no_answer_exits(tmp_path: Path) -> None:
    report = _validate(tmp_path, "{next: copy_pick, choice.x: done}", config=FROM_DATA)

    assert _findings(report) == [("V016", "nodes.ask.edges.choice.x")]


def test_answer_labels_and_writes() -> None:
    node = ChooseSpec.model_validate(
        {"type": "CHOOSE", "prompt": "p", "choices": ["A", "B"], "save_as": "ctx.pick"}
    )

    assert node.answer_labels() == {"choice.A", "choice.B"}
    for label in ("next", "choice.A"):
        assert node.writes(label, _NO_FACTS) == {"pick"}
    assert node.writes("timeout", _NO_FACTS) == frozenset()


class _NoFacts:
    def subgraph_outcomes(self, ref: str) -> frozenset[str] | None:
        return None

    def subgraph_outputs(self, ref: str, outcome: str) -> frozenset[str] | None:
        return None

    @property
    def declared_slots(self) -> frozenset[str]:
        return frozenset()


_NO_FACTS = _NoFacts()


def _parse(node: dict[str, object]) -> GraphSpec | list[Diagnostic]:
    data = {
        "graph": {"id": "g", "version": 1, "kind": "ROOT", "title": "G"},
        "entry": "n",
        "nodes": {"n": node},
    }
    parsed = parse_graph_spec(data, SourceMap.empty())
    return parsed if isinstance(parsed, GraphSpec) else list(parsed)


def test_every_node_type_takes_an_optional_title() -> None:
    parsed = _parse({"type": "COMPLETE", "title": "All done", "outcome": "DONE"})

    assert isinstance(parsed, GraphSpec)
    assert parsed.nodes["n"].title == "All done"
    untitled = _parse({"type": "COMPLETE", "outcome": "DONE"})
    assert isinstance(untitled, GraphSpec)
    assert untitled.nodes["n"].title is None


def test_an_empty_or_overlong_title_is_a_structure_error() -> None:
    for title in ("", "x" * (TITLE_MAX + 1)):
        parsed = _parse({"type": "COMPLETE", "title": title, "outcome": "DONE"})
        assert isinstance(parsed, list)
        assert [d.code for d in parsed] == ["V001"]
