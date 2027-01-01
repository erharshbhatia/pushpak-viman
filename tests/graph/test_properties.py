"""Property: any graph the validator accepts compiles, and every edge target resolves."""

from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from engine.graph.linter.context import ValidationEnv
from engine.graph.validation import validate_document
from tests.graph.conftest import make_env

ENV: ValidationEnv = make_env()
NODE_IDS = [f"n{i}" for i in range(6)]
KINDS = ["CONFIRM", "SET", "BRANCH", "INFORM", "WAIT_TIMER"]


@st.composite
def graphs(draw: st.DrawFn) -> dict[str, object]:
    """Mostly-forward graphs (so a fair share is valid) with occasional back edges, dangling
    targets, and unguarded loops (so the rules have something to reject)."""
    count = draw(st.integers(min_value=1, max_value=len(NODE_IDS)))
    ids = NODE_IDS[:count]
    nodes: dict[str, object] = {}
    for index, node_id in enumerate(ids):
        chain = ids[index + 1] if index + 1 < count else "done"
        extra = st.sampled_from([*ids[index + 1 :], "done", "done", *ids[:index], "missing"])
        kind = "SET" if index == 0 else draw(st.sampled_from(KINDS))
        if kind == "CONFIRM":
            edges: dict[str, object] = {"yes": chain, "no": draw(extra)}
            nodes[node_id] = {"type": kind, "prompt": "ask", "edges": edges}
        elif kind == "SET":
            value = draw(st.integers(0, 3))
            nodes[node_id] = {"type": kind, "set": {"ctx.n": value}, "edges": {"next": chain}}
        elif kind == "BRANCH":
            guard = draw(st.sampled_from(["ctx.n >= 2", "ctx.n == 1", "true"]))
            branches = [{"when": guard, "to": draw(extra)}, {"to": chain}]
            nodes[node_id] = {"type": kind, "edges": {"next": branches}}
        elif kind == "INFORM":
            nodes[node_id] = {"type": kind, "message": "ask", "edges": {"next": chain}}
        else:
            edges = {"next": chain, "turn": draw(extra)}
            nodes[node_id] = {"type": kind, "duration": "5m", "edges": edges}
    nodes["done"] = {"type": "COMPLETE", "outcome": "DONE"}
    return {
        "graph": {"id": "prop", "version": 1, "kind": "ROOT", "title": "Property"},
        "intents": [{"id": "GO", "description": "go", "examples": {"en": ["go"]}}],
        "context": {"n": {"type": "int", "source": "COMPUTED"}},
        "entry": ids[0],
        "defaults": {"prompt_ttl": "24h", "on_prompt_expired": "done"},
        "nodes": nodes,
        "responses": {"ask": {"mode": "TEMPLATE", "text": {"en": {"default": "Hi"}}}},
    }


@settings(max_examples=150, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(graphs())
def test_accepted_graphs_compile_and_every_edge_target_resolves(data: dict[str, object]) -> None:
    report = validate_document(data, ENV)

    assert report.graph is not None  # well-formed input always parses and compiles
    if report.is_valid:
        graph = report.graph
        for node in graph.nodes.values():
            for edge in node.edges.values():
                assert edge.branches[-1].guard is None
                for target in edge.targets:
                    assert target in graph.nodes
        assert graph.entry in graph.nodes
    else:
        assert report.errors
