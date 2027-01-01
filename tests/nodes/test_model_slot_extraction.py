"""Model-assisted `COLLECT` slot extraction: mode rules and answer normalization.

Model answers are constructed as values and passed to `slot_value_from_model`; nothing here
fakes a model. The live path is in `tests/models/test_ai_nodes_live.py`.
"""

from decimal import Decimal
from uuid import UUID

import pytest
from pydantic import BaseModel

from engine.domain.turn import Turn, TurnId
from engine.graph.spec.nodes.collect import SlotSpec
from engine.models.port import ModelFailure, ModelFailureKind, ModelResult, ModelSuccess, Usage
from engine.nodes.model_slot_extraction import ModelAssistedSlotExtractor, slot_value_from_model
from engine.nodes.output_schema import SchemaError, build_slot_model
from engine.nodes.ports import NodeModelRequest, NoSlotValue, SlotExtraction, SlotValue

TURN = Turn(
    id=TurnId(UUID(int=7)), text="my id is one zero two three four five six seven eight nine"
)
ID_SLOT = SlotSpec.model_validate(
    {"name": "id_value", "type": "string", "extract": "auto", "pattern": r"\d{9,11}"}
)


def answer(slot_type: str, data: dict[str, object]) -> ModelSuccess[BaseModel]:
    schema = build_slot_model(slot_type, {})
    assert not isinstance(schema, SchemaError)
    return ModelSuccess(
        value=schema.model_validate(data), usage=Usage(), model_id="m", finish_reason="STOP"
    )


def slot(slot_type: str, extract: str = "model", pattern: str | None = None) -> SlotSpec:
    return SlotSpec.model_validate(
        {"name": "s", "type": slot_type, "extract": extract, "pattern": pattern}
    )


FALLBACK = NoSlotValue("deterministic found nothing")


@pytest.mark.parametrize(
    ("spec", "data", "expected"),
    [
        (ID_SLOT, {"found": True, "value": "1023456789"}, SlotValue("1023456789")),
        # The slot pattern still applies to what the model proposes.
        (ID_SLOT, {"found": True, "value": "id 1023456789."}, SlotValue("1023456789")),
        (ID_SLOT, {"found": True, "value": "12"}, NoSlotValue("x")),
        (slot("int"), {"found": True, "value": 42}, SlotValue(42)),
        (slot("decimal"), {"found": True, "value": 12.5}, SlotValue(Decimal("12.5"))),
        (slot("bool"), {"found": True, "value": False}, SlotValue(False)),
        (slot("enum[HOME, BUSINESS]"), {"found": True, "value": "BUSINESS"}, SlotValue("BUSINESS")),
        (slot("int"), {"found": False, "value": None}, NoSlotValue("x")),
        (slot("int"), {"found": True, "value": None}, NoSlotValue("x")),
        (slot("int"), {"found": False, "value": 3}, NoSlotValue("x")),
    ],
)
def test_model_answers_are_normalized_through_the_slot(
    spec: SlotSpec, data: dict[str, object], expected: SlotExtraction
) -> None:
    result = slot_value_from_model(spec, TURN, answer(spec.type, data), fallback=FALLBACK)
    if isinstance(expected, SlotValue):
        assert result == expected
    else:
        assert isinstance(result, NoSlotValue)


def test_a_failed_model_call_yields_the_deterministic_result() -> None:
    failure = ModelFailure(kind=ModelFailureKind.UNAVAILABLE, detail="503")
    deterministic = SlotValue("typed text")
    assert slot_value_from_model(slot("string"), TURN, failure, fallback=deterministic) is (
        deterministic
    )


class NeverCalled:
    """A guard, not a model: any model call from these paths is a bug."""

    @property
    def tiers(self) -> frozenset[str]:
        return frozenset()

    async def structured[T: BaseModel](self, request: NodeModelRequest[T]) -> ModelResult[T]:
        raise AssertionError("the model must not be called on this path")


@pytest.mark.parametrize(
    ("spec", "text", "expected"),
    [
        (ID_SLOT, "it is 1023456789", SlotValue("1023456789")),  # auto: deterministic wins
        (slot("string", "none"), "anything at all", SlotValue("anything at all")),
        (slot("int", "pattern", r"\d+"), "no digits", None),
        (slot("int"), "", None),  # nothing to send
        (slot("vendor.Account"), "text", SlotValue("text")),  # no schema: deterministic
    ],
)
async def test_paths_that_never_call_the_model(
    spec: SlotSpec, text: str, expected: SlotValue | None
) -> None:
    turn = Turn(id=TurnId(UUID(int=8)), text=text)
    result = await ModelAssistedSlotExtractor().extract(spec, turn, models=NeverCalled())
    if expected is None:
        assert isinstance(result, NoSlotValue)
    else:
        assert result == expected


async def test_without_model_access_every_mode_is_deterministic() -> None:
    result = await ModelAssistedSlotExtractor().extract(slot("int"), TURN, models=None)
    assert isinstance(result, NoSlotValue)
