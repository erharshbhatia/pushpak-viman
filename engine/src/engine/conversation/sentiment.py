"""Mood signals in a customer's message.

The one reading call proposes signals; this module applies the configured thresholds, counts
repeats within the conversation, and gives the tone hints for lines a model words. The rules
(`rules.py`) never see any of it, so a signal cannot change routing, facts, identity checks or
the emergency path. Signals, thresholds and hints are configuration
(`config/conversation/sentiment.yaml`).
"""

from collections.abc import Mapping
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field
from ruamel.yaml import YAML

from engine.conversation.reading import Reading
from engine.domain.sentiment import DetectedSignal, SentimentRecord

_INSTRUCTIONS = """
sentiment: usually empty. The moods this message itself clearly shows, in any language or script,
each with a confidence. It never changes or replaces another field: when
the message insults us, abusive is true whatever mood it shows.
"""
"""Kept short on purpose: a longer section made the reading of requests and answers worse."""


class SignalRule(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    means: str = Field(min_length=1)
    threshold: float = Field(ge=0.0, le=1.0)
    tone: str = Field(min_length=1)
    repeat_at: int | None = Field(default=None, ge=2)
    repeated_tone: str | None = None


class Sentiment(BaseModel):
    """The configured signals. With none (or `enabled: false`) nothing is asked or used."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    version: int = 0
    enabled: bool = True
    signals: dict[str, SignalRule] = Field(default_factory=dict)

    @property
    def names(self) -> tuple[str, ...]:
        return tuple(self.signals) if self.enabled else ()

    @property
    def instructions(self) -> str:
        """The section added to the reading prompt (empty when off)."""
        if not self.names:
            return ""
        lines = [f"- {name}: {self.signals[name].means}" for name in self.names]
        return _INSTRUCTIONS + "\n".join(lines) + "\n"

    @property
    def prompt_suffix(self) -> str:
        return f"+sentiment{self.version}" if self.names else ""

    def assess(self, reading: Reading, seen: Mapping[str, int]) -> SentimentRecord | None:
        """The proposed signals that reach their threshold; None when there is none. `seen`:
        how many earlier messages of this conversation showed each signal."""
        found: list[DetectedSignal] = []
        for name in self.names:
            rule = self.signals[name]
            confidence = max(
                (s.confidence for s in reading.sentiment if s.signal == name), default=None
            )
            if confidence is None or confidence < rule.threshold:
                continue
            repeated = rule.repeat_at is not None and seen.get(name, 0) + 1 >= rule.repeat_at
            found.append(DetectedSignal(signal=name, confidence=confidence, repeated=repeated))
        return SentimentRecord(config_version=self.version, signals=found) if found else None

    def tone(self, record: SentimentRecord | None) -> tuple[str, ...]:
        """How a line answering this message should sound (empty: as usual)."""
        hints: list[str] = []
        for found in record.signals if record is not None else ():
            if found.signal not in self.names:
                continue  # Recorded under an earlier configuration.
            rule = self.signals[found.signal]
            hints.append((found.repeated and rule.repeated_tone) or rule.tone)
        return tuple(hints)


def counted(seen: Mapping[str, int], record: SentimentRecord) -> dict[str, int]:
    """`seen` with this message's signals added."""
    return {**seen, **{f.signal: seen.get(f.signal, 0) + 1 for f in record.signals}}


def load_sentiment(path: Path) -> Sentiment:
    """Parse the configuration; raises on a malformed file (startup fault)."""
    return Sentiment.model_validate(YAML(typ="safe").load(path.read_text(encoding="utf-8")))
