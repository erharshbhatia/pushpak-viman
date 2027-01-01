"""V029 (warning): a message that would say nothing.

A `TEMPLATE` response whose every text is blank, an `LLM_PHRASED` response with neither
instructions nor text to phrase, or one whose fallback (what is sent when the model cannot
answer) is blank, and a blank prompt, all reach the customer as an empty message. V011
already requires the parts to exist; this finds them present but empty.
"""

from engine.graph.diagnostics import Diagnostic, Severity
from engine.graph.linter.context import LintContext
from engine.graph.linter.registry import lint_rule
from engine.graph.spec.responses import LocalizedText, ResponseMode

CODE = "V029"


@lint_rule(CODE, "Messages are not empty")
def check(context: LintContext) -> list[Diagnostic]:
    found: list[Diagnostic] = []
    spec = context.graph.spec
    for response_id, response in spec.responses.items():
        path = ("responses", response_id)
        if response.mode is ResponseMode.TEMPLATE and _blank(response.text):
            found.append(_empty(context, path, f"response '{response_id}' is empty"))
        if response.mode is not ResponseMode.LLM_PHRASED:
            continue
        if not (response.instructions or "").strip() and _blank(response.text):
            found.append(
                _empty(
                    context,
                    path,
                    f"AI-phrased response '{response_id}' has no instructions and no text",
                )
            )
        if response.fallback and _blank(response.fallback):
            found.append(
                _empty(
                    context,
                    (*path, "fallback"),
                    f"the fallback of AI-phrased response '{response_id}' is empty",
                )
            )
    for prompt_id, text in spec.prompts.items():
        if not text.strip():
            found.append(_empty(context, ("prompts", prompt_id), f"prompt '{prompt_id}' is empty"))
    return found


def _blank(texts: LocalizedText | None) -> bool:
    return all(
        not body.strip() for channels in (texts or {}).values() for body in channels.values()
    )


def _empty(context: LintContext, path: tuple[str, ...], message: str) -> Diagnostic:
    return context.diagnostics.at(
        CODE,
        path,
        message,
        severity=Severity.WARNING,
        hint="write what the customer should read, or remove it",
    )
