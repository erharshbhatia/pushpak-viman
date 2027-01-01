"""V043 (error): an intent's `about` phrase a customer must not see.

`intents[].about` is a short customer phrase for the request, said inside the conversation's
plain fallback lines about it ("we'll come to <about> once this is done"). It reaches the
customer as written, so it is one short line of plain words: never blank, at most
`MAX_ABOUT_CHARS`, no template braces, and no identifier: no word written like an id (with an
underscore or a dot inside it), and none of this graph's ids (graph, node, intent, response)
that carry a separator or a digit. Plain-word ids are ordinary words, as in the conversation's
own check on worded lines (`engine.conversation.lines.internal_names`).
"""

import re

from engine.graph.diagnostics import Diagnostic
from engine.graph.linter.context import LintContext
from engine.graph.linter.registry import lint_rule

CODE = "V043"
MAX_ABOUT_CHARS = 60
"""Room for the phrase inside a fallback line that stays short on every channel."""

_ID_LIKE = re.compile(r"[^A-Za-z ]")
_ID_WORD = re.compile(r"\w[_.]\w")


@lint_rule(CODE, "Intent about phrases are short customer words")
def check(context: LintContext) -> list[Diagnostic]:
    found: list[Diagnostic] = []
    graph = context.graph
    ids = [
        i
        for i in (
            graph.id,
            *graph.nodes,
            *graph.responses,
            *(intent.id for intent in graph.spec.intents or ()),
        )
        if _ID_LIKE.search(i)
    ]
    for index, intent in enumerate(graph.spec.intents or []):
        if intent.about is None:
            continue
        problem = about_problem(intent.about, ids)
        if problem is not None:
            found.append(
                context.diagnostics.at(
                    CODE,
                    ("intents", index, "about"),
                    f"intent '{intent.id}' about phrase {problem}",
                    hint="write a few plain words the customer would use, e.g. how you would "
                    "finish 'we'll come to … once this is done'",
                )
            )
    return found


def about_problem(about: str, ids: list[str]) -> str | None:
    """What is wrong with `about` (None: nothing). `ids`: the graph's ids to keep out."""
    if "\n" in about.strip():
        return "is more than one line"
    text = " ".join(about.split())
    if not text:
        return "is blank"
    if len(text) > MAX_ABOUT_CHARS:
        return f"has {len(text)} characters (at most {MAX_ABOUT_CHARS})"
    if "{" in text or "}" in text:
        return "contains template braces"
    if _ID_WORD.search(text):
        return "contains a word written like an id"
    folded = text.casefold()
    named = next(
        (i for i in ids if re.search(rf"(?<!\w){re.escape(i.casefold())}(?!\w)", folded)), None
    )
    if named is not None:
        return f"names the id '{named}'"
    return None
