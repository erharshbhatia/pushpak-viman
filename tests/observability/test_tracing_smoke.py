"""Smoke: a real Langfuse tracer pointed at an unreachable host, built from `RE_TRACING__*`
environment, does not disturb a turn or shutdown."""

import time

import pytest

from engine.bootstrap import build_tracer
from engine.domain.clock import FrozenClock
from engine.domain.ids import IdGenerator
from engine.observability.langfuse_tracer import LangfuseTracer
from engine.settings import Settings
from tests.conversation.harness import chat_harness


async def test_turns_succeed_with_tracing_on_and_the_exporter_unreachable(
    frozen_clock: FrozenClock, seeded_ids: IdGenerator, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("RE_TRACING__ENABLED", "true")
    monkeypatch.setenv("RE_TRACING__PUBLIC_KEY", "pk-lf-smoke-unreachable")
    monkeypatch.setenv("RE_TRACING__SECRET_KEY", "sk-lf-dummy")
    monkeypatch.setenv("RE_TRACING__HOST", "http://127.0.0.1:9")
    tracer = build_tracer(Settings().tracing, tenant_id="smoke")
    assert isinstance(tracer, LangfuseTracer)

    async with chat_harness(frozen_clock, seeded_ids, tracer=tracer) as chat:
        await chat.start()
        reply = await chat.say("menu")
        assert reply.messages

    started = time.monotonic()
    await tracer.aclose()
    assert time.monotonic() - started < 15
