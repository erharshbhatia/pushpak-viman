"""V017: root graphs declare `defaults.prompt_ttl` and `defaults.on_prompt_expired`; that
node exists in the root graph and reaches a sink."""

from engine.graph.diagnostics import Diagnostic
from engine.graph.linter.context import LintContext
from engine.graph.linter.registry import lint_rule

CODE = "V017"


@lint_rule(CODE, "Root graphs declare pending-question expiry defaults")
def check(context: LintContext) -> list[Diagnostic]:
    spec = context.graph.spec
    if not spec.is_root:
        return []
    at = context.diagnostics.at
    defaults = spec.defaults
    if defaults is None:
        return [
            at(
                CODE,
                ("graph",),
                "a ROOT graph needs defaults.prompt_ttl and defaults.on_prompt_expired",
            )
        ]
    found: list[Diagnostic] = []
    if defaults.prompt_ttl is None:
        found.append(at(CODE, ("defaults",), "defaults.prompt_ttl is missing"))
    target = defaults.on_prompt_expired
    if target is None:
        found.append(at(CODE, ("defaults",), "defaults.on_prompt_expired is missing"))
    elif target not in spec.nodes:
        found.append(at(CODE, ("defaults", "on_prompt_expired"), f"node '{target}' does not exist"))
    elif target not in context.reaches_sink:
        found.append(
            at(CODE, ("defaults", "on_prompt_expired"), f"node '{target}' cannot reach a sink")
        )
    return found
