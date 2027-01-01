"""YAML path ↔ source position map, so every diagnostic can name a file, line, and column."""

from collections.abc import Mapping
from dataclasses import dataclass, field

type PathPart = str | int
type YamlPath = tuple[PathPart, ...]


@dataclass(frozen=True, slots=True)
class Location:
    file: str
    line: int  # 1-based
    column: int  # 1-based


@dataclass(frozen=True, slots=True)
class SourceMap:
    """Positions of every mapping key and sequence item in a loaded graph document.

    For a mapping entry the position is the key's; for a list item, the item's. `locate`
    falls back to the nearest ancestor that has a position.
    """

    positions: Mapping[YamlPath, Location] = field(default_factory=dict)
    default_file: str | None = None

    def locate(self, path: YamlPath) -> Location | None:
        for end in range(len(path), -1, -1):
            location = self.positions.get(path[:end])
            if location is not None:
                return location
        return None

    @classmethod
    def empty(cls, default_file: str | None = None) -> "SourceMap":
        return cls(positions={}, default_file=default_file)


def format_yaml_path(path: YamlPath) -> str:
    """`("nodes", "route", "edges", "next", 0, "when")` → `nodes.route.edges.next[0].when`."""
    text = ""
    for part in path:
        if isinstance(part, int):
            text += f"[{part}]"
        else:
            text += f".{part}" if text else part
    return text or "<root>"
