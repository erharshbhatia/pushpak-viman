"""V039 (error): `accepts` and `offers` name vocabulary entries and land in matching slots.

Only declared names cross between the orchestrator and a workflow, and between two runs
So, on a root graph only, every accepted or offered name must be an
entry of the shared vocabulary; its slot must be a declared `context` slot, named by a plain
`ctx.<slot>` path, whose type is exactly the entry's type; and an accepted slot must not be
`REALTIME` (a value carried in at start was not read in this wake).
"""

from engine.graph.diagnostics import Diagnostic
from engine.graph.linter.context import LintContext
from engine.graph.linter.registry import lint_rule
from engine.graph.positions import YamlPath
from engine.graph.spec.common import ctx_slot
from engine.graph.spec.context import REALTIME
from engine.graph.types import TypeParseError, parse_type

CODE = "V039"


@lint_rule(CODE, "Accepted and offered names are vocabulary entries with matching slots")
def check(context: LintContext) -> list[Diagnostic]:
    spec = context.graph.spec
    if not spec.accepts and not spec.offers:
        return []
    if not spec.is_root:
        return [
            context.diagnostics.at(
                CODE,
                (section,),
                f"only a root graph declares `{section}`; a subgraph takes values through its "
                "`interface`",
            )
            for section, declared in (("accepts", spec.accepts), ("offers", spec.offers))
            if declared
        ]
    found: list[Diagnostic] = []
    landed: dict[str, str] = {}
    for name, accept in spec.accepts.items():
        path: YamlPath = ("accepts", name, "into") if accept.into else ("accepts", name)
        target = accept.into or f"ctx.{name}"
        problem = _slot_problem(context, name, target, accepting=True)
        if problem is None and (other := landed.get(ctx_slot(target))) is not None:
            problem = f"'{name}' and '{other}' both land in slot '{ctx_slot(target)}'"
        landed.setdefault(ctx_slot(target), name)
        if problem is not None:
            found.append(context.diagnostics.at(CODE, path, problem))
    for name, offer in spec.offers.items():
        problem = _slot_problem(context, name, offer.value, accepting=False)
        if problem is not None:
            found.append(context.diagnostics.at(CODE, ("offers", name, "value"), problem))
    return found


def _slot_problem(context: LintContext, name: str, path: str, *, accepting: bool) -> str | None:
    entry = context.env.vocabulary.get(name)
    if entry is None:
        return f"'{name}' is not a vocabulary entry; only shared names cross between workflows"
    if path.count(".") != 1:
        return f"'{path}' is not a plain `ctx.<slot>` path; a whole slot is carried"
    slot_name = ctx_slot(path)
    slot = context.graph.spec.context.get(slot_name)
    if slot is None:
        return f"'{name}' names slot '{slot_name}', which `context` does not declare"
    declared = parse_type(slot.type)
    if isinstance(declared, TypeParseError) or declared != entry.type_ref:
        return (
            f"slot '{slot_name}' has type '{slot.type}' but vocabulary entry '{name}' has type "
            f"'{entry.type}'; they must be the same"
        )
    if accepting and slot.freshness == REALTIME:
        return (
            f"slot '{slot_name}' is REALTIME: a value carried in at start was not read in this "
            "wake, so it cannot be accepted"
        )
    return None
