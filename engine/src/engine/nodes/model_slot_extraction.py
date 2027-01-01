"""`ModelAssistedSlotExtractor`: `COLLECT` slot extraction with a model step.

By the slot's `extract` mode (graph-format §6.4):
- `none`, `pattern`: deterministic only (`extract_deterministic`).
- `auto`: deterministic first; only if that finds nothing, the model on the understanding tier.
- `model`: the model first; if the call fails (a typed failure), the deterministic result.
The model's answer is then passed through the deterministic path (slot pattern and type
conversion), and the node's `validate` expression still decides whether it is accepted: the
model proposes a value, it never accepts one. Without model access (no
`StructuredModels` for the visit) every mode is deterministic.
"""

from pydantic import BaseModel

from engine.domain.turn import Turn
from engine.graph.spec.nodes.collect import SlotSpec
from engine.models.port import ModelFailure, ModelPurpose, ModelResult, ModelSuccess, TextPart
from engine.models.prompts import SLOT_EXTRACTION_PROMPT_REF, slot_extraction_instructions
from engine.models.tiers import Tier
from engine.nodes.extraction import extract_deterministic
from engine.nodes.output_schema import SchemaError, build_slot_model, output_value
from engine.nodes.ports import (
    NodeModelRequest,
    NoSlotValue,
    SlotExtraction,
    SlotValue,
    StructuredModels,
)

DETERMINISTIC_ONLY = frozenset({"none", "pattern"})
BOOL = "bool"


class ModelAssistedSlotExtractor:
    async def extract(
        self, slot: SlotSpec, turn: Turn, *, models: StructuredModels | None = None
    ) -> SlotExtraction:
        if models is None or slot.extract in DETERMINISTIC_ONLY:
            return extract_deterministic(slot, turn)
        deterministic = extract_deterministic(slot, turn)
        if slot.extract == "auto" and isinstance(deterministic, SlotValue):
            return deterministic
        text = (turn.text or "").strip()
        schema = build_slot_model(slot.type, {})
        if not text or isinstance(schema, SchemaError):
            return deterministic
        result = await models.structured(
            NodeModelRequest(
                tier=Tier.UNDERSTANDING,
                purpose=ModelPurpose.EXTRACT,
                prompt_ref=SLOT_EXTRACTION_PROMPT_REF,
                output_schema=schema,
                instructions=slot_extraction_instructions(
                    name=slot.name, slot_type=slot.type, pattern=slot.pattern
                ),
                context=(TextPart(text),),
            )
        )
        return slot_value_from_model(slot, turn, result, fallback=deterministic)


def slot_value_from_model[T: BaseModel](
    slot: SlotSpec, turn: Turn, result: ModelResult[T], *, fallback: SlotExtraction
) -> SlotExtraction:
    """The slot value in a model answer (`{found, value}`), normalized through the slot's
    pattern and type; a failed call yields `fallback` (the deterministic result)."""
    match result:
        case ModelFailure():
            return fallback
        case ModelSuccess(value=instance):
            answer = output_value(instance)
            if not isinstance(answer, dict) or answer.get("found") is not True:
                return NoSlotValue("the answer does not state the value")
            value = answer.get("value")
            if value is None:
                return NoSlotValue("the answer does not state the value")
            if slot.type.strip() == BOOL:
                return SlotValue(value) if isinstance(value, bool) else NoSlotValue("not a bool")
            return extract_deterministic(slot, Turn(id=turn.id, text=str(value)))
