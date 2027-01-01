"""The harness never traces: simulated worlds stay out of Langfuse whatever the developer's
environment says."""

import pytest

from engine.bootstrap import build_tracer
from engine.observability.tracing import NoOpTracer
from simulator.harness.config import HarnessConfig
from simulator.harness.engine import harness_settings


def test_harness_settings_force_tracing_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RE_TRACING__ENABLED", "true")
    monkeypatch.setenv("RE_TRACING__PUBLIC_KEY", "pk-lf-harness")
    monkeypatch.setenv("RE_TRACING__SECRET_KEY", "sk-lf-harness")
    monkeypatch.setenv("RE_TRACING__HOST", "http://127.0.0.1:9")

    settings = harness_settings(HarnessConfig(graph_under_test="g"))

    assert settings.tracing.enabled is False
    assert settings.tracing.active is False
    assert isinstance(build_tracer(settings.tracing), NoOpTracer)
