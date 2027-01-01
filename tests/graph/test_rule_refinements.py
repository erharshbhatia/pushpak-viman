"""Rule behaviour beyond the one-fixture-per-rule table (review findings, in-memory graphs)."""

import copy

from engine.graph.linter.context import ValidationEnv
from engine.graph.validation import validate_document

BASE: dict[str, object] = {
    "graph": {"id": "g", "version": 1, "kind": "ROOT", "title": "G"},
    "intents": [{"id": "GO", "description": "go", "examples": {"en": ["go"]}}],
    "context": {
        "lock": {"type": "engine.Counter", "source": "COMPUTED", "freshness": "NEAR"},
        "n": {"type": "int", "source": "COMPUTED"},
    },
    "entry": "read",
    "defaults": {"prompt_ttl": "24h", "on_prompt_expired": "done"},
    "nodes": {
        "read": {
            "type": "FETCH",
            "calls": {"lock": {"tool": "engine.counter.get", "save_as": "ctx.lock",
                               "input": {"namespace": "'n'", "subject": "'s'"}}},
            "edges": {"next": "ask", "error": "done"},
        },
        "ask": {"type": "CONFIRM", "prompt": "ask", "edges": {"yes": "route", "no": "done"}},
        "route": {"type": "BRANCH", "edges": {"next": [{"when": "true", "to": "done"}, {"to": "done"}]}},
        "done": {"type": "COMPLETE", "outcome": "DONE"},
    },
    "responses": {"ask": {"mode": "TEMPLATE", "text": {"en": {"default": "Hi"}}}},
}  # fmt: skip


def _graph(**nodes: object) -> dict[str, object]:
    data = copy.deepcopy(BASE)
    data["nodes"].update(nodes)  # type: ignore[attr-defined]
    return data


def _codes(env: ValidationEnv, data: dict[str, object]) -> set[tuple[str, str]]:
    """Findings, less V031 (`BASE` declares slots only some cases use)."""
    diagnostics = validate_document(data, env).diagnostics
    return {(d.code, d.yaml_path) for d in diagnostics if d.code != "V031"}


def _route(when: str) -> dict[str, object]:
    return {"type": "BRANCH", "edges": {"next": [{"when": when, "to": "done"}, {"to": "done"}]}}


def test_is_fresh_guard_satisfies_v010_but_has_guard_does_not(env: ValidationEnv) -> None:
    fresh = _codes(env, _graph(route=_route("is_fresh(ctx.lock) && ctx.lock.count >= 3")))
    present = _codes(env, _graph(route=_route("has(ctx.lock) && ctx.lock.count >= 3")))

    assert fresh == set()
    assert ("V010", "nodes.route.edges.next[0].when") in present


def test_v009_rejects_an_act_reached_through_a_confirm_no_edge(env: ValidationEnv) -> None:
    act = {
        "type": "ACT", "tool": "engine.counter.reset", "idempotency_key": "'k'",
        "input": {"namespace": "'n'", "subject": "'s'"}, "requires_confirmation": True,
        "save_as": "ctx.lock", "edges": {"confirmed": "done", "failed": "done", "unknown": "done"},
    }  # fmt: skip
    via_no = _graph(ask={"type": "CONFIRM", "prompt": "ask", "edges": {"yes": "done", "no": "reset"}},
                    reset=act)  # fmt: skip
    via_yes = _graph(ask={"type": "CONFIRM", "prompt": "ask", "edges": {"yes": "reset", "no": "done"}},
                     reset=act)  # fmt: skip

    assert ("V009", "nodes.reset.requires_confirmation") in _codes(env, via_no)
    assert not any(code == "V009" for code, _ in _codes(env, via_yes))


def test_turn_is_not_allowed_on_a_switch_branch(env: ValidationEnv) -> None:
    route = {
        "type": "BRANCH",
        "switch": "ctx.lock.count",
        "edges": {"default": "done", "turn": "done"},
    }

    assert ("V016", "nodes.route.edges.turn") in _codes(env, _graph(route=route))


def test_v015_counter_check_needs_a_counter_written_in_the_cycle(env: ValidationEnv) -> None:
    looping = {"type": "BRANCH", "edges": {"next": [{"when": "ctx.lock.count > 1", "to": "done"},
                                                     {"to": "route"}]}}  # fmt: skip
    counted = {"type": "BRANCH", "edges": {"next": [{"when": "ctx.n > 3", "to": "done"},
                                                     {"to": "bump"}]}}  # fmt: skip
    bump = {"type": "SET", "set": {"ctx.n": "ctx.n + 1"}, "edges": {"next": "route"}}
    start = {"type": "SET", "set": {"ctx.n": 0}, "edges": {"next": "route"}}

    unbounded = _codes(env, _graph(route=looping))
    bounded = _codes(env, {**_graph(route=counted, bump=bump, start=start), "entry": "start"})

    assert ("V015", "nodes.route") in unbounded
    assert not any(code == "V015" for code, _ in bounded)


def test_union_errors_report_the_yaml_path_once(env: ValidationEnv) -> None:
    data = _graph(ask={"type": "CONFIRM", "prompt": "ask", "edges": {"yes": 5, "no": "done"}})
    data["params"] = {"x": [1, 2]}

    report = validate_document(data, env)
    paths = [d.yaml_path for d in report.diagnostics]

    assert paths.count("nodes.ask.edges.yes") == 1
    assert paths.count("params.x") == 1
    assert all("str" not in p.split(".") and "list[" not in p for p in paths)
