"""Response composer: questions become choices bound to their node; phrased
messages keep their fallback without a phraser; evidence comes from render-time capture and
`tool_call` records."""

from datetime import UTC, datetime
from decimal import Decimal
from typing import cast
from uuid import UUID

import pytest
from pydantic import BaseModel

from engine.domain.outcome import (
    ChoiceOption,
    EvidenceItem,
    NeedInput,
    PhrasingInput,
    RenderedMessage,
)
from engine.domain.tool_call import ToolCallRecord, ToolCallStatus, ToolOpClass
from engine.domain.traversal import TraversalId
from engine.domain.values import encode_value
from engine.models.port import ModelClient, ModelFailure, ModelFailureKind, StructuredRequest
from engine.response.claims import ClaimRules
from engine.response.composer import (
    Composer,
    Phraser,
    PhrasingScope,
    digit_limit,
    evidence_bundle,
)
from engine.response.composer_types import ButtonPayload
from engine.response.evidence import ToolOutcomeStatus
from engine.response.tool_evidence import has_unresolved_write, tool_outcomes
from engine.response.validator import ResponseValidator

AT = datetime(2026, 9, 27, 9, 30, tzinfo=UTC)
TID = TraversalId(UUID(int=5))


async def test_question_options_become_choices_bound_to_the_node() -> None:
    question = NeedInput(
        node_id="confirm",
        node_type="CONFIRM",
        prompt=RenderedMessage(response_id="confirm", text="Pay with UPI?"),
        options=(ChoiceOption(id="yes", label="Yes"), ChoiceOption(id="no", label="No")),
        messages=(RenderedMessage(response_id="intro", text="Okay."),),
    )
    messages = await Composer(phraser=None).compose(
        TID, question, PhrasingScope(tenant_id="default", traversal_id=TID)
    )
    assert [m.text for m in messages] == ["Okay.", "Pay with UPI?"]
    payload = ButtonPayload.decode(messages[1].choices[0].payload)
    assert payload is not None
    assert (payload.traversal, payload.node_id, payload.option_id) == (TID, "confirm", "yes")


async def test_phrased_message_without_a_phraser_sends_its_fallback() -> None:
    message = RenderedMessage(
        response_id="explain",
        text="Fallback text.",
        mode="LLM_PHRASED",
        phrasing=PhrasingInput(graph="g@1", instructions="explain"),
    )
    question = NeedInput(
        node_id="n",
        node_type="CONFIRM",
        prompt=RenderedMessage(response_id="p", text="?"),
        messages=(message,),
    )
    composed = await Composer(phraser=None).compose(
        TID, question, PhrasingScope(tenant_id="default", traversal_id=TID)
    )
    assert composed[0].text == "Fallback text."


def test_evidence_bundle_keeps_values_and_provenance_and_drops_unknowns() -> None:
    phrasing = PhrasingInput(
        graph="g@1",
        instructions="x",
        evidence=(
            EvidenceItem(
                path="ctx.diff.units",
                value=encode_value(Decimal("600")),
                source="COMPUTED",
                observed_at=AT,
            ),
            EvidenceItem(path="ctx.missing", value=encode_value(None), source=None),
        ),
    )
    bundle = evidence_bundle(phrasing)
    assert [f.path for f in bundle.facts] == ["ctx.diff.units"]
    assert bundle.facts[0].value == Decimal("600")


def test_tool_call_records_map_to_outcomes_and_unresolved_writes() -> None:
    write = ToolCallRecord(
        tool_call_id=UUID(int=1),
        tenant_id="default",
        traversal_id=TID,
        visit_seq=3,
        node_id="create_order",
        operation="payments.create_order",
        op_class=ToolOpClass.WRITE_RECONCILABLE,
        idempotency_key="k",
        status=ToolCallStatus.UNKNOWN,
        request={},
        started_at=AT,
    )
    read = ToolCallRecord(
        tool_call_id=UUID(int=2),
        tenant_id="default",
        traversal_id=TID,
        visit_seq=4,
        node_id="status",
        operation="payments.get_status",
        op_class=ToolOpClass.READ,
        idempotency_key=None,
        status=ToolCallStatus.CONFIRMED,
        request={},
        started_at=AT,
        result=encode_value({"status": "PAID"}),
    )
    outcomes = tool_outcomes([write, read])
    assert [o.status for o in outcomes] == [ToolOutcomeStatus.UNKNOWN, ToolOutcomeStatus.CONFIRMED]
    assert outcomes[1].result == {"status": "PAID"}
    assert has_unresolved_write([write, read])
    assert not has_unresolved_write([read])


class _FailingClient:
    """A model transport that always fails (a typed failure, not a fake model's answer)."""

    capabilities = None

    async def structured(self, req: object) -> ModelFailure:
        return ModelFailure(kind=ModelFailureKind.UNAVAILABLE, detail="503")


async def test_phraser_sends_the_fallback_when_the_model_fails() -> None:
    message = RenderedMessage(
        response_id="explain",
        text="Fallback text.",
        mode="LLM_PHRASED",
        phrasing=PhrasingInput(graph="g@1", instructions="explain"),
    )
    phraser = Phraser(cast(ModelClient, _FailingClient()), ResponseValidator(ClaimRules()))
    text = await phraser.phrase(message, PhrasingScope(tenant_id="default", traversal_id=TID))
    assert text == "Fallback text."


async def test_a_tone_hint_reaches_the_phrasing_prompt_and_its_prompt_ref() -> None:
    class Recording(_FailingClient):
        def __init__(self) -> None:
            self.sent: list[StructuredRequest[BaseModel]] = []

        async def structured(self, req: object) -> ModelFailure:
            self.sent.append(cast(StructuredRequest[BaseModel], req))
            return await super().structured(req)

    client = Recording()
    phraser = Phraser(cast(ModelClient, client), ResponseValidator(ClaimRules()))
    message = RenderedMessage(
        response_id="explain",
        text="Fallback text.",
        mode="LLM_PHRASED",
        phrasing=PhrasingInput(graph="g@1", instructions="explain"),
    )
    for tone in ((), ("Stay calm.",)):
        await phraser.phrase(
            message, PhrasingScope(tenant_id="default", traversal_id=TID, tone=tone)
        )
    plain, toned = client.sent
    assert plain.scope.prompt_ref == "g@1:explain"
    assert toned.scope.prompt_ref == "g@1:explain+tone1"
    assert toned.instructions.startswith(plain.instructions)
    assert "Stay calm." in toned.instructions


@pytest.mark.parametrize(
    ("pattern", "limit"),
    [
        ("^[0-9]{11}$", 11),
        ("^(?:[6-9][0-9]{9}|[0-9]{11})$", 11),
        ("^[0-9]{4,6}$", 6),
        ("^[0-9]{4}-[0-9]{2}$", None),
        ("^[0-9]+$", None),
        ("^(?:[6-9][0-9]{9}|[^\\s@]+@[^\\s@]+)$", None),
        ("(?s)^.+$", None),
        (None, None),
    ],
)
def test_digit_limit_is_known_only_for_digit_only_bounded_patterns(
    pattern: str | None, limit: int | None
) -> None:
    assert digit_limit(pattern) == limit
