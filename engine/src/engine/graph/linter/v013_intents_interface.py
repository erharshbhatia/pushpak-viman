"""V013: root graphs declare intents with examples; subgraphs declare an `interface`, and
their `COMPLETE` nodes return only declared outcomes and outputs."""

from engine.graph.diagnostics import Diagnostic
from engine.graph.linter.context import LintContext
from engine.graph.linter.registry import lint_rule

CODE = "V013"


@lint_rule(CODE, "Root graphs declare intents; subgraphs declare an interface")
def check(context: LintContext) -> list[Diagnostic]:
    spec = context.graph.spec
    at = context.diagnostics.at
    if spec.is_root:
        if not spec.intents:
            return [at(CODE, ("graph", "kind"), "a ROOT graph must declare intents")]
        return [
            at(CODE, ("intents", index), f"intent '{intent.id}' needs at least one example")
            for index, intent in enumerate(spec.intents)
            if not any(intent.examples.values())
        ]
    if spec.interface is None:
        return [at(CODE, ("graph", "kind"), "a SUBGRAPH must declare an interface")]
    found: list[Diagnostic] = []
    if not spec.interface.outcomes:
        found.append(at(CODE, ("interface",), "interface.outcomes must list at least one outcome"))
    outcomes, outputs = set(spec.interface.outcomes), set(spec.interface.outputs)
    for node_id, node in spec.nodes.items():
        completion = node.completion()
        if completion is None:
            continue
        outcome, names = completion
        if outcome not in outcomes:
            found.append(
                at(
                    CODE,
                    ("nodes", node_id, "outcome"),
                    f"outcome '{outcome}' is not in interface.outcomes",
                )
            )
        for name in sorted(names - outputs):
            found.append(
                at(
                    CODE,
                    ("nodes", node_id, "output", name),
                    f"output '{name}' is not in interface.outputs",
                )
            )
    return found
