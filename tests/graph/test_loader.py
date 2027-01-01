"""Loader: YAML 1.2 (so `yes`/`no` stay strings), JSON, `$include`, positions, V001 errors."""

import json
from pathlib import Path

from engine.graph.diagnostics import Diagnostic
from engine.graph.loader import LoadedDocument, load_graph_dir
from engine.graph.positions import format_yaml_path


def _write(directory: Path, name: str, text: str) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    (directory / name).write_text(text)


def _loaded(result: LoadedDocument | list[Diagnostic]) -> LoadedDocument:
    assert isinstance(result, LoadedDocument), result
    return result


def test_yes_and_no_edge_labels_stay_strings(tmp_path: Path) -> None:
    _write(tmp_path, "graph.yaml", "nodes:\n  ask:\n    edges: {yes: a, no: b, on: c}\n")

    document = _loaded(load_graph_dir(tmp_path))

    assert document.data == {"nodes": {"ask": {"edges": {"yes": "a", "no": "b", "on": "c"}}}}


def test_positions_are_recorded_per_key_and_item(tmp_path: Path) -> None:
    _write(
        tmp_path,
        "graph.yaml",
        "graph:\n  id: x\nnodes:\n  a:\n    edges:\n      next:\n        - {when: w, to: b}\n",
    )

    source = _loaded(load_graph_dir(tmp_path)).source

    location = source.locate(("nodes", "a", "edges", "next", 0, "when"))
    assert location is not None
    assert (location.line, location.column) == (7, 12)
    assert source.locate(("nodes", "a", "missing")) == source.locate(("nodes", "a"))


def test_json_graph_is_accepted_with_positions(tmp_path: Path) -> None:
    data = {"graph": {"id": "x", "version": 1}, "nodes": {"a": {"type": "COMPLETE"}}}
    _write(tmp_path, "graph.json", json.dumps(data, indent=2))

    document = _loaded(load_graph_dir(tmp_path))

    assert document.data == data
    location = document.source.locate(("nodes", "a", "type"))
    assert location is not None
    assert location.line == 8


def test_include_merges_sections_and_tracks_their_file(tmp_path: Path) -> None:
    _write(tmp_path, "graph.yaml", "graph: {id: x}\n$include: [responses.yaml]\n")
    _write(tmp_path, "responses.yaml", "responses:\n  hi: {mode: TEMPLATE}\n")

    document = _loaded(load_graph_dir(tmp_path))

    assert document.data == {"graph": {"id": "x"}, "responses": {"hi": {"mode": "TEMPLATE"}}}
    location = document.source.locate(("responses", "hi"))
    assert location is not None
    assert location.file.endswith("responses.yaml")
    assert location.line == 2


def test_include_inside_a_section_replaces_it(tmp_path: Path) -> None:
    _write(tmp_path, "graph.yaml", "responses:\n  $include: responses.yaml\n")
    _write(tmp_path, "responses.yaml", "hi: {mode: TEMPLATE}\n")

    document = _loaded(load_graph_dir(tmp_path))

    assert document.data == {"responses": {"hi": {"mode": "TEMPLATE"}}}


def test_key_defined_twice_through_include_is_an_error(tmp_path: Path) -> None:
    _write(tmp_path, "graph.yaml", "responses: {}\n$include: more.yaml\n")
    _write(tmp_path, "more.yaml", "responses: {}\n")

    result = load_graph_dir(tmp_path)
    assert isinstance(result, list)
    (diagnostic,) = result

    assert diagnostic.code == "V001"
    assert "defined twice" in diagnostic.message


def test_include_cycle_and_escape_are_errors(tmp_path: Path) -> None:
    _write(tmp_path / "a", "graph.yaml", "$include: other.yaml\n")
    _write(tmp_path / "a", "other.yaml", "$include: graph.yaml\n")
    _write(tmp_path / "b", "graph.yaml", "$include: ../outside.yaml\n")
    _write(tmp_path, "outside.yaml", "x: 1\n")

    cycle = load_graph_dir(tmp_path / "a")
    escape = load_graph_dir(tmp_path / "b")

    assert isinstance(cycle, list)
    assert "cycle" in cycle[0].message
    assert isinstance(escape, list)
    assert "leaves the graph directory" in escape[0].message


def test_yaml_syntax_error_reports_line_and_column(tmp_path: Path) -> None:
    _write(tmp_path, "graph.yaml", "graph:\n  id: [x\n")

    result = load_graph_dir(tmp_path)
    assert isinstance(result, list)
    (diagnostic,) = result

    assert (diagnostic.code, diagnostic.line) == ("V001", 3)


def test_duplicate_yaml_keys_and_two_graph_files_are_errors(tmp_path: Path) -> None:
    _write(tmp_path / "dup", "graph.yaml", "a: 1\na: 2\n")
    _write(tmp_path / "two", "graph.yaml", "a: 1\n")
    _write(tmp_path / "two", "graph.json", "{}")

    duplicate = load_graph_dir(tmp_path / "dup")
    two = load_graph_dir(tmp_path / "two")

    assert isinstance(duplicate, list)
    assert duplicate[0].line == 2
    assert isinstance(two, list)
    assert "more than one graph file" in two[0].message


def test_missing_graph_file_and_non_mapping_top_level(tmp_path: Path) -> None:
    _write(tmp_path / "list", "graph.yaml", "- a\n")

    missing = load_graph_dir(tmp_path / "empty")
    not_mapping = load_graph_dir(tmp_path / "list")

    assert isinstance(missing, list)
    assert isinstance(not_mapping, list)
    assert "mapping" in not_mapping[0].message


def test_yaml_path_formatting() -> None:
    assert (
        format_yaml_path(("nodes", "a", "edges", "next", 0, "when")) == "nodes.a.edges.next[0].when"
    )
    assert format_yaml_path(()) == "<root>"
