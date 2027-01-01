"""Model tiers: tier name → model id, thinking, temperature, limits, safety.

Built from `ModelSettings` in bootstrap; adapters receive a `TierTable` and never read settings.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Literal

type ThinkingLevel = Literal["minimal", "low", "medium", "high"]
type SafetyThreshold = Literal[
    "BLOCK_NONE", "BLOCK_ONLY_HIGH", "BLOCK_MEDIUM_AND_ABOVE", "BLOCK_LOW_AND_ABOVE"
]


class Tier(StrEnum):
    UNDERSTANDING = "understanding"
    BINDING = "binding"
    """The binding agent alone: a fast model, separate from text `EXTRACT`."""
    VISION = "vision"
    REASONING = "reasoning"
    SPEAKING = "speaking"
    """The speaking step alone: a reply said in the customer's language. Its own
    tier, so retuning the reading model never changes it, and its output budget fits Indic
    scripts."""


@dataclass(frozen=True, slots=True, kw_only=True)
class TierConfig:
    tier: Tier
    model_id: str
    thinking_level: ThinkingLevel | None
    temperature: float
    max_output_tokens: int
    timeout_s: float
    safety_threshold: SafetyThreshold


type TierTable = Mapping[Tier, TierConfig]

type ModelChain = tuple[TierConfig, ...]
"""Models tried in order for one call: the tier's primary model first, then its
configured fallbacks. Built in bootstrap from settings."""


def require_tier(tiers: TierTable, tier: Tier) -> TierConfig:
    """The config for `tier`; a missing tier is a wiring bug, so it raises `KeyError`."""
    try:
        return tiers[tier]
    except KeyError:
        raise KeyError(f"model tier {tier.value!r} is not configured") from None
