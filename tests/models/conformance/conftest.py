"""Live conformance fixtures: the real Gemini adapters built from `Settings()`.

Tests here are marked `model`; `tests.model_guard` fails them (never skips) without
GOOGLE_API_KEY. They assert on outcomes, never wording.
"""

from collections.abc import AsyncIterator

import pytest

from engine.bootstrap import build_tier_table
from engine.domain.clock import SystemClock
from engine.models.adk_agent_runner import AdkAgentRunner
from engine.models.audit import ModelCallRecord
from engine.models.genai_client import GenAIModelClient
from engine.settings import Settings


class CollectingRecorder:
    """Keeps audit records in memory so tests can check what would be stored."""

    def __init__(self) -> None:
        self.records: list[ModelCallRecord] = []

    async def record(self, record: ModelCallRecord) -> None:
        self.records.append(record)


@pytest.fixture
def recorder() -> CollectingRecorder:
    return CollectingRecorder()


@pytest.fixture
def settings() -> Settings:
    return Settings()


@pytest.fixture
async def model_client(
    settings: Settings, recorder: CollectingRecorder
) -> AsyncIterator[GenAIModelClient]:
    client = GenAIModelClient(
        api_key=settings.models.google_api_key,
        tiers=build_tier_table(settings.models),
        recorder=recorder,
        clock=SystemClock(),
    )
    yield client
    # Close the HTTP pool inside the test's event loop (else: unclosed transport warnings).
    await client.aclose()


@pytest.fixture
async def agent_runner(
    settings: Settings, recorder: CollectingRecorder, model_client: GenAIModelClient
) -> AsyncIterator[AdkAgentRunner]:
    runner = AdkAgentRunner(
        api_key=settings.models.google_api_key,
        tiers=build_tier_table(settings.models),
        fallback=model_client,
        recorder=recorder,
        clock=SystemClock(),
    )
    yield runner
    await runner.aclose()
