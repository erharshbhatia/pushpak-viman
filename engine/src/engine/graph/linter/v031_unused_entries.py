"""V031 (warning): a declared entry nothing uses.

A `context` slot no node writes and nothing reads, a param nothing reads, a `local` type no
declaration names, a policy no `DECIDE` node uses, and a response or prompt no node refers
to are leftovers: usually an entry added while building and never wired, or one whose last
use was deleted. They do nothing, so they are reported to be removed or used.
"""

import re
from collections.abc import Iterable, Iterator

from engine.graph.diagnostics import Diagnostic, Severity
from engine.graph.linter.context import LintContext
from engine.graph.linter.registry import lint_rule
from engine.graph.linter.sites import all_sites
from engine.graph.spec.common import ctx_slot
from engine.graph.templates import TemplateAnalysis, TemplateError
from engine.graph.types import LOCAL

CODE = "V031"
_LOCAL_TYPE = re.compile(rf"\b{LOCAL}\.([A-Za-z][A-Za-z0-9_]*)")


@lint_rule(CODE, "Declared entries are used")
def check(context: LintContext) -> list[Diagnostic]:
    spec = context.graph.spec
    templates = list(_templates(context))
    unused = (
        ("context", "context slot", set(spec.context) - _slots_used(context, templates)),
        ("params", "param", set(spec.params) - _params_used(context, templates)),
        ("types", "type", set(spec.types) - _types_used(context)),
        ("policies", "policy", set(spec.policies) - _policies_used(context)),
        ("responses", "response", set(spec.responses) - _responses_used(context)),
        ("prompts", "prompt", set(spec.prompts) - _prompts_used(context)),
    )
    return [
        context.diagnostics.at(
            CODE,
            (section, name),
            f"{kind} '{name}' is not used",
            severity=Severity.WARNING,
            hint="remove it, or use it where it was meant to be",
        )
        for section, kind, names in unused
        for name in sorted(names)
    ]


def _templates(context: LintContext) -> Iterator[TemplateAnalysis]:
    for response in context.graph.responses.values():
        yield from response.templates.values()
    for text in context.graph.spec.prompts.values():
        analysis = context.env.templates.analyze(text)
        if not isinstance(analysis, TemplateError):
            yield analysis


def _read_names(context: LintContext, root: str, templates: Iterable[TemplateAnalysis]) -> set[str]:
    """Names read as `<root>.<name>` by expressions and templates."""
    names = {
        str(ref.path[1])
        for site in all_sites(context.graph)
        for ref in site.expr.analysis.reads_of(root)
        if len(ref.path) > 1
    }
    names |= {read[1] for analysis in templates for read in analysis.reads if read[0] == root}
    return names


def _slots_used(context: LintContext, templates: list[TemplateAnalysis]) -> set[str]:
    used = _read_names(context, "ctx", templates)
    for node in context.graph.spec.nodes.values():
        used |= {ctx_slot(target) for _, target in node.write_targets()}
    for response in context.graph.spec.responses.values():
        used |= {ctx_slot(path) for path in response.evidence if path.startswith("ctx.")}
    return used


def _params_used(context: LintContext, templates: list[TemplateAnalysis]) -> set[str]:
    return _read_names(context, "params", templates)


def _types_used(context: LintContext) -> set[str]:
    spec = context.graph.spec
    named: list[tuple[str | None, str]] = [(None, slot.type) for slot in spec.context.values()]
    if spec.interface is not None:
        fields = (*spec.interface.inputs.values(), *spec.interface.outputs.values())
        named += [(None, field.type) for field in fields]
    for name, declaration in spec.types.items():
        named += [(name, field.type) for field in declaration.fields.values()]
    for policy in spec.policies.values():
        named += [(None, field.type) for field in policy.output.values()]
    for node in spec.nodes.values():
        named += [(None, text) for _, text in node.type_refs()]
    return {found for owner, text in named for found in _LOCAL_TYPE.findall(text) if found != owner}


def _policies_used(context: LintContext) -> set[str]:
    refs = (node.policy_ref() for node in context.graph.spec.nodes.values())
    return {ref.ref for ref in refs if ref is not None}


def _responses_used(context: LintContext) -> set[str]:
    nodes = context.graph.spec.nodes.values()
    return {ref.ref for node in nodes for ref in node.response_refs()}


def _prompts_used(context: LintContext) -> set[str]:
    nodes = context.graph.spec.nodes.values()
    return {ref.ref for node in nodes for ref in node.prompt_refs()}
