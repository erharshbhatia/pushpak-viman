"""V028 (warning): an intent with nothing to route by.

The binding agent picks a root graph from each intent's description and example phrases; an intent
whose description is blank, or that has no example phrase in any language, is close to invisible to
it, so customers asking for it are clarified or routed elsewhere.
"""

from engine.graph.diagnostics import Diagnostic, Severity
from engine.graph.linter.context import LintContext
from engine.graph.linter.registry import lint_rule

CODE = "V028"


@lint_rule(CODE, "Intents have a description and example phrases")
def check(context: LintContext) -> list[Diagnostic]:
    found: list[Diagnostic] = []
    for index, intent in enumerate(context.graph.spec.intents or []):
        if not intent.description.strip():
            found.append(
                context.diagnostics.at(
                    CODE,
                    ("intents", index, "description"),
                    f"intent '{intent.id}' has an empty description",
                    severity=Severity.WARNING,
                    hint="say in a sentence what the customer wants",
                )
            )
        phrases = [text for texts in intent.examples.values() for text in texts if text.strip()]
        if not phrases:
            found.append(
                context.diagnostics.at(
                    CODE,
                    ("intents", index, "examples"),
                    f"intent '{intent.id}' has no example phrases",
                    severity=Severity.WARNING,
                    hint="add a few things a customer would write when they want this",
                )
            )
    return found
