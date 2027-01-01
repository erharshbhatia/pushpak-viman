"""A reply that does not fit the pending question, offered a value given earlier only when it
points to it, on real Gemini.

Marked `model`: needs GOOGLE_API_KEY. The pending question asks for an identifier of a declared
form; earlier in the chat the customer gave a mobile number at another workflow's question. A
reply that points to that value is offered it keep-or-change; a reply that asks something else
is not (the question is asked again as today). The production placement reading, its chain
and its limits are used; outcomes are asserted, never wording.
"""

from uuid import UUID

import pytest

from engine.bootstrap import build_model_chain, build_tier_table
from engine.conversation.given_offer import GivenOffer, OfferScope
from engine.conversation.given_values import GivenValue, value_form
from engine.conversation.placement import ModelPlacer
from engine.domain.clock import SystemClock
from engine.domain.conversation import ConfirmedCustomer
from engine.graph.analysis.question_map import MapQuestion, WorkflowMap
from engine.graph.compiled import GraphRef
from engine.models.adk_agent_runner import AdkAgentRunner
from engine.models.audit import NoOpModelCallRecorder
from engine.models.genai_client import GenAIModelClient
from engine.settings import Settings
from tests.persistence.contracts.builders import AT

pytestmark = pytest.mark.model

REF = GraphRef("lookup", 1)
QUESTION = MapQuestion(
    key="lookup/ask_identifier",
    graph=REF,
    node_id="ask_identifier",
    node_type="COLLECT",
    prompt="To find the right account, please enter its registered 10-digit mobile number.",
    slot_type="string",
    slot_pattern=r"^[0-9]{10}$",
    save_as="ctx.identifier",
    customer=True,
    pii=True,
)
MAP = WorkflowMap(root=REF, questions=(QUESTION,))
GIVEN = GivenValue(
    id="g1",
    value="5550000001",
    form=value_form("5550000001"),
    slot_type="string",
    source="visit/ask_mobile",
    asks="Please enter your registered mobile number.",
    describe="the customer's registered mobile number",
    pii=True,
    observed_at=AT,
    traversal_id=UUID(int=2),
    objective=UUID(int=12),
)
POINTING = [
    "take the number from before",
    "it has not changed since last time",
    "you've got it from me already",
]
ELSEWHERE = ["why do you ask?", "which data centre is closest"]


class Remembered:
    async def recall(
        self, conversation_id: UUID, *, confirmed: ConfirmedCustomer | None
    ) -> tuple[GivenValue, ...]:
        return (GIVEN,)


def _offer() -> GivenOffer:
    settings = Settings()
    tiers = build_tier_table(settings.models)
    recorder, clock = NoOpModelCallRecorder(), SystemClock()
    key = settings.models.google_api_key
    client = GenAIModelClient(api_key=key, tiers=tiers, recorder=recorder, clock=clock)
    runner = AdkAgentRunner(
        api_key=key, tiers=tiers, fallback=client, recorder=recorder, clock=clock
    )
    placer = ModelPlacer(runner, chain=build_model_chain(settings.models), clock=clock)
    return GivenOffer(
        given=Remembered(),
        placer=placer,
        maps=lambda ref: MAP,
        tenant_id="default",
        timeout_s=settings.conversation.placement.start_timeout_s,
    )


async def _offered(offer: GivenOffer, text: str) -> bool:
    scope = OfferScope(conversation_id=UUID(int=1), turn_id=UUID(int=3), confirmed=None, text=text)
    record = await offer.at_question(
        scope,
        graph="lookup@1",
        node_id="ask_identifier",
        run=UUID(int=4),
        objective=UUID(int=14),
        trigger="unfit",
    )
    return record is not None


@pytest.mark.parametrize("text", POINTING)
async def test_a_reply_pointing_to_the_earlier_value_is_offered_it(text: str) -> None:
    assert await _offered(_offer(), text)


@pytest.mark.parametrize("text", ELSEWHERE)
async def test_a_reply_about_something_else_is_not_offered_it(text: str) -> None:
    assert not await _offered(_offer(), text)
