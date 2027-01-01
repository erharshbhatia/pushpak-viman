"""`TurnUnderstanding`: what is stored in `turn.understanding`.

Version 2 records how a turn was understood (by form, by the model, by the word screen, or
not at all), the reading and every model attempt, the plan the rules decided (rule id, action,
records), the start-input audit, and the outbound reply ids, so a redelivered turn runs the
stored plan and gets the same reply. Turns stored before part 3 hold a `BindingRecord` (no
`version`); `parse_understanding` reads both, so old conversations keep loading and the feed
keeps showing them. No migration.
"""

from collections.abc import Mapping
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from engine.conversation.lines import LineRecord
from engine.conversation.placement import PlacementRecord
from engine.conversation.plan import Plan
from engine.conversation.reading import Reading
from engine.domain.sentiment import SentimentRecord
from engine.domain.values import JsonValue

VERSION = 2

type Source = Literal["form", "model", "screen", "none", "legacy"]


class AttemptRecord(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    model_id: str
    position: int
    ms: int
    model_calls: int
    failure: str | None = None


class ConsentRecord(BaseModel):
    """The consent check of a typed yes to a gated write (`typed_consent: verified`)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    consents: bool
    verdict: dict[str, JsonValue] | None = None
    """The check's typed fields; None when no model answered."""
    attempts: list[AttemptRecord] = Field(default_factory=list)


class ChoiceRecord(BaseModel):
    """The check of a typed option answer that names no option."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    chosen: bool
    verdict: dict[str, JsonValue] | None = None
    """The check's typed fields; None when no model answered."""
    attempts: list[AttemptRecord] = Field(default_factory=list)


class TurnUnderstanding(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")

    version: int = VERSION
    source: Source
    """`form`: matched by form, no model call; `model`: a reading; `screen`: no model
    answered and the word screen decided; `none`: no model answered (or nothing typed)."""
    form: str | None = None
    """The form kind (`FormKind`) when matched by form."""
    reading: Reading | None = None
    sentiment: SentimentRecord | None = None
    """The mood signals that reached their threshold (names and confidences, no text);
    None when there was none. Weaker proposals stay in `reading.sentiment`."""
    attempts: list[AttemptRecord] = Field(default_factory=list)
    model_calls: int = 0
    """Model round trips spent on this turn (0 for a form match): the reading's, plus the
    consent or choice check's when one ran."""
    consent: ConsentRecord | None = None
    """The consent check, when a typed yes to a gated write was checked (`verified`)."""
    choice: ChoiceRecord | None = None
    """The choice check, when a typed option answer naming no option was checked."""
    screen: list[str] = Field(default_factory=list)
    """Word-screen categories hit (checked only when no model answered)."""
    plan: Plan | None = None
    """None only for a legacy record."""
    start_inputs: dict[str, JsonValue] = Field(default_factory=dict)
    """`StartFill.audit` of a run the plan started (written at the final save)."""
    placement: PlacementRecord | None = None
    """The placement reading of this turn, when one ran."""
    lane_placement: PlacementRecord | None = None
    """The placement for the request that starts in the background this turn
    (the message's values and those given earlier, for its workflow), when one ran."""
    lines: list[LineRecord] = Field(default_factory=list)
    """How the conversation's own lines of this turn were worded (written at the
    final save; no text: the text is the outbound turn)."""
    act: str = ""
    """A short name of what ran (the action kind; legacy records: the dialogue act)."""
    target_graph: str | None = None
    target_traversal_id: str | None = None
    replies: list[str] = Field(default_factory=list)
    """Outbound turn ids of the reply, so a duplicate inbound turn gets the same reply."""
    failure: str | None = None
    """Why handling the turn raised (an apology was sent instead)."""
    legacy_rule: str | None = None
    """A legacy record's `policy_rule`."""

    @property
    def action_kind(self) -> str | None:
        return self.plan.action.kind if self.plan is not None else None

    @property
    def rule(self) -> str | None:
        return self.plan.rule if self.plan is not None else self.legacy_rule

    def stored(self) -> dict[str, JsonValue]:
        data: dict[str, JsonValue] = self.model_dump(mode="json", exclude={"legacy_rule"})
        return data


def parse_understanding(data: Mapping[str, JsonValue] | None) -> TurnUnderstanding | None:
    """A stored record in either shape, or None (absent or unreadable: never raises)."""
    if not data:
        return None
    try:
        if data.get("version") == VERSION:
            return TurnUnderstanding.model_validate(data)
        return _legacy(data)
    except ValidationError:
        return None


def _legacy(data: Mapping[str, JsonValue]) -> TurnUnderstanding:
    """A part-2 `BindingRecord`: `layer`, `act`, `policy_rule`, targets and replies."""
    layer = data.get("layer")
    replies = data.get("replies")
    return TurnUnderstanding(
        source="legacy",
        form=_text(data.get("shortcut")),
        act=_text(data.get("act")) or "",
        target_graph=_text(data.get("target_graph")),
        target_traversal_id=_text(data.get("target_traversal_id")),
        replies=[r for r in replies if isinstance(r, str)] if isinstance(replies, list) else [],
        legacy_rule=_text(data.get("policy_rule")) or (_text(layer) or None),
    )


def _text(value: JsonValue | None) -> str | None:
    return value if isinstance(value, str) else None
