"""`POST /v1/builder/translate` with real Gemini (`make test-model`).

A fault acknowledgement goes to Hindi and Bengali through the builder API. Asserted on
outcomes, never on wording: both drafts come back, in the right script, with every
`{{ … }}` and `{% … %}` tag (filters and arguments included) exactly as sent.
"""

import re
from collections.abc import AsyncIterator

import httpx
import pytest

from engine.bootstrap import Container, build_builder_services, build_container, build_graph_loader
from engine.domain.clock import FrozenClock
from engine.domain.ids import UuidV7Generator
from engine.graph.registry import GraphRegistry
from engine.settings import Settings
from tests.builder.api.conftest import BASE, CLIENT_HEADERS, PREFIX, router_app
from tests.builder.checks.conftest import ScriptedChecker
from tests.conftest import make_settings
from tests.reserve.extension import install

pytestmark = pytest.mark.model

NODE_DOWN = (
    "Sorry that your node is down, {{ ctx.customer.name | title }}. We have registered your "
    "ticket {{ ctx.ticket.id }} on {{ ctx.ticket.raised_at | datetime('%d %b, %H:%M') }}."
    "{% if ctx.eta %} The node should be back by {{ ctx.eta }}.{% endif %}"
)
SHORT = "Your ticket {{ ctx.ticket.id }} is now closed. Thank you for your patience."
TAG = re.compile(r"\{\{.*?\}\}|\{%.*?%\}")
DEVANAGARI = re.compile(r"[ऀ-ॿ]")
BENGALI = re.compile(r"[ঀ-৿]")


@pytest.fixture
async def keyed(frozen_clock: FrozenClock, seeded_ids: UuidV7Generator) -> AsyncIterator[Container]:
    settings = make_settings().model_copy(update={"models": Settings().models})
    container = build_container(
        settings, clock=frozen_clock, ids=seeded_ids, persistence="memory", configure_logs=False
    )
    try:
        yield container
    finally:
        await container.aclose()


async def test_a_node_down_message_is_drafted_in_hindi_and_bengali_with_placeholders_kept(
    keyed: Container,
) -> None:
    registry = GraphRegistry()
    loader = build_graph_loader(keyed, registry, extension_hooks=[install])
    services = build_builder_services(
        keyed, registry, loader, checker=ScriptedChecker(), extension_hooks=[install]
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=router_app(services)),
        base_url=BASE,
        headers=CLIENT_HEADERS,
    ) as client:
        response = await client.post(
            f"{PREFIX}/translate",
            json={"texts": [NODE_DOWN, SHORT], "from": "en", "to": ["hi", "bn"]},
            timeout=120,
        )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["from"] == "en"
    assert body["problems"] == [], body["problems"]
    assert body["model"]
    for language, script in (("hi", DEVANAGARI), ("bn", BENGALI)):
        drafts = body["translations"][language]
        assert len(drafts) == 2
        for original, draft in zip((NODE_DOWN, SHORT), drafts, strict=True):
            assert draft is not None
            assert script.search(draft), f"{language}: {draft}"
            assert sorted(TAG.findall(draft)) == sorted(TAG.findall(original)), draft
            assert "<ph" not in draft


async def test_a_whole_graphs_messages_fit_the_output_budget(keyed: Container) -> None:
    """15 messages into two Indic languages in one call ran out of output
    tokens; the service now batches per language, so every draft comes back."""
    texts = [
        f"Message {n}: your ticket {{{{ ctx.ticket.id }}}} is being handled; we will update "
        f"you on {{{{ ctx.customer.phone }}}} as soon as the engineer reports back."
        for n in range(15)
    ]
    registry = GraphRegistry()
    loader = build_graph_loader(keyed, registry, extension_hooks=[install])
    services = build_builder_services(
        keyed, registry, loader, checker=ScriptedChecker(), extension_hooks=[install]
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=router_app(services)),
        base_url=BASE,
        headers=CLIENT_HEADERS,
    ) as client:
        response = await client.post(
            f"{PREFIX}/translate",
            json={"texts": texts, "from": "en", "to": ["hi", "bn"]},
            timeout=180,
        )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["problems"] == [], body["problems"]
    for language in ("hi", "bn"):
        drafts = body["translations"][language]
        assert len(drafts) == 15
        assert all(draft is not None and "{{ ctx.ticket.id }}" in draft for draft in drafts)
