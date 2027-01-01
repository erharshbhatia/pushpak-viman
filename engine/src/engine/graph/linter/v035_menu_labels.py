"""V035 (warning): an intent's menu label WhatsApp would cut, or a blank one.

The menu, a clarification and "you also asked" show each intent's `menu_label`. A
menu of up to three choices is shown as reply buttons, whose titles WhatsApp, the tightest
channel, cuts at 20 characters (`ChannelLimits.button_title_max`; list rows allow 24), so a
longer label reaches the customer ending in "…". A blank label is never shown: the menu falls
back to the `en` label or the workflow's name. Either way the graph still runs.
"""

from engine.channels.rendering import WHATSAPP_LIMITS, clip
from engine.graph.diagnostics import Diagnostic, Severity
from engine.graph.linter.context import LintContext
from engine.graph.linter.registry import lint_rule

CODE = "V035"


@lint_rule(CODE, "Menu labels fit WhatsApp's menu buttons")
def check(context: LintContext) -> list[Diagnostic]:
    found: list[Diagnostic] = []
    limit = WHATSAPP_LIMITS.button_title_max
    for index, intent in enumerate(context.graph.spec.intents or []):
        for language, label in intent.menu_label.items():
            path = ("intents", index, "menu_label", language)
            text = " ".join(label.split())
            if not text:
                found.append(
                    context.diagnostics.at(
                        CODE,
                        path,
                        f"intent '{intent.id}' has an empty menu label ({language})",
                        severity=Severity.WARNING,
                        hint="type the label, or remove it to show the workflow's name",
                    )
                )
            elif len(text) > limit:
                found.append(
                    context.diagnostics.at(
                        CODE,
                        path,
                        f"menu label '{text}' ({language}) has {len(text)} characters: WhatsApp "
                        f"shows at most {limit} on a menu button, so customers see "
                        f"'{clip(text, limit)}'",
                        severity=Severity.WARNING,
                        hint=f"shorten it to {limit} characters or fewer",
                    )
                )
    return found
