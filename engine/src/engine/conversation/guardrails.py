"""The tenant's guardrail policy, from `config/guardrails/policy.<lang>.yaml`;
while running, `LiveGuardrails` takes newer rules from a connector.

The reading model proposes (`Reading.restricted`, a listed topic id, and `Reading.abusive`),
`rules.decide` decides, and the replies are the policy's own words. `clean` is the last check of
a reply's text before it is stored for delivery: it needs no model and never fails a reply.
"""

import asyncio
import re
from pathlib import Path
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator
from ruamel.yaml import YAML

from engine.domain.guardrails import GuardrailRules, GuardrailRulesSource
from engine.observability.logging import get_logger

log = get_logger(__name__)


class NeverSend(BaseModel):
    """A shape of text that is replaced in every reply."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    pattern: re.Pattern[str]
    replace_with: str = Field(min_length=1)


class GuardrailPolicy(GuardrailRules):
    """The rules plus what no reply may carry, which only the file sets."""

    never_send: tuple[NeverSend, ...] = ()

    @model_validator(mode="after")
    def _unique_never_send(self) -> Self:
        ids = [n.id for n in self.never_send]
        if len(ids) != len(set(ids)):
            raise ValueError(f"guardrail ids are not unique: {ids}")
        return self

    @property
    def topic_meanings(self) -> dict[str, str]:
        return {t.id: t.means for t in self.topics}

    def reply_for(self, topic: str) -> str | None:
        """The topic's reply (None: the policy no longer lists it)."""
        return next((t.reply for t in self.topics if t.id == topic), None)

    def clean(self, text: str) -> tuple[str, dict[str, int]]:
        """`text` without anything `never_send` lists, and how often each entry matched. Logs
        which entry matched, never the text."""
        hidden: dict[str, int] = {}
        for entry in self.never_send:
            text, found = entry.pattern.subn(entry.replace_with, text)
            if found:
                hidden[entry.id] = found
                log.warning("guardrail.reply_cleaned", entry=entry.id, count=found)
        return text, hidden


def load_guardrails(path: Path) -> GuardrailPolicy:
    """Raises on a missing or malformed file (a startup fault)."""
    return GuardrailPolicy.model_validate(YAML(typ="safe").load(path.read_text(encoding="utf-8")))


class LiveGuardrails:
    """The policy in force. It starts as the file's; `refresh` swaps in newer rules whole. A turn
    takes `current` once, so one message is read, decided and answered by one policy."""

    def __init__(self, policy: GuardrailPolicy) -> None:
        self.current = policy

    async def refresh(self, source: GuardrailRulesSource, *, timeout_s: float) -> None:
        """Take the source's rules; on any fault, or rules in another language, keep the current
        ones."""
        try:
            async with asyncio.timeout(timeout_s):
                rules = await source()
        except Exception as error:
            log.warning(
                "guardrail.refresh_failed",
                error=type(error).__name__,
                version=self.current.version,
            )
            return
        current = self.current
        if rules.language != current.language:
            log.warning("guardrail.refresh_failed", error="language", version=current.version)
            return
        fresh = current.model_copy(
            update={
                "version": rules.version,
                "topics": rules.topics,
                "abuse_reply": rules.abuse_reply,
            }
        )
        if fresh != current:
            self.current = fresh
            log.info("guardrail.rules_changed", version=fresh.version, topics=len(fresh.topics))

    async def run(
        self, source: GuardrailRulesSource, *, interval_s: float, timeout_s: float
    ) -> None:
        """Refresh now and then every `interval_s`, until cancelled."""
        while True:
            await self.refresh(source, timeout_s=timeout_s)
            await asyncio.sleep(interval_s)
