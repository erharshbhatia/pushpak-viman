"""Template syntax port (V011): check response templates without rendering them.

Rendering is the response composer's job; validation only needs the syntax, the
variables a template reads, and the filters it uses.
"""

from dataclasses import dataclass
from typing import Protocol

TEMPLATE_ROOTS = frozenset(
    {"ctx", "params", "input", "item", "conversation", "turn", "traversal", "now"}
)
DEFAULT_FILTERS = frozenset(
    {"inr", "date", "datetime", "mask", "upper", "lower", "default", "length"}
)
"""Filters of the restricted template sandbox (graph-format §8)."""


@dataclass(frozen=True, slots=True)
class TemplateAnalysis:
    root_names: frozenset[str]
    ctx_slots: frozenset[str]
    """First-level `ctx.<slot>` names the template reads."""
    filters: frozenset[str]
    reads: frozenset[tuple[str, ...]] = frozenset()
    """Every field path the template reads from a root by name (`ctx.update.status` →
    `("ctx", "update", "status")`, and its prefixes); paths through a computed index stop
    before it."""


@dataclass(frozen=True, slots=True)
class TemplateError:
    message: str
    line: int | None = None


class TemplateSyntax(Protocol):
    def analyze(self, source: str) -> TemplateAnalysis | TemplateError: ...
