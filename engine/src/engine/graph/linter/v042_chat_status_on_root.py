"""V042 (error): `chat_status` is stated only by the endings of a root graph.

A subgraph's `COMPLETE` returns to its caller and the chat goes on, so a status there would
never be told to anyone; the root ending the caller routes to states it.
"""

from engine.graph.diagnostics import Diagnostic
from engine.graph.linter.context import LintContext
from engine.graph.linter.registry import lint_rule
from engine.graph.spec.nodes.complete import CompleteSpec

CODE = "V042"


@lint_rule(CODE, "Only a root graph's endings state a chat status")
def check(context: LintContext) -> list[Diagnostic]:
    if context.graph.spec.is_root:
        return []
    return [
        context.diagnostics.at(
            CODE,
            ("nodes", node_id, "chat_status"),
            "a subgraph's ending returns to its caller and does not end the chat; state "
            "`chat_status` on the root graph's ending instead",
        )
        for node_id, node in context.graph.spec.nodes.items()
        if isinstance(node, CompleteSpec) and node.chat_status is not None
    ]
