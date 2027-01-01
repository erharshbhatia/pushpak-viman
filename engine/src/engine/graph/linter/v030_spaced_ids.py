"""V030 (warning): a name used as an id contains spaces.

Intent ids, menu buttons, outcomes and the keys of `params`, `context`, `types`, `policies`,
`responses` and `prompts` are referred to by name from expressions, templates, routing and
other graphs; a name with spaces cannot be written in an expression (`ctx.my slot`) and is
easy to mistype elsewhere. Node ids are checked by V001.
"""

from collections.abc import Iterable, Iterator

from engine.graph.diagnostics import Diagnostic, Severity
from engine.graph.linter.context import LintContext
from engine.graph.linter.registry import lint_rule
from engine.graph.positions import YamlPath
from engine.graph.spec.graph import GraphSpec

CODE = "V030"


@lint_rule(CODE, "Ids have no spaces")
def check(context: LintContext) -> list[Diagnostic]:
    return [
        context.diagnostics.at(
            CODE,
            path,
            f"'{name}' contains spaces",
            severity=Severity.WARNING,
            hint=f"use underscores instead, e.g. '{'_'.join(name.split())}'",
        )
        for path, name in _names(context.graph.spec)
        if any(char.isspace() for char in name)
    ]


def _names(spec: GraphSpec) -> Iterator[tuple[YamlPath, str]]:
    for index, intent in enumerate(spec.intents or []):
        yield ("intents", index, "id"), intent.id
        for button, name in enumerate(intent.buttons):
            yield ("intents", index, "buttons", button), name
    if spec.interface is not None:
        for index, outcome in enumerate(spec.interface.outcomes):
            yield ("interface", "outcomes", index), outcome
        yield from _keys(("interface", "inputs"), spec.interface.inputs)
        yield from _keys(("interface", "outputs"), spec.interface.outputs)
    sections: tuple[tuple[str, Iterable[str]], ...] = (
        ("params", spec.params),
        ("context", spec.context),
        ("types", spec.types),
        ("policies", spec.policies),
        ("responses", spec.responses),
        ("prompts", spec.prompts),
    )
    for section, names in sections:
        yield from _keys((section,), names)


def _keys(base: YamlPath, names: Iterable[str]) -> Iterator[tuple[YamlPath, str]]:
    for name in names:
        yield (*base, name), name
