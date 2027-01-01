"""`intents[].menu_label`: optional, additive, counted in the checksum; a graph without one is
stored and checksummed as if the field did not exist."""

from pathlib import Path

from engine.graph.loader import load_graph_dir
from engine.graph.positions import SourceMap
from engine.graph.spec.graph import GraphSpec, parse_graph_spec
from engine.runtime.graphs import spec_checksum, spec_document, spec_fingerprint
from tests.conftest import DEMO_GRAPHS

STORED = {
    "check_hardware": ("81d67bf03913e28e2afef00b6a4b58202f1147a3591c0d3c510971d7a07f6740", "c2caf662147cfd1897bdb2db6b5337148152e35f6bc042c39bd8e6fd79e070fc"),
    "check_job_settings": ("6821665e583c8c3774b2ff815bacaadac2be8f33f1f55c6c1a40fecf749b03f3", "f5f64647b52cae34511031ef62065f9645fad9734cec8655995ecd8718aef51c"),
    "collect_feedback": ("0b9a8bf970bf43a86d3b5625e82221c92ddf3e60bee04592ff8a5b13352c6905", "5d6e7b99db7f4c8424afd7ef4c2229003ab8598c3a10c2d96a8b81b203dc5777"),
    "emergency": ("5e8adcecb557ccbe5841cf326456c31d2befd6fcb5d8cb40027673490e899152", "ea7f4606bf6cf696565909535c8a34dc9c3752cfc0396d4274fe920863356ce8"),
    "handoff": ("d413da63941c1df9d21fc1cd1da1be37a7c38e57823ea9bfd4e98389bb479e5d", "67395d110e4148a6a53f96109de88c7cd9914e923ab04b5bd3a05bc268016d3b"),
    "identify_account": ("f6139827a14e1545001f89bae850960200c6504b4de90fb64e5319c840fb9c28", "0425c1ff66b9ed7483e8ea844d4c2c53db9c7b9067dd0cf501fcec024fd52620"),
    "investigate_slow_job": ("015d1aab974ebb0703777367cc51f40f206d7204e6e75402361aa59fa287e7a6", "0392a40e9b2dac11d9581c639353e9c3af77c6e2c0b536708789d8631667bb3e"),
    "open_ticket": ("b29eea57c4f1d11f4a97d3b4d576d7ae0f975c4028d0bcc269eea572b5a7c6f7", "c2c03aae22d8a3e5924026840c02a705050f6cdbf084a6fe53668435afb9819e"),
    "renew_reservation": ("2478cd1aa16fd6f3aec5dfb6efd725e70e061c1051c5cfbfe0f47620c5ad219d", "86430e564087dd8f04d46233825056f78d9cdf8ecfb05281aaf3e7d937cb8f4c"),
    "satisfaction_check": ("1af205af521a8046ab75b9cb171cb548ce038962195ae84862420f9209f4ccd1", "399c0343f55f0441e0d9178a168ca9b4f255fb91d4a21b0a1c1a4f6a8d975242"),
}  # fmt: skip
"""(stored-document checksum, fingerprint) of each demo graph. None declares a menu label, so
adding the field changed neither; a change here means every stored version would look edited."""


def _stored(directory: Path) -> GraphSpec:
    loaded = load_graph_dir(directory)
    assert not isinstance(loaded, list), loaded
    spec = parse_graph_spec(loaded.data, loaded.source)
    assert not isinstance(spec, list), spec
    return spec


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


def test_graphs_without_a_menu_label_are_stored_and_checksummed_as_before() -> None:
    found: dict[str, tuple[str, str]] = {}
    for directory in sorted(p for p in DEMO_GRAPHS.iterdir() if p.is_dir()):
        spec = _stored(directory)
        document = spec_document(spec)
        intents = document.get("intents") or []
        assert isinstance(intents, list)
        for intent in intents:
            assert isinstance(intent, dict)
            assert "menu_label" not in intent
        found[spec.graph.id] = (spec_checksum(document), spec_fingerprint(spec))
    assert found == STORED


def test_a_menu_label_round_trips_and_counts_in_the_checksum() -> None:
    plain = _spec(buttons=["menu.fault"])
    labelled = _spec(buttons=["menu.fault"], menu_label={"en": "Report a fault", "hi": "ख़राबी"})

    assert labelled.intents is not None
    assert labelled.intents[0].menu_label == {"en": "Report a fault", "hi": "ख़राबी"}
    document = spec_document(labelled)
    again = parse_graph_spec(document, SourceMap.empty())
    assert isinstance(again, GraphSpec)
    assert again == labelled
    assert spec_checksum(document) != spec_checksum(spec_document(plain))
    assert spec_fingerprint(labelled) != spec_fingerprint(plain)
