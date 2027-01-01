"""`accepts` / `offers` on root graphs and V039 (graph-format §2.7)."""

import copy
import shutil
from pathlib import Path
from typing import Any

import pytest

from engine.bootstrap import build_graph_validation_env
from engine.graph.extensions import GraphExtensions
from engine.graph.linter.context import ValidationEnv
from engine.graph.positions import SourceMap
from engine.graph.spec.graph import GraphSpec, parse_graph_spec
from engine.graph.validation import validate_document, validate_path
from engine.graph.vocabulary import VocabularyEntry
from engine.runtime.graphs import spec_checksum, spec_document, spec_fingerprint
from tests.runtime.harness import CARRIED
from tests.runtime.vocabulary import install_test_vocabulary

ENTRIES = (
    VocabularyEntry(name="customer_ref", type="string", description="the account"),
    VocabularyEntry(name="period", type="enum[CURRENT, PREVIOUS]", description="which one"),
    VocabularyEntry(name="contact_ref", type="string", description="another reference"),
)
BASE: dict[str, Any] = {
    "graph": {"id": "g", "version": 1, "kind": "ROOT", "title": "G"},
    "intents": [{"id": "GO", "description": "go", "examples": {"en": ["go"]}}],
    "context": {
        "customer_ref": {"type": "string", "source": "CUSTOMER", "freshness": "1h"},
        "which": {"type": "enum[CURRENT, PREVIOUS]", "source": "CUSTOMER"},
        "live": {"type": "string", "source": "ENTERPRISE", "freshness": "REALTIME"},
        "count": {"type": "int", "source": "COMPUTED"},
    },
    "entry": "done",
    "nodes": {"done": {"type": "COMPLETE", "outcome": "DONE"}},
}


def _hook(extensions: GraphExtensions) -> None:
    for entry in ENTRIES:
        extensions.vocabulary.register(entry)


@pytest.fixture
def vocab_env() -> ValidationEnv:
    return build_graph_validation_env(extension_hooks=[_hook])


def _graph(**sections: Any) -> dict[str, Any]:
    data = copy.deepcopy(BASE)
    data.update(sections)
    return data


def _v039(env: ValidationEnv, data: dict[str, Any]) -> list[tuple[str, str]]:
    report = validate_document(data, env)
    return [(d.yaml_path, d.message) for d in report.diagnostics if d.code == "V039"]


def _spec(data: dict[str, Any]) -> GraphSpec:
    spec = parse_graph_spec(data, SourceMap.empty())
    assert isinstance(spec, GraphSpec), spec
    return spec


def test_declarations_parse_round_trip_and_count_in_the_checksum() -> None:
    plain = _spec(_graph())
    declared = _spec(
        _graph(
            accepts={"customer_ref": {}, "period": {"into": "ctx.which"}},
            offers={"customer_ref": {"value": "ctx.customer_ref"}},
        )
    )

    assert declared.accepted_slots() == {"customer_ref": "customer_ref", "period": "which"}
    document = spec_document(declared)
    assert document["accepts"] == {"customer_ref": {}, "period": {"into": "ctx.which"}}
    assert _spec(document) == declared
    assert spec_checksum(document) != spec_checksum(spec_document(plain))
    assert spec_fingerprint(declared) != spec_fingerprint(plain)


def test_a_graph_without_declarations_is_stored_without_the_sections() -> None:
    document = spec_document(_spec(_graph()))

    assert "accepts" not in document
    assert "offers" not in document


def test_valid_declarations_have_no_finding(vocab_env: ValidationEnv) -> None:
    data = _graph(
        accepts={"customer_ref": {}, "period": {"into": "ctx.which"}},
        offers={"customer_ref": {"value": "ctx.customer_ref"}},
    )

    assert _v039(vocab_env, data) == []


@pytest.mark.parametrize(
    ("sections", "path", "said"),
    [
        ({"accepts": {"unknown_name": {}}}, "accepts.unknown_name", "not a vocabulary entry"),
        ({"accepts": {"period": {}}}, "accepts.period", "does not declare"),
        ({"accepts": {"period": {"into": "ctx.count"}}}, "accepts.period.into", "same"),
        ({"accepts": {"customer_ref": {"into": "ctx.live"}}}, "accepts.customer_ref.into", "REALTIME"),
        ({"accepts": {"customer_ref": {"into": "ctx.customer_ref.x"}}}, "accepts.customer_ref.into", "plain"),
        ({"offers": {"period": {"value": "ctx.count"}}}, "offers.period.value", "same"),
        ({"offers": {"nope": {"value": "ctx.count"}}}, "offers.nope.value", "not a vocabulary entry"),
    ],
)  # fmt: skip
def test_v039_errors(
    vocab_env: ValidationEnv, sections: dict[str, Any], path: str, said: str
) -> None:
    found = _v039(vocab_env, _graph(**sections))

    assert [p for p, _ in found] == [path]
    assert said in found[0][1]


def test_two_names_landing_in_one_slot_is_an_error(vocab_env: ValidationEnv) -> None:
    data = _graph(accepts={"customer_ref": {}, "contact_ref": {"into": "ctx.customer_ref"}})

    found = _v039(vocab_env, data)

    assert [p for p, _ in found] == ["accepts.contact_ref.into"]
    assert "both land in slot 'customer_ref'" in found[0][1]


def test_only_root_graphs_declare_accepts_or_offers(vocab_env: ValidationEnv) -> None:
    data = _graph(
        accepts={"customer_ref": {}},
        offers={"customer_ref": {"value": "ctx.customer_ref"}},
        interface={"outcomes": ["DONE"]},
    )
    data["graph"]["kind"] = "SUBGRAPH"
    del data["intents"]

    assert [p for p, _ in _v039(vocab_env, data)] == ["accepts", "offers"]


def test_v039_is_an_error_that_blocks(vocab_env: ValidationEnv) -> None:
    report = validate_document(_graph(accepts={"nope": {}}), vocab_env)

    assert any(d.code == "V039" and d.is_error for d in report.diagnostics)


WHEN_KNOWN_NODES: dict[str, Any] = {
    "ask": {
        "type": "COLLECT",
        "prompt": "ask",
        "slot": {"name": "customer_ref", "type": "string"},
        "max_attempts": 2,
        "save_as": "ctx.customer_ref",
        "edges": {"next": "done", "exhausted": "done"},
    },
    "done": {"type": "COMPLETE", "outcome": "DONE"},
}


def _question(when_known: dict[str, Any], **node: Any) -> dict[str, Any]:
    data = _graph(entry="ask", nodes=copy.deepcopy(WHEN_KNOWN_NODES))
    data["nodes"]["ask"].update(when_known=when_known, **node)
    data["defaults"] = {"prompt_ttl": "1h", "on_prompt_expired": "done"}
    data["responses"] = {
        "ask": {"mode": "TEMPLATE", "text": {"en": {"default": "Which?"}}},
        "keep": {"mode": "TEMPLATE", "text": {"en": {"default": "Keep it?"}}},
    }
    return data


def _v040(env: ValidationEnv, data: dict[str, Any]) -> list[str]:
    return [d.yaml_path for d in validate_document(data, env).diagnostics if d.code == "V040"]


def test_when_known_is_left_out_of_the_stored_node_when_unset() -> None:
    declared: Any = spec_document(_spec(_question({"mode": "skip"})))
    unset: Any = spec_document(_spec(_graph(entry="ask", nodes=copy.deepcopy(WHEN_KNOWN_NODES))))

    assert declared["nodes"]["ask"]["when_known"] == {"mode": "skip"}
    assert "when_known" not in unset["nodes"]["ask"]


@pytest.mark.parametrize(
    ("when_known", "path"),
    [
        ({"mode": "skip"}, None),
        ({"mode": "confirm", "confirm_prompt": "keep"}, None),
        ({"mode": "skip", "from": "ctx.which"}, "nodes.ask.when_known.from"),
        ({"mode": "skip", "from": "ctx.nothing"}, "nodes.ask.when_known.from"),
        ({"mode": "skip", "from": "input.ref"}, "nodes.ask.when_known.from"),
        ({"mode": "confirm"}, "nodes.ask.when_known"),
        ({"mode": "skip", "confirm_prompt": "keep"}, "nodes.ask.when_known.confirm_prompt"),
    ],
)
def test_v040(env: ValidationEnv, when_known: dict[str, Any], path: str | None) -> None:
    found = _v040(env, _question(when_known))

    assert found == ([] if path is None else [path])


@pytest.mark.parametrize(
    ("source", "path"),
    [
        ("ctx.customer_ref", None),
        ("ctx.which", None),
        ("ctx.count", None),
        ("ctx.rows", "nodes.ask.when_known.from"),
    ],
)
def test_v040_choose_from_data_takes_an_option_id(
    env: ValidationEnv, source: str, path: str | None
) -> None:
    """Options from data are records; a vocabulary value (never a record) names one by id."""
    data = _question({"mode": "skip", "from": source})
    data["context"]["rows"] = {"type": "list<map<string, string>>", "source": "COMPUTED"}
    data["context"]["picked"] = {"type": "map<string, string>", "source": "CUSTOMER"}
    data["nodes"]["ask"] = {
        "type": "CHOOSE",
        "prompt": "ask",
        "options": "ctx.rows",
        "option_id": "item.id",
        "option_label": "ask",
        "save_as": "ctx.picked",
        "when_known": {"mode": "skip", "from": source},
        "edges": {"next": "done"},
    }

    assert _v040(env, data) == ([] if path is None else [path])


def test_when_known_is_an_unknown_field_on_other_question_types(env: ValidationEnv) -> None:
    data = _question({"mode": "skip"})
    data["nodes"]["ask"] = {
        "type": "CONFIRM",
        "prompt": "ask",
        "when_known": {"mode": "skip"},
        "edges": {"yes": "done", "no": "done"},
    }

    codes = {(d.code, d.yaml_path) for d in validate_document(data, env).diagnostics}

    assert ("V001", "nodes.ask.when_known") in codes


def test_v006_lets_a_subgraph_input_pass_an_accepted_slot_by_plain_path(tmp_path: Path) -> None:
    """A start input may be absent; the SUBGRAPH executor passes a plain path's fact only when
    present, so passing an accepted slot is not a read before write (step 6)."""
    env = build_graph_validation_env(extension_hooks=[install_test_vocabulary])
    source = CARRIED / "carried_sub" / "graph.yaml"
    for name, text in (
        ("accepted", source.read_text()),
        ("plain", source.read_text().replace("accepts:\n  customer_ref: {}\n", "")),
    ):
        (tmp_path / name / "carried_sub").mkdir(parents=True)
        (tmp_path / name / "carried_sub" / "graph.yaml").write_text(text)
        shutil.copytree(CARRIED / "ask_ref", tmp_path / name / "ask_ref")

    accepted = [d.code for r in validate_path(tmp_path / "accepted", env) for d in r.errors]
    plain = [d.yaml_path for r in validate_path(tmp_path / "plain", env) for d in r.errors]

    assert accepted == []
    assert plain == ["nodes.call.input.ref"]


def test_v006_still_reports_an_accepted_slot_passed_into_a_required_input(
    tmp_path: Path,
) -> None:
    """A required subgraph input needs the slot written first; only an optional one may be
    left out when the start input is absent."""
    env = build_graph_validation_env(extension_hooks=[install_test_vocabulary])
    shutil.copytree(CARRIED / "carried_sub", tmp_path / "carried_sub")
    shutil.copytree(CARRIED / "ask_ref", tmp_path / "ask_ref")
    sub = tmp_path / "ask_ref" / "graph.yaml"
    sub.write_text(sub.read_text().replace("required: false", "required: true"))

    errors = [(d.code, d.yaml_path) for r in validate_path(tmp_path, env) for d in r.errors]

    assert ("V006", "nodes.call.input.ref") in errors
