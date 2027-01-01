"""The typed output of an `AGENT` node, and the evidence it cites (graph-format §6.4).

The model for the run is built from the node's `output` fields. A local type named
`EvidenceRef` is how a graph asks for evidence: its `tool_call_id` must be the id of a call
made in the same run. The schema cannot say that, so it is checked here, as is that a
required list of them is not empty.
"""

from collections.abc import Collection, Iterator, Mapping
from dataclasses import dataclass

from pydantic import BaseModel

from engine.expr.unknown import Unknown, Value
from engine.graph.spec.common import FieldSpec
from engine.graph.types import (
    LOCAL,
    FieldDef,
    ListType,
    MapType,
    NamedType,
    PrimitiveType,
    TypeDef,
    TypeParseError,
    TypeRef,
    parse_type,
)
from engine.nodes.output_schema import SchemaError, build_output_model, output_value

EVIDENCE_TYPE = f"{LOCAL}.EvidenceRef"
EVIDENCE_ID_FIELD = "tool_call_id"
_OUTPUT_TYPE = "node.AgentOutput"
"""Not a namespace a graph can name, so it never hides one of its types."""


type _Record = tuple[str, str, Mapping[str, Value | Unknown]]
"""A record inside an output: where it is, its type's name, its fields."""


@dataclass(frozen=True, slots=True)
class AgentOutput:
    model: type[BaseModel]
    types: Mapping[str, TypeDef]

    def missing_evidence(self, result: BaseModel) -> list[str]:
        """The required lists of evidence that `result` leaves empty."""
        return [
            _join(path, field.name)
            for path, type_name, record in self._records(result)
            for field in self.types[type_name].fields.values()
            if field.required and _is_evidence_list(field.type) and not record.get(field.name)
        ]

    def unsupported_citations(self, result: BaseModel, evidence: Collection[str]) -> list[str]:
        """Where `result` cites a call that is not in `evidence` (paths only: the cited text
        is the model's own and may hold anything)."""
        return [
            _join(path, EVIDENCE_ID_FIELD)
            for path, type_name, record in self._records(result)
            if type_name == EVIDENCE_TYPE and record.get(EVIDENCE_ID_FIELD) not in evidence
        ]

    def _records(self, result: BaseModel) -> Iterator[_Record]:
        root = NamedType(*_OUTPUT_TYPE.split("."))
        return _records(root, output_value(result), "", self.types)


def build_agent_output(
    fields: Mapping[str, FieldSpec], local_types: Mapping[str, TypeDef]
) -> AgentOutput | SchemaError:
    definitions: dict[str, FieldDef] = {}
    for name, field in fields.items():
        parsed = parse_type(field.type)
        if isinstance(parsed, TypeParseError):
            return SchemaError(f"output '{name}': {parsed.message}")
        definitions[name] = FieldDef(name, parsed, required=field.required)
    problem = _evidence_type_problem(local_types.get(EVIDENCE_TYPE))
    if problem is not None:
        return problem
    types = {**local_types, _OUTPUT_TYPE: TypeDef(_OUTPUT_TYPE, definitions)}
    model = build_output_model(_OUTPUT_TYPE, types)
    return model if isinstance(model, SchemaError) else AgentOutput(model, types)


def _evidence_type_problem(declared: TypeDef | None) -> SchemaError | None:
    if declared is None:
        return None
    field = declared.fields.get(EVIDENCE_ID_FIELD)
    if field is not None and field.required and field.type == PrimitiveType("string"):
        return None
    return SchemaError(f"type {EVIDENCE_TYPE} needs a required string field '{EVIDENCE_ID_FIELD}'")


def _is_evidence_list(ref: TypeRef) -> bool:
    return (
        isinstance(ref, ListType)
        and isinstance(ref.item, NamedType)
        and ref.item.qualified_name == EVIDENCE_TYPE
    )


def _join(path: str, name: str) -> str:
    return f"{path}.{name}" if path else name


def _records(
    ref: TypeRef, value: Value | Unknown, path: str, types: Mapping[str, TypeDef]
) -> Iterator[_Record]:
    match ref, value:
        case NamedType(), dict():
            yield path, ref.qualified_name, value
            for name, field in types[ref.qualified_name].fields.items():
                if name in value:
                    yield from _records(field.type, value[name], _join(path, name), types)
        case ListType(item=item), list():
            for index, entry in enumerate(value):
                yield from _records(item, entry, f"{path}[{index}]", types)
        case MapType(value=item), dict():
            for entry in value.values():
                # The key is the model's own text: not repeated.
                yield from _records(item, entry, f"{path}[*]", types)
        case _:
            return
