"""Spec parsing (V001): unknown fields, node types, guarded edge lists, node-type rules."""

from typing import ClassVar, Literal, cast

import pytest

from engine.graph.diagnostics import Diagnostic
from engine.graph.positions import SourceMap
from engine.graph.spec.graph import GraphSpec, parse_graph_spec
from engine.graph.spec.nodes.base import NodeSpecBase
from engine.graph.spec.nodes.collect import CollectSpec
from engine.graph.spec.nodes.registry import node_spec_class, node_types, register_node_spec
from engine.runtime.graphs import spec_document

V0_NODE_TYPES = {
    "COLLECT", "CONFIRM", "CHOOSE", "INFORM", "RESPOND", "FETCH", "SET", "DECIDE", "BRANCH",
    "EXTRACT", "AGENT", "ACT", "WAIT_EVENT", "WAIT_TIMER", "HANDOFF", "SUBGRAPH", "COMPLETE",
    "FAIL",
}  # fmt: skip


def _graph(nodes: dict[str, object]) -> dict[str, object]:
    return {
        "graph": {"id": "g", "version": 1, "kind": "ROOT", "title": "G"},
        "entry": next(iter(nodes)),
        "nodes": nodes,
    }


def _errors(data: dict[str, object]) -> list[tuple[str, str]]:
    parsed = parse_graph_spec(data, SourceMap.empty())
    assert isinstance(parsed, list), "expected diagnostics"
    return [(d.code, d.yaml_path) for d in parsed if isinstance(d, Diagnostic)]


def test_every_v0_node_type_is_registered() -> None:
    assert node_types() == V0_NODE_TYPES
    assert node_spec_class("COLLECT") is CollectSpec


def test_valid_nodes_parse_to_their_spec_classes() -> None:
    parsed = parse_graph_spec(
        _graph({"ask": {"type": "CONFIRM", "prompt": "p", "edges": {"yes": "d", "no": "d"}},
                "d": {"type": "COMPLETE", "outcome": "DONE"}}),
        SourceMap.empty(),
    )  # fmt: skip

    assert isinstance(parsed, GraphSpec)
    assert type(parsed.nodes["ask"]).__name__ == "ConfirmSpec"
    assert parsed.ref == "g@1"


def test_a_chat_status_is_kept_when_stated_and_left_out_of_the_stored_spec_when_not() -> None:
    parsed = parse_graph_spec(
        _graph({"shown": {"type": "COMPLETE", "outcome": "SHOWN", "chat_status": "RESOLVED"},
                "expired": {"type": "COMPLETE", "outcome": "EXPIRED"}}),
        SourceMap.empty(),
    )  # fmt: skip

    assert isinstance(parsed, GraphSpec)
    stored = cast(dict[str, dict[str, object]], spec_document(parsed)["nodes"])
    assert stored["shown"]["chat_status"] == "RESOLVED"
    assert "chat_status" not in stored["expired"]  # an engine without the field can read it


def test_unknown_field_missing_field_and_unknown_type_have_paths() -> None:
    errors = _errors(
        _graph({"ask": {"type": "CONFIRM", "promt": "p"}, "x": {"type": "LOOP"}, "y": {}})
    )

    assert ("V001", "nodes.ask.promt") in errors
    assert ("V001", "nodes.ask.prompt") in errors
    assert ("V001", "nodes.x") in errors
    assert ("V001", "nodes.y") in errors


def test_top_level_errors_have_paths() -> None:
    data = _graph({"d": {"type": "COMPLETE", "outcome": "DONE"}})
    data["graph"] = {"id": "Bad-Id", "version": 0, "kind": "ROOT", "title": "G"}
    data["extra"] = 1

    errors = _errors(data)

    assert ("V001", "graph.id") in errors
    assert ("V001", "graph.version") in errors
    assert ("V001", "extra") in errors


def test_workflow_prefetch_default_is_on_and_opt_out_round_trips() -> None:
    data = _graph({"d": {"type": "COMPLETE", "outcome": "DONE"}})
    data["defaults"] = {"prompt_ttl": "24h"}
    parsed = parse_graph_spec(data, SourceMap.empty())
    assert isinstance(parsed, GraphSpec)
    assert parsed.defaults is not None
    assert parsed.defaults.allow_prefetch_data is True
    assert "allow_prefetch_data" not in parsed.defaults.model_dump()

    data["defaults"] = {"prompt_ttl": "24h", "allow_prefetch_data": False}
    parsed = parse_graph_spec(data, SourceMap.empty())
    assert isinstance(parsed, GraphSpec)
    assert parsed.defaults is not None
    assert parsed.defaults.allow_prefetch_data is False
    assert parsed.defaults.model_dump()["allow_prefetch_data"] is False


@pytest.mark.parametrize(
    ("edges", "message"),
    [
        ({"next": [{"to": "a"}, {"to": "b"}]}, "needs a 'when' guard"),
        ({"next": [{"when": "true", "to": "a"}]}, "unguarded default"),
        ({"next": []}, "empty list"),
    ],
)
def test_guarded_edge_lists_must_end_with_one_default(
    edges: dict[str, object], message: str
) -> None:
    data = _graph({"b": {"type": "BRANCH", "edges": edges}})

    parsed = parse_graph_spec(data, SourceMap.empty())

    assert isinstance(parsed, list)
    assert any(message in d.message and d.yaml_path == "nodes.b.edges" for d in parsed)


def test_choose_needs_options_or_choices_but_not_both() -> None:
    neither = _errors(_graph({"c": {"type": "CHOOSE", "prompt": "p", "save_as": "ctx.x"}}))
    both = _errors(_graph({"c": {"type": "CHOOSE", "prompt": "p", "save_as": "ctx.x",
                                 "choices": ["A"], "options": "ctx.l", "option_id": "item.id",
                                 "option_label": "l"}}))  # fmt: skip

    assert neither == [("V001", "nodes.c")]
    assert both == [("V001", "nodes.c")]


def test_choose_option_description_goes_with_options_only() -> None:
    with_choices = _errors(_graph({"c": {"type": "CHOOSE", "prompt": "p", "save_as": "ctx.x",
                                         "choices": ["A"], "option_description": "d"}}))  # fmt: skip

    assert with_choices == [("V001", "nodes.c")]


def test_choose_without_answers_is_reported_with_its_field_errors_in_one_pass() -> None:
    # The missing answers used to appear only once the prompt was fixed.
    parsed = parse_graph_spec(
        _graph({"c": {"type": "CHOOSE", "save_as": "ctx.x"}}), SourceMap.empty()
    )

    assert isinstance(parsed, list)
    found = {(d.yaml_path, d.message) for d in parsed}
    assert ("nodes.c.prompt", "missing required field 'prompt'") in found
    assert (
        "nodes.c",
        "CHOOSE needs 'options', 'option_id' and 'option_label', or 'choices'",
    ) in found


def test_a_choose_with_answers_and_a_field_error_reports_only_the_field() -> None:
    errors = _errors(_graph({"c": {"type": "CHOOSE", "save_as": "ctx.x", "choices": ["A"]}}))

    assert errors == [("V001", "nodes.c.prompt")]


def test_context_freshness_must_be_a_class_or_duration() -> None:
    data = _graph({"d": {"type": "COMPLETE", "outcome": "DONE"}})
    data["context"] = {"x": {"type": "int", "source": "COMPUTED", "freshness": "SOMETIMES"}}

    assert ("V001", "context.x.freshness") in _errors(data)


def test_a_node_type_cannot_be_registered_twice() -> None:
    class Duplicate(NodeSpecBase):
        NODE_TYPE: ClassVar[str] = "COLLECT"
        type: Literal["COLLECT"]

    with pytest.raises(ValueError, match="already registered"):
        register_node_spec(Duplicate)


def test_on_human_request_is_left_out_of_the_dump_when_absent() -> None:
    # Stored graphs keep their checksums; the field appears only when declared.
    from engine.graph.spec.manifest import DefaultsSpec

    assert "on_human_request" not in DefaultsSpec(on_prompt_expired="done").model_dump()
    declared = DefaultsSpec(on_prompt_expired="done", on_human_request="agent")
    assert declared.model_dump()["on_human_request"] == "agent"
