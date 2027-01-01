"""Validation diagnostics: what went wrong, where (file, YAML path, line, column), and a hint."""

from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum

from engine.graph.positions import SourceMap, YamlPath, format_yaml_path


class Severity(StrEnum):
    ERROR = "error"
    WARNING = "warning"


@dataclass(frozen=True, slots=True, kw_only=True)
class Diagnostic:
    """One finding of the validator (graph-format §10)."""

    code: str
    severity: Severity
    message: str
    yaml_path: str
    file: str | None = None
    line: int | None = None
    column: int | None = None
    hint: str | None = None

    @property
    def is_error(self) -> bool:
        return self.severity is Severity.ERROR

    def render(self) -> str:
        """`file:line:col: yaml.path` then `  CODE severity: message` (graph-format §10)."""
        where = self.file or "<graph>"
        if self.line is not None:
            where += f":{self.line}"
            if self.column is not None:
                where += f":{self.column}"
        text = f"{where}: {self.yaml_path}\n  {self.code} {self.severity.value}: {self.message}"
        if self.hint:
            text += f"\n  hint: {self.hint}"
        return text


class DiagnosticFactory:
    """Builds diagnostics for one graph document, resolving positions from its source map."""

    def __init__(self, source: SourceMap) -> None:
        self._source = source

    def at(
        self,
        code: str,
        path: YamlPath,
        message: str,
        *,
        severity: Severity = Severity.ERROR,
        hint: str | None = None,
        column_offset: int | None = None,
    ) -> Diagnostic:
        location = self._source.locate(path)
        column = location.column if location else None
        if column is not None and column_offset is not None:
            column += column_offset
        return Diagnostic(
            code=code,
            severity=severity,
            message=message,
            yaml_path=format_yaml_path(path),
            file=location.file if location else self._source.default_file,
            line=location.line if location else None,
            column=column,
            hint=hint,
        )


def has_errors(diagnostics: Iterable[Diagnostic]) -> bool:
    return any(d.is_error for d in diagnostics)


def sort_diagnostics(diagnostics: Iterable[Diagnostic]) -> list[Diagnostic]:
    return sorted(diagnostics, key=lambda d: (d.file or "", d.line or 0, d.column or 0, d.code))
