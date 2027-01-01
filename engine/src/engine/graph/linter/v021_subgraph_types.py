"""V021 (warning): a `SUBGRAPH` node passes an input, or saves the outputs, with a type that
cannot fit what the subgraph declares.

- `input.<name>`: the value (a typed read path or a literal) against `interface.inputs`
  (`ctx.note`, text, into an `acme.Customer` input).
- `save_as: ctx.<slot>`: the slot holds the outputs as one map, so its type must be a map or a
  record with a fitting field for each output.
- `save_as: ctx`: each output goes to the same-named declared slot, whose type must fit it.

Types are compared only where both sides mean the same thing in both graphs: a `local.*`
type of the subgraph is its own and is never compared with the caller's.
"""

from collections.abc import Iterator, Mapping

from engine.expr.port import OperandKind
from engine.graph.diagnostics import Diagnostic, Severity
from engine.graph.linter.context import LintContext
from engine.graph.linter.expression_types import path_text, source_text, whole_operand
from engine.graph.linter.registry import lint_rule
from engine.graph.positions import YamlPath
from engine.graph.spec.common import FieldSpec
from engine.graph.spec.nodes.subgraph import WHOLE_CONTEXT, SubgraphSpec
from engine.graph.type_fit import LITERAL_WORDS, describe, literal_fits, type_fits
from engine.graph.types import LOCAL, MapType, NamedType, TypeRef, named_types_in

CODE = "V021"
INPUT_HINT = "pass a value of the input's type (the input types are in {graph}'s interface)"
SAVE_AS_HINT = (
    "save the outputs to a slot whose type has a fitting field for each output, or use "
    "save_as: ctx to copy each output to a same-named slot"
)


@lint_rule(CODE, "SUBGRAPH inputs and save_as fit the subgraph's interface types")
def check(context: LintContext) -> list[Diagnostic]:
    found: list[Diagnostic] = []
    for node_id, node in context.graph.spec.nodes.items():
        if not isinstance(node, SubgraphSpec):
            continue
        summary = context.subgraphs.summary(node.graph)
        if summary is None or summary.interface is None:
            continue  # V012's to report
        problems = [
            *_inputs(context, node_id, node, summary.interface.inputs),
            *_outputs(context, node, summary.interface.outputs),
        ]
        for path, message in problems:
            hint = INPUT_HINT if path[0] == "input" else SAVE_AS_HINT
            found.append(
                context.diagnostics.at(
                    CODE,
                    ("nodes", node_id, *path),
                    message,
                    severity=Severity.WARNING,
                    hint=hint.format(graph=node.graph),
                )
            )
    return found


def _inputs(
    context: LintContext, node_id: str, node: SubgraphSpec, declared: Mapping[str, FieldSpec]
) -> Iterator[tuple[YamlPath, str]]:
    exprs = context.graph.nodes[node_id].exprs
    for name in sorted(node.input):
        expected = _comparable(context, declared.get(name))
        expr = exprs.get(f"input.{name}")
        if expected is None or expr is None:
            continue
        operand = whole_operand(expr)
        if operand.kind is OperandKind.PATH and operand.path is not None:
            actual = context.expression_types.of_path(operand.path)
            if actual is not None and type_fits(actual, expected) is False:
                yield (
                    ("input", name),
                    f"input '{name}' of {node.graph} is {describe(expected)}, but "
                    f"{path_text(operand.path)} is {describe(actual)}",
                )
        elif literal_fits(operand.kind, operand.text, expected) is False:
            yield (
                ("input", name),
                f"input '{name}' of {node.graph} is {describe(expected)}, but {source_text(expr)} "
                f"is {LITERAL_WORDS[operand.kind]}",
            )


def _outputs(
    context: LintContext, node: SubgraphSpec, outputs: Mapping[str, FieldSpec]
) -> Iterator[tuple[YamlPath, str]]:
    if node.save_as is None or not outputs:
        return
    types = context.expression_types
    if node.save_as == WHOLE_CONTEXT:
        for name in sorted(outputs):
            slot = types.of_path(("ctx", name))
            output = _comparable(context, outputs[name])
            if slot is not None and output is not None and type_fits(output, slot) is False:
                yield (
                    ("save_as",),
                    f"output '{name}' of {node.graph} is {describe(output)}, but the slot "
                    f"ctx.{name} it is saved to is {describe(slot)}",
                )
        return
    holder = types.of_path(tuple(node.save_as.split(".")))
    if holder is None or isinstance(holder, MapType):
        return
    if not isinstance(holder, NamedType):
        yield (
            ("save_as",),
            f"{node.save_as} is {describe(holder)}, so it cannot hold the outputs of "
            f"{node.graph} ({', '.join(outputs)}) as one map",
        )
        return
    record = context.types.resolve(holder.qualified_name)
    if record is None:
        return
    for name in sorted(outputs):
        field = record.fields.get(name)
        output = _comparable(context, outputs[name])
        if field is None:
            yield (
                ("save_as",),
                f"{holder} has no field '{name}' for output '{name}' of {node.graph}",
            )
        elif output is not None and type_fits(output, field.type) is False:
            yield (
                ("save_as",),
                f"output '{name}' of {node.graph} is {describe(output)}, but {holder}.{name} "
                f"is {describe(field.type)}",
            )


def _comparable(context: LintContext, field: FieldSpec | None) -> TypeRef | None:
    """The subgraph's declared type, unless it names one of the subgraph's own local types."""
    if field is None:
        return None
    parsed = context.expression_types.parse(field.type)
    if parsed is None or any(n.namespace == LOCAL for n in named_types_in(parsed)):
        return None
    return parsed
