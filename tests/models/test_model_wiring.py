"""Model settings and bootstrap wiring: tiers, budgets, lazy adapters, no key needed."""

import pytest

from engine.bootstrap import (
    build_container,
    build_model_chain,
    build_second_reading,
    build_tier_table,
)
from engine.models.adk_agent_runner import AdkAgentRunner
from engine.models.genai_client import GenAIModelClient
from engine.models.tiers import Tier
from engine.settings import Settings
from tests.conftest import make_settings


def test_defaults_pin_flash_and_pro_class_tiers_with_block_only_high() -> None:
    models = Settings(_env_file=None).models

    assert models.understanding.model_id == "gemini-3.8-flash"
    assert models.vision.model_id == "gemini-3.8-flash"
    assert models.reasoning.model_id == "gemini-3.1-pro-preview"
    for tier in (models.understanding, models.binding, models.vision, models.reasoning):
        assert tier.temperature == 0.0
        assert tier.safety_threshold == "BLOCK_ONLY_HIGH"


def test_reading_budget_leaves_a_second_attempt_its_time_after_a_slow_primary() -> None:
    # 8 s for the whole chain, the primary capped at 3 s, no attempt
    # under 0.8 s, one submit plus one corrected call per attempt.
    budget = Settings(_env_file=None).models.reading

    assert budget.timeout_s == 8.0
    assert budget.primary_attempt_s == 3.0
    assert budget.min_attempt_s == 0.8
    assert budget.max_model_calls == 2


def test_the_deeper_reading_is_the_binding_model_alone_with_room_to_think() -> None:
    # Medium thinking, and an output cap above the binding tier's 2048, which
    # medium thinking used up (TRUNCATED) in the 20-run evals.
    models = Settings(_env_file=None).models
    chain, budget = build_second_reading(models)

    assert len(chain) == 1
    assert chain[0].model_id == models.binding.model_id
    assert chain[0].thinking_level == "medium"
    assert chain[0].max_output_tokens == 8192
    assert budget.timeout_s == 8.0


def test_model_chain_tries_the_binding_model_once_more_by_default() -> None:
    # A slow or failed call is asked again; the other Flash models were slower.
    chain = build_model_chain(Settings(_env_file=None).models)

    assert [model.model_id for model in chain] == ["gemini-3.5-flash-lite"] * 2
    assert {model.tier for model in chain} == {Tier.BINDING}


def test_the_default_second_attempt_follows_the_binding_model_that_is_set(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("RE_MODELS__BINDING__MODEL_ID", "other-model")
    monkeypatch.setenv("RE_MODELS__BINDING__THINKING_LEVEL", "minimal")
    chain = build_model_chain(Settings(_env_file=None).models)
    assert [(m.model_id, m.thinking_level) for m in chain] == [("other-model", "minimal")] * 2

    monkeypatch.setenv("RE_MODELS__BINDING_FALLBACKS", "[]")
    assert len(build_model_chain(Settings(_env_file=None).models)) == 1


def test_fallback_models_follow_the_primary_in_order_and_inherit_its_limits(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(
        "RE_MODELS__BINDING_FALLBACKS",
        '[{"model_id": "fallback-a"}, {"model_id": "fallback-b", "thinking_level": "minimal"}]',
    )
    chain = build_model_chain(Settings(_env_file=None).models)

    assert [model.model_id for model in chain] == [
        "gemini-3.5-flash-lite",
        "fallback-a",
        "fallback-b",
    ]
    assert chain[2].thinking_level == "minimal"
    assert {model.tier for model in chain} == {Tier.BINDING}
    assert {model.max_output_tokens for model in chain} == {chain[0].max_output_tokens}


def test_binding_tier_is_flash_lite_at_low_thinking() -> None:
    # Its own tier, so text EXTRACT keeps the understanding model.
    models = Settings(_env_file=None).models

    assert models.binding.model_id == "gemini-3.5-flash-lite"
    assert models.binding.thinking_level == "low"
    assert models.understanding.model_id == "gemini-3.8-flash"


def test_tier_values_are_overridable_by_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RE_MODELS__REASONING__MODEL_ID", "gemini-other-pro")
    monkeypatch.setenv("RE_MODELS__READING__TIMEOUT_S", "4.5")
    monkeypatch.setenv("RE_MODELS__BINDING__MODEL_ID", "gemini-other-lite")
    monkeypatch.setenv("GOOGLE_API_KEY", "k")

    models = Settings(_env_file=None).models

    assert models.reasoning.model_id == "gemini-other-pro"
    assert models.reasoning.max_output_tokens == 8192
    assert models.reading.timeout_s == 4.5
    assert models.binding.model_id == "gemini-other-lite"
    assert models.google_api_key is not None


def test_tier_table_covers_every_tier() -> None:
    table = build_tier_table(Settings(_env_file=None).models)

    assert set(table) == set(Tier)
    assert table[Tier.UNDERSTANDING].thinking_level == "low"
    assert table[Tier.BINDING].model_id == "gemini-3.5-flash-lite"
    assert table[Tier.REASONING].model_id == "gemini-3.1-pro-preview"


def test_container_builds_without_api_key_and_adapters_are_lazy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    container = build_container(make_settings(), persistence="memory")

    client = container.models.client
    runner = container.models.agent_runner

    assert isinstance(client, GenAIModelClient)
    assert isinstance(runner, AdkAgentRunner)
    assert container.models.client is client
    assert container.models.agent_runner is runner


async def test_container_close_closes_built_model_clients(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    untouched = build_container(make_settings(), persistence="memory")
    used = build_container(make_settings(), persistence="memory")
    _ = used.models.agent_runner

    await untouched.aclose()
    await used.aclose()


def test_speaking_has_its_own_flash_lite_tier_with_room_for_indic_output(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Retuning the reading model (`binding`) must not change the speaking step.
    table = build_tier_table(Settings(_env_file=None).models)
    assert table[Tier.SPEAKING].model_id == "gemini-3.5-flash-lite"
    assert table[Tier.SPEAKING].thinking_level == "low"
    assert table[Tier.SPEAKING].max_output_tokens == 4096
    # The cap of any one attempt; a phone call asks for 3 s of it.
    assert table[Tier.SPEAKING].timeout_s == 4.0

    monkeypatch.setenv("RE_MODELS__BINDING__MODEL_ID", "gemini-other-lite")
    monkeypatch.setenv("RE_MODELS__SPEAKING__MAX_OUTPUT_TOKENS", "2000")
    changed = build_tier_table(Settings(_env_file=None).models)
    assert changed[Tier.SPEAKING].model_id == "gemini-3.5-flash-lite"
    assert changed[Tier.SPEAKING].max_output_tokens == 2000
