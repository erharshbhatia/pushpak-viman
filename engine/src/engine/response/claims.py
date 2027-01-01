"""Claim rules: completed-state phrases and the confirmed tool outcomes that support them.

A customer is never told an action succeeded without a `CONFIRMED` outcome of
the matching operation. The phrases and operations are configuration, loaded
from YAML such as `config/response/claims.en.yaml`; the engine knows no tenant words:

```yaml
language: en
claims:
  - id: completed
    phrases: [completed, "has been done"]
    confirmed_by:
      - operation: "orders.get_status"      # fnmatch glob on `<connector>.<operation>`
        result: {status: [DONE]}            # optional: result field (dot path) → accepted values
```
"""

import re
from collections.abc import Mapping
from fnmatch import fnmatchcase
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field
from ruamel.yaml import YAML

from engine.expr.unknown import Unknown, Value
from engine.response.evidence import ToolOutcome


class _Config(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class ConfirmingOutcome(_Config):
    operation: str = Field(min_length=1)
    result: dict[str, list[str]] = Field(default_factory=dict)

    def supports(self, outcome: ToolOutcome) -> bool:
        """A confirmed outcome of a matching operation whose result has the listed values."""
        if not outcome.is_confirmed or not fnmatchcase(outcome.operation, self.operation):
            return False
        return all(
            _as_text(_field(outcome.result, path)) in accepted
            for path, accepted in self.result.items()
        )


class ClaimRule(_Config):
    id: str = Field(min_length=1)
    phrases: tuple[str, ...] = Field(min_length=1)
    confirmed_by: tuple[ConfirmingOutcome, ...] = Field(min_length=1)

    def pattern(self) -> re.Pattern[str]:
        """Any phrase as whole words, case-insensitive, flexible whitespace."""
        alternatives = sorted(
            (r"\s+".join(map(re.escape, phrase.split())) for phrase in self.phrases),
            key=len,
            reverse=True,
        )
        return re.compile(r"(?<![\w-])(?:" + "|".join(alternatives) + r")(?![\w-])", re.I)

    def is_supported(self, outcomes: tuple[ToolOutcome, ...]) -> bool:
        return any(rule.supports(outcome) for rule in self.confirmed_by for outcome in outcomes)


class ClaimRules(_Config):
    language: str = "en"
    claims: tuple[ClaimRule, ...] = ()


def load_claim_rules(path: Path) -> ClaimRules:
    """Parse a claims file; raises `pydantic.ValidationError` on a malformed one (a
    configuration fault at startup, not a runtime value)."""
    data = YAML(typ="safe").load(path.read_text(encoding="utf-8"))
    return ClaimRules.model_validate(data)


def _field(value: Value, path: str) -> Value | Unknown:
    current: Value | Unknown = value
    for part in path.split("."):
        if not isinstance(current, Mapping) or part not in current:
            return None
        current = current[part]
    return current


def _as_text(value: Value | Unknown) -> str | None:
    if value is None or isinstance(value, Unknown | dict | list):
        return None
    return str(value)
