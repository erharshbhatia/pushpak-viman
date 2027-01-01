"""V034 (warning): a placeholder the builder adds was left as it is.

The builder's "Add" buttons start an entry with a placeholder (a param named `param` with an
empty value, a response named `response`, a way to start with the id `NEW_INTENT`), and an
author may type a language name instead of picking a code (`Hindi`, `en_2`) for phrases, menu
labels or wording. They save and validate, but do nothing useful: an empty param
reads as "", a language key that is not a language code is never chosen for any customer. The
builder warns about the same things on its Settings page; this rule makes the server say so
too, so `rengine graph validate`, import and the Go live checklist agree with it.
"""

import re
from collections.abc import Iterator, Mapping

from engine.graph.diagnostics import Diagnostic, Severity
from engine.graph.linter.context import LintContext
from engine.graph.linter.registry import lint_rule
from engine.graph.positions import YamlPath
from engine.graph.spec.graph import GraphSpec

CODE = "V034"

PLACEHOLDER_INTENT = "NEW_INTENT"
"""The id the builder gives a way to start before it is named."""

PLACEHOLDER_KEY = re.compile(r"^(param|response|prompt)(_\d+)?$")
"""The names the builder's "Add param", "Add response" and "Add prompt" start with."""

LANGUAGE_CODE = re.compile(r"^[a-z]{2,3}(-[A-Za-z0-9]{2,8})*$")
"""A BCP 47-style language tag (`en`, `hi`, `en-IN`): what phrases and wording are keyed by."""


@lint_rule(CODE, "No builder placeholders left in")
def check(context: LintContext) -> list[Diagnostic]:
    return [
        context.diagnostics.at(CODE, path, message, severity=Severity.WARNING, hint=hint)
        for path, message, hint in _findings(context.graph.spec)
    ]


def _findings(spec: GraphSpec) -> Iterator[tuple[YamlPath, str, str]]:
    for index, intent in enumerate(spec.intents or []):
        if intent.id == PLACEHOLDER_INTENT:
            yield (
                ("intents", index, "id"),
                f"intent '{intent.id}' still has the placeholder id",
                "name what the customer wants; the builder makes the id from the name",
            )
        yield from _languages(("intents", index, "examples"), intent.examples, "these phrases are")
        yield from _languages(
            ("intents", index, "menu_label"), intent.menu_label, "this menu label is"
        )
    for name, value in spec.params.items():
        if isinstance(value, str) and not value.strip():
            yield (
                ("params", name),
                f"param '{name}' is empty",
                "give it a value, or remove it",
            )
    sections: tuple[tuple[str, Mapping[str, object]], ...] = (
        ("params", spec.params),
        ("responses", spec.responses),
        ("prompts", spec.prompts),
    )
    for section, entries in sections:
        for name in entries:
            if PLACEHOLDER_KEY.match(name):
                yield (
                    (section, name),
                    f"'{name}' still has the placeholder name",
                    "rename it to say what it is for",
                )
    for name, response in spec.responses.items():
        for field in ("text", "fallback"):
            texts = getattr(response, field)
            if texts:
                yield from _languages(("responses", name, field), texts, "this wording is")


def _languages(
    base: YamlPath, by_language: Mapping[str, object], what: str
) -> Iterator[tuple[YamlPath, str, str]]:
    for language in by_language:
        if not LANGUAGE_CODE.match(language):
            yield (
                (*base, language),
                f"'{language}' is not a language code, so {what} never used",
                "pick the language from the list (en, hi, bn, ...)",
            )
