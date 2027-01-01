"""The guardrail rules an Admin edits, as a connector hands them over."""

from collections.abc import Awaitable, Callable
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator


class RestrictedTopic(BaseModel):
    """A topic the assistant politely declines."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    means: str = Field(min_length=1)
    """What counts and what does not, for the reading model."""
    reply: str = Field(min_length=1)


class GuardrailRules(BaseModel):
    """The editable part of the guardrail policy: what is declined and in which words."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    language: str
    version: int = Field(ge=1)
    topics: tuple[RestrictedTopic, ...] = ()
    abuse_reply: str = Field(min_length=1)

    @model_validator(mode="after")
    def _unique_topics(self) -> Self:
        ids = [t.id for t in self.topics]
        if len(ids) != len(set(ids)):
            raise ValueError(f"guardrail ids are not unique: {ids}")
        return self


type GuardrailRulesSource = Callable[[], Awaitable[GuardrailRules]]
"""Fetches the live rules; raises when they can't be had or are not valid."""
