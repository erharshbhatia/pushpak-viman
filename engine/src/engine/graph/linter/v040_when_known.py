"""V040 (error): a question's `when_known` is complete and reads a value of the saved type.

`mode: confirm` needs the `confirm_prompt` that words the keep-or-change question (V011
checks that the response exists), and `mode: skip` takes none. `from` is a plain
`ctx.<slot>` (a declared slot) or `input.<name>` (an input of this subgraph's interface)
whose type is the type the node saves; a `CHOOSE` over `options` from data
also takes an id of a primitive type or enum, matched against `option_id`. Only `COLLECT` and
`CHOOSE` have the field: on any other node type it is an unknown field (V001).
"""

from engine.graph.diagnostics import Diagnostic
from engine.graph.linter.context import LintContext
from engine.graph.linter.registry import lint_rule
from engine.graph.spec.common import ctx_slot
from engine.graph.spec.nodes.choose import ChooseSpec
from engine.graph.spec.nodes.prefill import CONFIRM_MODE, WhenKnownSpec
from engine.graph.types import EnumType, PrimitiveType, TypeParseError, TypeRef, parse_type

CODE = "V040"


@lint_rule(CODE, "A question's when_known is complete and reads the saved type")
def check(context: LintContext) -> list[Diagnostic]:
    found: list[Diagnostic] = []
    for node_id, node in context.graph.nodes.items():
        when = getattr(node.spec, "when_known", None)
        save_as = getattr(node.spec, "save_as", None)
        if not isinstance(when, WhenKnownSpec) or not isinstance(save_as, str):
            continue
        base = ("nodes", node_id, "when_known")
        if when.mode == CONFIRM_MODE and when.confirm_prompt is None:
            found.append(
                context.diagnostics.at(
                    CODE,
                    base,
                    f"node '{node_id}' confirms a known value but has no `confirm_prompt`",
                )
            )
        if when.mode != CONFIRM_MODE and when.confirm_prompt is not None:
            found.append(
                context.diagnostics.at(
                    CODE,
                    (*base, "confirm_prompt"),
                    f"node '{node_id}' skips a known value, so `confirm_prompt` is never asked",
                    hint="remove `confirm_prompt`, or use `mode: confirm`",
                )
            )
        if save_as.count(".") != 1:
            found.append(
                context.diagnostics.at(
                    CODE,
                    ("nodes", node_id, "save_as"),
                    f"node '{node_id}' declares `when_known`, so it saves a whole slot: "
                    f"'{save_as}' is not a plain `ctx.<slot>` path",
                )
            )
            continue
        by_id = isinstance(node.spec, ChooseSpec) and node.spec.options is not None
        problem = _source_problem(context, when.source_path(save_as), save_as, by_id=by_id)
        if problem is not None:
            found.append(context.diagnostics.at(CODE, (*base, "from"), problem))
    return found


def _source_problem(context: LintContext, path: str, save_as: str, *, by_id: bool) -> str | None:
    if path.count(".") != 1:
        return f"'{path}' is not a plain `ctx.<slot>` or `input.<name>` path"
    root, _, name = path.partition(".")
    spec = context.graph.spec
    if root == "input":
        inputs = spec.interface.inputs if spec.interface is not None else {}
        declared = inputs.get(name)
        if declared is None:
            return f"'{path}' is not an input of this graph's `interface`"
        source_type = declared.type
    else:
        slot = spec.context.get(name)
        if slot is None:
            return f"'{path}' names slot '{name}', which `context` does not declare"
        source_type = slot.type
    saved = spec.context.get(ctx_slot(save_as))
    if saved is None:
        return None  # V006 reports the undeclared `save_as`
    source = _type(source_type)
    if by_id and isinstance(source, PrimitiveType | EnumType):
        return None  # matched against `option_id` (vocabulary entries are never records)
    if source is None or source != _type(saved.type):
        return (
            f"'{path}' has type '{source_type}' but the node saves '{saved.type}'; a carried "
            "value is reused only as the same type"
            + (" or, for options from data, as a primitive or enum id" if by_id else "")
        )
    return None


def _type(text: str) -> TypeRef | None:
    parsed = parse_type(text)
    return None if isinstance(parsed, TypeParseError) else parsed
