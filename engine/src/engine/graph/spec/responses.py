"""`responses` and `prompts` (graph-format §8-§9)."""

from enum import StrEnum

from pydantic import Field, model_validator

from engine.graph.spec.common import SpecModel

type LocalizedText = dict[str, dict[str, str]]
"""language → channel (`default`, `whatsapp`, …) → template text."""

DEFAULT_CHANNEL_KEY = "default"
"""The channel key used when a response has no text for the conversation's channel."""


class ResponseMode(StrEnum):
    TEMPLATE = "TEMPLATE"
    LLM_PHRASED = "LLM_PHRASED"


class ResponseSpec(SpecModel):
    mode: ResponseMode
    text: LocalizedText | None = None
    instructions: str | None = None
    evidence: list[str] = Field(default_factory=list)
    fallback: LocalizedText | None = None
    attachments: str | None = Field(default=None, exclude_if=lambda expr: expr is None)

    @model_validator(mode="after")
    def _template_has_text(self) -> "ResponseSpec":
        if self.mode is ResponseMode.TEMPLATE and not self.text:
            raise ValueError("a TEMPLATE response needs 'text'")
        if self.attachments is not None and self.mode is not ResponseMode.TEMPLATE:
            raise ValueError("attachments require a TEMPLATE response")
        return self

    def templates(self) -> list[tuple[tuple[str, str, str], str]]:
        """Every template text with its path: (("text"|"fallback", language, channel), text)."""
        found: list[tuple[tuple[str, str, str], str]] = []
        for section, texts in (("text", self.text), ("fallback", self.fallback)):
            for language, channels in (texts or {}).items():
                for channel, body in channels.items():
                    found.append(((section, language, channel), body))
        return found
