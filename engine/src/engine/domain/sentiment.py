"""The mood signals recorded with a turn: signal names and confidences, never text.

Stored as `turn.understanding.sentiment`, read back for the tone of a reply, for the mood line
a person sees when they take over, and for the export. Pure data.
"""

from collections.abc import Iterable, Mapping

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from engine.domain.values import JsonValue


class DetectedSignal(BaseModel):
    """One signal the code accepted: at or above its configured threshold."""

    model_config = ConfigDict(frozen=True, extra="ignore")

    signal: str
    confidence: float
    repeated: bool = False
    """Seen in at least the configured number of messages of this conversation."""


class SentimentRecord(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")

    config_version: int
    signals: list[DetectedSignal] = Field(min_length=1)

    @classmethod
    def of(cls, understanding: Mapping[str, JsonValue] | None) -> "SentimentRecord | None":
        """The record of a stored turn, or None (absent or unreadable: never raises)."""
        stored = understanding.get("sentiment") if understanding else None
        if stored is None:
            return None
        try:
            return cls.model_validate(stored)
        except ValidationError:
            return None


def mood_line(records: Iterable[SentimentRecord | None]) -> str | None:
    """A short line for the person taking over, such as `frustration (repeated), dispute`;
    None when no message showed a signal."""
    repeated: dict[str, bool] = {}
    for record in records:
        for found in record.signals if record is not None else ():
            repeated[found.signal] = repeated.get(found.signal, False) or found.repeated
    if not repeated:
        return None
    return ", ".join(f"{name} (repeated)" if again else name for name, again in repeated.items())
