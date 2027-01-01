"""Read a graph's `tests.yaml` into a `TestSuite`, with `file:line:col` errors.

Parsing reuses the graph loader (YAML 1.2 via ruamel, so `button: yes` stays a string, and a
position for every key and list item). Validation errors from the models are mapped back to
the YAML position of the offending entry.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from pydantic import ValidationError

from engine.graph.diagnostics import Diagnostic
from engine.graph.loader import load_graph_file
from engine.graph.positions import Location, SourceMap, YamlPath, format_yaml_path
from simulator.spec import TestSuite

TESTS_FILES = ("tests.yaml", "tests.yml")


@dataclass(frozen=True, slots=True, kw_only=True)
class SpecError:
    """One problem in a `tests.yaml`: where it is and what is wrong."""

    file: str
    yaml_path: str
    message: str
    line: int | None = None
    column: int | None = None

    def render(self) -> str:
        where = self.file
        if self.line is not None:
            where += f":{self.line}"
            if self.column is not None:
                where += f":{self.column}"
        return f"{where}: {self.yaml_path}: {self.message}"


@dataclass(frozen=True, slots=True)
class LoadedSuite:
    """A validated `tests.yaml` and the source positions of its scenarios and entries."""

    path: Path
    suite: TestSuite
    source: SourceMap

    def scenario_location(self, scenario_index: int) -> Location | None:
        return self.source.locate(("scenarios", scenario_index))

    def entry_location(self, scenario_index: int, entry_index: int) -> Location | None:
        return self.source.locate(("scenarios", scenario_index, "script", entry_index))

    def assert_location(self, scenario_index: int) -> Location | None:
        return self.source.locate(("scenarios", scenario_index, "assert"))


def find_tests_file(graph_dir: Path) -> Path | None:
    return next((graph_dir / n for n in TESTS_FILES if (graph_dir / n).is_file()), None)


def load_tests_file(path: Path) -> LoadedSuite | list[SpecError]:
    """Load and validate one `tests.yaml`; a list of errors (never raises) if it is invalid."""
    if not path.is_file():
        return [SpecError(file=str(path), yaml_path="<root>", message="file not found")]
    document = load_graph_file(path)
    if isinstance(document, list):
        return [_from_diagnostic(d) for d in document]
    try:
        suite = TestSuite.model_validate(document.data)
    except ValidationError as error:
        return _from_validation(error, document.data, document.source, str(path))
    return LoadedSuite(path=path, suite=suite, source=document.source)


def parse_scenarios(scenarios: Sequence[object], *, file: str) -> TestSuite | list[SpecError]:
    """Validate a `scenarios` list that is data, not a file (a draft's stored scenarios):
    the same rules as `tests.yaml`, errors named by YAML path under `scenarios`."""
    data = {"scenarios": list(scenarios)}
    try:
        return TestSuite.model_validate(data)
    except ValidationError as error:
        return _from_validation(error, data, SourceMap.empty(file), file)


def _from_diagnostic(diagnostic: Diagnostic) -> SpecError:
    return SpecError(
        file=diagnostic.file or "<tests.yaml>",
        yaml_path=diagnostic.yaml_path,
        message=diagnostic.message,
        line=diagnostic.line,
        column=diagnostic.column,
    )


def _from_validation(
    error: ValidationError, data: object, source: SourceMap, file: str
) -> list[SpecError]:
    errors: list[SpecError] = []
    for detail in error.errors(include_url=False):
        path = yaml_path_of(detail["loc"], data, missing=detail["type"] == "missing")
        location = source.locate(path)
        errors.append(
            SpecError(
                file=location.file if location else file,
                yaml_path=format_yaml_path(path),
                message=_message(detail["msg"], detail["type"]),
                line=location.line if location else None,
                column=location.column if location else None,
            )
        )
    return errors


def yaml_path_of(loc: tuple[str | int, ...], data: object, *, missing: bool = False) -> YamlPath:
    """Keep the parts of a Pydantic error location that exist in the YAML data.

    Pydantic inserts union tags and validator names (`script[2].user.user`); walking the real
    data drops them, so the path points at the entry the author wrote.
    """
    path: list[str | int] = []
    current = data
    for part in loc:
        child = _child(current, part)
        if child is not _ABSENT:
            current = child
            path.append(part)
    if missing and isinstance(loc[-1], str) and (not path or path[-1] != loc[-1]):
        # A missing required key has no position; name it under its parent.
        path.append(loc[-1])
    return tuple(path)


_ABSENT = object()


def _child(node: object, part: str | int) -> object:
    if isinstance(node, dict) and isinstance(part, str):
        return node.get(part, _ABSENT)
    if isinstance(node, list) and isinstance(part, int) and 0 <= part < len(node):
        return node[part]
    return _ABSENT


def _message(message: str, error_type: str) -> str:
    if error_type == "missing":
        return "required key is missing"
    if error_type == "extra_forbidden":
        return "unknown key (check the spelling against graph-format §12)"
    return message.removeprefix("Value error, ")
