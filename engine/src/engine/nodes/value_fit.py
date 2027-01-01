"""Whether a value fits a declared graph type at runtime, converting it when it does.

Start inputs and carried values a question reuses (rule 9) are checked
against the receiving slot's type with the same model the slot extractor asks a model to fill
(`output_schema.build_slot_model`), so a value is accepted at start exactly when it would be
accepted as an answer: `"42"` fits `int` and becomes `42`, `"October"` does not fit `date`.
"""

from collections.abc import Mapping
from dataclasses import dataclass

from pydantic import ValidationError

from engine.expr.unknown import Unknown, Value
from engine.graph.types import TypeDef
from engine.nodes.output_schema import SchemaError, build_slot_model, output_value


@dataclass(frozen=True, slots=True)
class Misfit:
    """Why a value does not fit a type (never shown to a customer)."""

    reason: str


def fit_value(
    type_text: str, value: Value | Unknown, types: Mapping[str, TypeDef]
) -> Value | Misfit:
    """`value` as a value of `type_text`, or why it is not one. `types` resolves named types
    (a graph's `local_types`); a type that cannot be built is a misfit, never a pass."""
    if value is None or isinstance(value, Unknown):
        return Misfit("no value")
    model = build_slot_model(type_text, types)
    if isinstance(model, SchemaError):
        return Misfit(model.message)
    try:
        instance = model.model_validate({"found": True, "value": value})
    except ValidationError as error:
        return Misfit(f"not a {type_text}: {error.error_count()} problem(s)")
    fitted = output_value(instance)
    found = fitted.get("value") if isinstance(fitted, dict) else None
    if found is None or isinstance(found, Unknown):
        return Misfit("no value")
    return found
