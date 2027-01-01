"""Read a graph directory: `graph.yaml` or `graph.json` → plain data + source positions.

Files are parsed as YAML 1.2 (`ruamel.yaml`), so `yes:` / `no:` edge labels stay strings;
JSON is a subset and goes through the same parser. A mapping may pull in other files with
`$include: file.yaml` (or a list of files): their top-level mappings are merged into it
before validation, and a key defined twice is an error (graph-format §1).
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap, CommentedSeq
from ruamel.yaml.error import MarkedYAMLError, YAMLError

from engine.graph.diagnostics import Diagnostic, Severity
from engine.graph.positions import Location, SourceMap, YamlPath, format_yaml_path

GRAPH_FILES = ("graph.yaml", "graph.yml", "graph.json")
INCLUDE_KEY = "$include"
STRUCTURE = "V001"

type Document = dict[str, object]


@dataclass(frozen=True, slots=True)
class LoadedDocument:
    """A graph file's data (plain dicts, lists, scalars) and where each part came from."""

    path: Path
    data: Document
    source: SourceMap


class _LoadError(Exception):
    def __init__(self, diagnostic: Diagnostic) -> None:
        super().__init__(diagnostic.message)
        self.diagnostic = diagnostic


def find_graph_file(directory: Path) -> Path | None:
    for name in GRAPH_FILES:
        candidate = directory / name
        if candidate.is_file():
            return candidate
    return None


def is_graph_dir(directory: Path) -> bool:
    return directory.is_dir() and find_graph_file(directory) is not None


def load_graph_dir(directory: Path) -> LoadedDocument | list[Diagnostic]:
    """Load the graph file in `directory`; diagnostics (V001) if it is missing or unreadable."""
    present = [directory / name for name in GRAPH_FILES if (directory / name).is_file()]
    if not present:
        return [_error(f"no graph.yaml or graph.json in {directory}", str(directory))]
    if len(present) > 1:
        names = ", ".join(p.name for p in present)
        return [_error(f"more than one graph file ({names}); keep one", str(present[0]))]
    return load_graph_file(present[0])


def load_graph_file(path: Path) -> LoadedDocument | list[Diagnostic]:
    positions: dict[YamlPath, Location] = {}
    try:
        data = _load_file(path, (), positions, stack=())
    except _LoadError as error:
        return [error.diagnostic]
    if not isinstance(data, dict):
        return [_error("a graph file must contain a mapping at the top level", str(path), line=1)]
    return LoadedDocument(path=path, data=data, source=SourceMap(positions, str(path)))


def _load_file(
    path: Path, at: YamlPath, positions: dict[YamlPath, Location], *, stack: tuple[Path, ...]
) -> object:
    resolved = path.resolve()
    if resolved in stack:
        chain = " → ".join(p.name for p in (*stack, resolved))
        raise _LoadError(_error(f"$include cycle: {chain}", str(path)))
    try:
        raw = YAML(typ="rt").load(path.read_text(encoding="utf-8"))
    except OSError as error:
        raise _LoadError(_error(f"cannot read {path}: {error.strerror}", str(path))) from error
    except MarkedYAMLError as error:
        mark = error.problem_mark
        line = mark.line + 1 if mark is not None else None
        column = mark.column + 1 if mark is not None else None
        problem = error.problem or "invalid YAML"
        raise _LoadError(_error(problem, str(path), line=line, column=column)) from error
    except YAMLError as error:
        raise _LoadError(_error(f"invalid YAML: {error}", str(path))) from error
    return _convert(raw, at, positions, file=path, stack=(*stack, resolved))


def _convert(
    node: object,
    at: YamlPath,
    positions: dict[YamlPath, Location],
    *,
    file: Path,
    stack: tuple[Path, ...],
) -> object:
    if isinstance(node, CommentedMap):
        return _convert_map(node, at, positions, file=file, stack=stack)
    if isinstance(node, CommentedSeq):
        items: list[object] = []
        for index, item in enumerate(node):
            line, column = node.lc.item(index)
            positions[(*at, index)] = Location(str(file), line + 1, column + 1)
            items.append(_convert(item, (*at, index), positions, file=file, stack=stack))
        return items
    if isinstance(node, bool) or node is None:
        return node
    if isinstance(node, int):
        return int(node)
    if isinstance(node, float):
        return float(node)
    if isinstance(node, date):
        return node.isoformat()
    return str(node)


def _convert_map(
    node: CommentedMap,
    at: YamlPath,
    positions: dict[YamlPath, Location],
    *,
    file: Path,
    stack: tuple[Path, ...],
) -> dict[str, object]:
    result: dict[str, object] = {}
    for key in node:
        if key == INCLUDE_KEY:
            continue
        line, column = node.lc.key(key)
        positions[(*at, str(key))] = Location(str(file), line + 1, column + 1)
        result[str(key)] = _convert(node[key], (*at, str(key)), positions, file=file, stack=stack)
    if INCLUDE_KEY in node:
        _merge_includes(node, result, at, positions, file=file, stack=stack)
    return result


def _merge_includes(
    node: CommentedMap,
    into: dict[str, object],
    at: YamlPath,
    positions: dict[YamlPath, Location],
    *,
    file: Path,
    stack: tuple[Path, ...],
) -> None:
    line, column = node.lc.key(INCLUDE_KEY)
    here = (str(file), line + 1, column + 1)
    targets = node[INCLUDE_KEY]
    if not isinstance(targets, str | CommentedSeq):
        raise _LoadError(_error("$include takes a file name or a list of names", *here))
    names = [targets] if isinstance(targets, str) else list(targets)
    for name in names:
        if not isinstance(name, str):
            raise _LoadError(_error("$include takes a file name or a list of names", *here))
        included_path = (file.parent / name).resolve()
        if not included_path.is_relative_to(stack[0].parent):
            raise _LoadError(_error(f"$include {name!r} leaves the graph directory", *here))
        included = _load_file(included_path, at, positions, stack=stack)
        if not isinstance(included, Mapping):
            raise _LoadError(_error(f"$include {name!r} must contain a mapping", *here))
        for key, value in included.items():
            if key in into:
                where = format_yaml_path((*at, str(key)))
                raise _LoadError(_error(f"{where} is defined twice ($include {name!r})", *here))
            into[str(key)] = value


def _error(
    message: str, file: str, line: int | None = None, column: int | None = None
) -> Diagnostic:
    return Diagnostic(
        code=STRUCTURE,
        severity=Severity.ERROR,
        message=message,
        yaml_path="<root>",
        file=file,
        line=line,
        column=column,
    )
