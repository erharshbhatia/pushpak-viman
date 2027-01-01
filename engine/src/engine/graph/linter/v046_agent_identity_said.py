"""V046 (warning): an `AGENT` tool's identity input is bound to a value the customer said, or a
model wrote, that no server look-up returned.

`bind` keeps the model from choosing whose data is read (V044), but binding what the customer
typed lets the customer choose it. It is a warning because the graph may have checked the value
in a branch, which this rule cannot see. A subgraph's `input.*` is the caller's to answer for.
"""

from engine.graph.analysis.provenance import said_path, said_slots, yielded_paths
from engine.graph.compiled import site_key
from engine.graph.diagnostics import Diagnostic, Severity
from engine.graph.linter.context import LintContext
from engine.graph.linter.expression_types import path_text
from engine.graph.linter.registry import lint_rule
from engine.graph.positions import YamlPath
from engine.graph.spec.nodes.agent import AgentSpec, BoundTool, bind_path

CODE = "V046"
HINT = (
    "look the value up on the server from the customer's verified contact and bind what the "
    "look-up returned"
)


@lint_rule(CODE, "AGENT identity inputs come from the server, not from the customer")
def check(context: LintContext) -> list[Diagnostic]:
    found: list[Diagnostic] = []
    said = said_slots(context.graph)
    for node_id, node in context.graph.nodes.items():
        if not isinstance(node.spec, AgentSpec):
            continue
        for index, entry in enumerate(node.spec.tools):
            signature = context.env.tools.get(entry.tool) if isinstance(entry, BoundTool) else None
            if signature is None or not isinstance(entry, BoundTool):
                continue
            for name in sorted(set(signature.identity_inputs) & set(entry.bind)):
                path: YamlPath = (*bind_path(index), name)
                expr = node.exprs.get(site_key(path))
                if expr is None:
                    continue  # V005
                for read in dict.fromkeys(yielded_paths(expr)):
                    how = said_path(read, said)
                    if how is None:
                        continue
                    found.append(
                        context.diagnostics.at(
                            CODE,
                            ("nodes", node_id, *path),
                            f"whose data '{entry.tool}' reads is decided by {path_text(read)}, "
                            f"which no server look-up returned ({how})",
                            severity=Severity.WARNING,
                            hint=HINT,
                        )
                    )
    return found
