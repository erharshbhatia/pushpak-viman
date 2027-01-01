"""The response composer: a traversal outcome → channel-neutral `OutboundMessage`s.

- Every outcome's `messages` are sent in order. `TEMPLATE` text is used as rendered;
  `LLM_PHRASED` messages are phrased by the model on the `reasoning` tier from the evidence
  captured at render time, checked by the deterministic validator, and replaced by the
  rendered fallback on any failure.
- A `NeedInput` adds its question, with its options as choices carrying `ButtonPayload`s
  (traversal + node + option), so a tap binds without a model (Layer 1).
"""

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict, Field

from engine.domain.facts import FactSource, Provenance
from engine.domain.outcome import NeedInput, PhrasingInput, RenderedMessage, TraversalOutcome
from engine.domain.traversal import TraversalId
from engine.domain.values import decode_value
from engine.expr.unknown import Unknown
from engine.models.port import (
    ModelCallScope,
    ModelClient,
    ModelFailure,
    ModelPurpose,
    StructuredRequest,
    TextPart,
)
from engine.models.prompts import ENGINE_SYSTEM_PROMPT
from engine.models.tiers import Tier
from engine.observability.logging import get_logger
from engine.response.composer_types import ButtonPayload, Choice, OutboundMessage
from engine.response.evidence import EvidenceBundle, EvidenceFact, ToolOutcome
from engine.response.tone import TONE_SUFFIX, tone_section
from engine.response.validator import ResponseValidator

log = get_logger(__name__)

PHRASING_RULES = """\
Write the customer-facing message the instructions ask for, in plain English, using only the
facts in the evidence JSON. Never add a number, date, amount, or identifier that is not in the
evidence. Never say an action succeeded unless a confirmed outcome in the evidence shows it.
Keep it short."""


class PhrasedText(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    text: str = Field(min_length=1, max_length=1200)


@dataclass(frozen=True, slots=True, kw_only=True)
class PhrasingScope:
    tenant_id: str
    traversal_id: TraversalId
    tool_outcomes: tuple[ToolOutcome, ...] = ()
    tone: tuple[str, ...] = ()
    """Configured hints on how to sound; the validator checks the text as always."""


class Phraser:
    """Phrases `LLM_PHRASED` messages; the validator decides whether the text may be sent."""

    def __init__(self, client: ModelClient, validator: ResponseValidator) -> None:
        self._client = client
        self._validator = validator

    async def phrase(self, message: RenderedMessage, scope: PhrasingScope) -> str:
        """The phrased text if it passes the validator, else the rendered fallback."""
        phrasing = message.phrasing
        if phrasing is None:
            return message.text
        bundle = evidence_bundle(phrasing, scope.tool_outcomes)
        result = await self._client.structured(
            StructuredRequest(
                tier=Tier.REASONING,
                output_schema=PhrasedText,
                instructions=f"{PHRASING_RULES}\n\nInstructions:\n{phrasing.instructions}"
                + tone_section(scope.tone),
                context=[TextPart(json.dumps(bundle.as_payload(), ensure_ascii=False))],
                scope=ModelCallScope(
                    tenant_id=scope.tenant_id,
                    purpose=ModelPurpose.PHRASING,
                    prompt_ref=f"{phrasing.graph}:{message.response_id}"
                    + (TONE_SUFFIX if scope.tone else ""),
                    traversal_id=scope.traversal_id,
                ),
                system_prompt=ENGINE_SYSTEM_PROMPT,
            )
        )
        if isinstance(result, ModelFailure):
            log.warning("phrasing.failed", response_id=message.response_id, kind=result.kind)
            return message.text
        report = self._validator.validate(result.value.text, bundle)
        if not report.is_valid:
            log.info(
                "phrasing.rejected", response_id=message.response_id, problems=report.summary()
            )
            return message.text
        return result.value.text


def evidence_bundle(
    phrasing: PhrasingInput, tool_outcomes: Sequence[ToolOutcome] = ()
) -> EvidenceBundle:
    """The bundle a phrased message may state: its captured evidence + tool outcomes."""
    facts = []
    for item in phrasing.evidence:
        value = decode_value(item.value)
        if isinstance(value, Unknown) or item.observed_at is None:
            continue
        source = FactSource(item.source) if item.source else FactSource.COMPUTED
        provenance = Provenance(
            source=source, observed_at=item.observed_at, tool_call_id=item.tool_call_id
        )
        facts.append(EvidenceFact(path=item.path, value=value, provenance=provenance))
    return EvidenceBundle(facts=tuple(facts), tool_outcomes=tuple(tool_outcomes))


class Composer:
    def __init__(self, phraser: Phraser | None) -> None:
        self._phraser = phraser

    async def compose(
        self, traversal_id: TraversalId, outcome: TraversalOutcome, scope: PhrasingScope
    ) -> list[OutboundMessage]:
        """The outcome's messages (phrased where declared), then its question, if any."""
        composed = [await self._message(m, scope) for m in outcome.messages]
        if isinstance(outcome, NeedInput):
            composed.append(question_message(traversal_id, outcome))
        return composed

    async def _message(self, message: RenderedMessage, scope: PhrasingScope) -> OutboundMessage:
        text = message.text
        # A keyed message was enqueued with its visit's checkpoint, without a model
        # call; phrasing it now would change what the sync reply says from what is delivered.
        if (
            message.mode == "LLM_PHRASED"
            and self._phraser is not None
            and message.delivery_key is None
        ):
            text = await self._phraser.phrase(message, scope)
        return outbound_message(message, text)


def outbound_message(message: RenderedMessage, text: str | None = None) -> OutboundMessage:
    """A rendered message as it is sent: its fallback text (or `text`), keyed for the outbox."""
    return OutboundMessage(
        text=message.text if text is None else text,
        response_id=message.response_id,
        delivery_key=message.delivery_key,
        attachments=message.attachments,
        voice_transfer_to=message.voice_transfer_to,
        voice_transfer_turn_id=message.voice_transfer_turn_id,
    )


def question_message(
    traversal_id: TraversalId, question: NeedInput, *, prefix: str | None = None
) -> OutboundMessage:
    """A pending question as a message; each option is a choice bound to its node."""
    choices = tuple(
        Choice(
            label=option.label,
            description=option.description,
            payload=ButtonPayload(
                traversal_id=traversal_id, node_id=question.node_id, option_id=option.id
            ).encode(),
        )
        for option in question.options
    )
    text = question.prompt.text if prefix is None else f"{prefix}\n{question.prompt.text}"
    return OutboundMessage(
        text=text,
        choices=choices,
        response_id=question.prompt.response_id,
        attachments=question.prompt.attachments,
        digits=None if question.slot is None else digit_limit(question.slot.pattern),
    )


_DIGIT_RUN = re.compile(r"(?:\[0-9\]|\[[0-9]-[0-9]\]|\\d)(?:\{(\d+)(?:,(\d+))?\})?")


def digit_limit(pattern: str | None) -> int | None:
    """The longest answer a slot pattern allows when it allows digits only (`^[0-9]{11}$`,
    `^(?:[6-9][0-9]{9}|[0-9]{11})$`), else None. Unbounded or mixed patterns give None."""
    if not pattern:
        return None
    body = pattern.strip().removeprefix("^").removesuffix("$")
    if body.startswith("(?:") and body.endswith(")"):
        body = body[3:-1]
    longest = 0
    for alternative in body.split("|"):
        length, position = 0, 0
        while position < len(alternative):
            run = _DIGIT_RUN.match(alternative, position)
            if run is None:
                return None
            least, most = run.group(1), run.group(2)
            length += int(most or least or 1)
            position = run.end()
        if length == 0:
            return None
        longest = max(longest, length)
    return longest
