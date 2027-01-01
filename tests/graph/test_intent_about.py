"""`intents[].about`: optional, additive, counted in the checksum, left
out of stored documents when absent (the stored graphs keep their checksums, see
`test_menu_label.py`), carried by the catalog, and checked by V043: a short line of customer
words with no ids."""

import shutil
from pathlib import Path

import pytest

from engine.graph.linter.v043_intent_about import MAX_ABOUT_CHARS, about_problem
from engine.graph.positions import SourceMap
from engine.graph.spec.graph import GraphSpec, parse_graph_spec
from engine.routing.catalog import IntentEntry, intent_entries
from engine.runtime.graphs import spec_checksum, spec_document, spec_fingerprint
from tests.conversation.harness import GRAPHS
from tests.graph_fixtures import load_registry


def _spec(**intent: object) -> GraphSpec:
    data = {
        "graph": {"id": "main", "version": 1, "kind": "ROOT", "title": "Report a fault"},
        "intents": [{"id": "FAULT", "description": "An instance is broken", **intent}],
        "entry": "done",
        "nodes": {"done": {"type": "COMPLETE", "outcome": "DONE"}},
    }
    spec = parse_graph_spec(data, SourceMap.empty())
    assert not isinstance(spec, list), spec
    return spec


def test_an_absent_about_is_left_out_of_the_stored_document() -> None:
    document = spec_document(_spec())
    intents = document["intents"]
    assert isinstance(intents, list)
    assert isinstance(intents[0], dict)
    assert "about" not in intents[0]


def test_an_about_round_trips_and_counts_in_the_checksum() -> None:
    plain = _spec()
    named = _spec(about="reporting a fault")
    assert named.intents is not None
    assert named.intents[0].about == "reporting a fault"
    document = spec_document(named)
    again = parse_graph_spec(document, SourceMap.empty())
    assert again == named
    assert spec_checksum(document) != spec_checksum(spec_document(plain))
    assert spec_fingerprint(named) != spec_fingerprint(plain)


def test_the_catalog_carries_the_about_phrase_with_its_spaces_folded(tmp_path: Path) -> None:
    def entry_of(directory: Path) -> IntentEntry:
        graph = next(g for g in load_registry(directory).active_roots() if g.id == "toy_explain")
        (entry,) = intent_entries(graph)
        return entry

    assert entry_of(GRAPHS).about is None
    target = tmp_path / "graphs"
    shutil.copytree(GRAPHS, target)
    path = target / "toy_explain" / "graph.yaml"
    text = path.read_text(encoding="utf-8")
    anchor = "    buttons: [menu.toy_explain]\n"
    assert anchor in text
    path.write_text(text.replace(anchor, f"{anchor}    about: '  getting it   explained '\n"))
    assert entry_of(target).about == "getting it explained"


IDS = ["main", "ask_reason", "RENEW_PLAN", "renew.done"]


@pytest.mark.parametrize(
    ("about", "problem"),
    [
        ("renewing your plan", None),
        ("registering for sign-in by e-mail", None),
        ("finding the main site", None),  # a plain-word id is an ordinary word
        ("", "is blank"),
        ("   ", "is blank"),
        ("renewing\nyour plan", "is more than one line"),
        ("x" * (MAX_ABOUT_CHARS + 1), f"has {MAX_ABOUT_CHARS + 1} characters"),
        ("renewing {plan}", "contains template braces"),
        ("paying via pay_online", "contains a word written like an id"),
        ("the renew.done step", "contains a word written like an id"),
        ("doing RENEW-PLAN now", None),
    ],
)
def test_v042_refuses_what_a_customer_must_not_see(about: str, problem: str | None) -> None:
    found = about_problem(about, [i for i in IDS if not i.isalpha()])
    if problem is None:
        assert found is None
    else:
        assert found is not None
        assert found.startswith(problem)


def test_v042_refuses_an_id_of_the_graph_named_in_plain_words() -> None:
    assert about_problem("help with ask-reason", ["ask-reason"]) == "names the id 'ask-reason'"
