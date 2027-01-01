"""V025 (warning): two nodes of one graph share a display `title`.

A title is the author's name for a node, shown instead of its id in the builder, traces and
logs. It has no runtime effect, so a duplicate breaks nothing, but two nodes with one name
cannot be told apart where only the name is shown. Titles are compared trimmed and
case-insensitively; the finding is on every node after the first with that title.
"""

from engine.graph.diagnostics import Diagnostic, Severity
from engine.graph.linter.context import LintContext
from engine.graph.linter.registry import lint_rule

CODE = "V025"


@lint_rule(CODE, "Node titles are unique within a graph")
def check(context: LintContext) -> list[Diagnostic]:
    found: list[Diagnostic] = []
    first_with: dict[str, str] = {}
    for node_id, node in context.graph.spec.nodes.items():
        if node.title is None:
            continue
        key = node.title.strip().casefold()
        first = first_with.setdefault(key, node_id)
        if first == node_id:
            continue
        found.append(
            context.diagnostics.at(
                CODE,
                ("nodes", node_id, "title"),
                f"node '{node_id}' has the same title as node '{first}': '{node.title.strip()}'",
                severity=Severity.WARNING,
                hint="give each node its own title, so traces and pickers can tell them apart",
            )
        )
    return found
