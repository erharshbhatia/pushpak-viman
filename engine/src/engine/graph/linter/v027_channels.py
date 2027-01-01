"""V027 (warning): a channel name the engine does not know.

`requires.channels` lists where a root graph is offered (any case: `WEB`, `web`); a name the
conversation layer has no channel for (`Chatbot`) means the graph is silently never offered
there. A response's per-channel text is chosen by the exact lower-case channel name, else
`default`; a key such as `WhatsApp` is never chosen.
"""

from engine.graph.diagnostics import Diagnostic, Severity
from engine.graph.linter.context import LintContext
from engine.graph.linter.registry import lint_rule
from engine.graph.spec.responses import DEFAULT_CHANNEL_KEY, LocalizedText

CODE = "V027"


@lint_rule(CODE, "Channel names are ones the engine knows")
def check(context: LintContext) -> list[Diagnostic]:
    known = context.env.channels
    names = ", ".join(sorted(known))
    found: list[Diagnostic] = []
    requires = context.graph.spec.requires
    for index, channel in enumerate(requires.channels if requires else []):
        if channel.lower() not in known:
            found.append(
                context.diagnostics.at(
                    CODE,
                    ("requires", "channels", index),
                    f"unknown channel '{channel}': the graph is never offered there",
                    severity=Severity.WARNING,
                    hint=f"use one of {names}",
                )
            )
    keys = known | {DEFAULT_CHANNEL_KEY}
    for response_id, response in context.graph.spec.responses.items():
        for section, texts in (("text", response.text), ("fallback", response.fallback)):
            for language, channel in _channel_keys(texts):
                if channel in keys:
                    continue
                found.append(
                    context.diagnostics.at(
                        CODE,
                        ("responses", response_id, section, language, channel),
                        f"unknown channel '{channel}': this wording is never used",
                        severity=Severity.WARNING,
                        hint=f"use '{DEFAULT_CHANNEL_KEY}' or one of {names} (lower case)",
                    )
                )
    return found


def _channel_keys(texts: LocalizedText | None) -> list[tuple[str, str]]:
    return [
        (language, channel) for language, channels in (texts or {}).items() for channel in channels
    ]
