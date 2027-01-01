"""Script entries of a scenario (graph-format §12): one single-key mapping per entry.

`- user: "hi"` parses to `UserEntry`, `- advance: 16m` to `AdvanceEntry`, and so on. The key
names the entry kind; a mapping with no known key, or with two, is rejected with the list of
kinds, so a typo fails at load time rather than silently doing nothing.
"""

from datetime import timedelta
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import (
    Discriminator,
    Field,
    JsonValue,
    Tag,
    field_serializer,
    field_validator,
    model_validator,
)

from engine.conversation.reading import Reading
from engine.expr.functions import parse_duration
from simulator.spec.checks import ExpectSpec
from simulator.spec.common import SpecModel

CHANNEL = r"^[A-Z][A-Z0-9_]*$"


class ButtonPress(SpecModel):
    """`user: {button: yes}`: the customer taps a button (form match, no model)."""

    button: str

    @field_validator("button", mode="before")
    @classmethod
    def _scalar_as_text(cls, value: object) -> object:
        # Button ids like `1` or `2` arrive as YAML integers; they are ids, not numbers.
        return str(value) if isinstance(value, int) and not isinstance(value, bool) else value


class Attachment(SpecModel):
    """`user: {attachment: fixture_image}`: the customer sends a file (OCR is deferred)."""

    attachment: str


class ScenarioAct(StrEnum):
    """The older scenario form's dialogue acts, translated to a reading."""

    ANSWER = "ANSWER"
    NEW_INTENT = "NEW_INTENT"
    RESUME = "RESUME"
    CORRECTION = "CORRECTION"
    CANCEL = "CANCEL"
    HUMAN_REQUEST = "HUMAN_REQUEST"
    SMALL_TALK = "SMALL_TALK"
    UNCLEAR = "UNCLEAR"


class ModelAnswer(SpecModel):
    """What the model is expected to read in a typed message: a `reading`, or the
    older act form (`act`, `intent`, `slots`), translated to a reading against what the model
    would be shown."""

    act: ScenarioAct | None = None
    intent: str | None = None
    """Catalog intent id, for `NEW_INTENT` (and `RESUME`, to pick the objective)."""
    slots: dict[str, str] = Field(default_factory=dict)
    """Values read from the message against the pending question (e.g. `answer: "yes"`)."""
    reading: Reading | None = None

    @model_validator(mode="after")
    def _one_form(self) -> "ModelAnswer":
        if (self.act is None) == (self.reading is None):
            raise ValueError("model: give either `reading` or `act` (with intent/slots)")
        return self


class TypedText(SpecModel):
    """`user: {text: "my usage", model: {act: NEW_INTENT, intent: USAGE_AND_COST}}` or `model:
    {reading: {...}}`: the customer types free text and the scenario gives what the model reads,
    so no model is called. Form match, the word screen and the rules still run on it."""

    text: Annotated[str, Field(min_length=1)]
    model: ModelAnswer


type UserInput = str | ButtonPress | Attachment | TypedText
type EventMode = Literal["deliver", "settle", "settled_hint"]


class ContactSpec(SpecModel):
    """Who the customer is and which conversation they write from.

    As a scenario's `contact` it opens the first conversation. As a script entry it switches:
    `new: true` always opens a fresh conversation (continuity scenarios, X4); `conversation`
    names one so a later entry can return to it; `channel` changes the channel.
    """

    channel: Annotated[str, Field(pattern=CHANNEL)] = "CLI"
    mobile: str | None = None
    conversation: str | None = None
    new: bool = False


class EventSpec(SpecModel):
    """A callback from an external system. `key` and payload values may be `$` references."""

    source: Annotated[str, Field(min_length=1)]
    key: Annotated[str, Field(min_length=1)]
    status: str | None = None
    mode: EventMode = "deliver"
    payload: dict[str, JsonValue] = Field(default_factory=dict)

    @model_validator(mode="before")
    @classmethod
    def _extra_keys_are_payload(cls, value: object) -> object:
        """`{source, key, status, amount: 10}` → `amount` goes into `payload`."""
        if not isinstance(value, dict):
            return value
        known = {"source", "key", "status", "mode", "payload"}
        extra = {k: v for k, v in value.items() if k not in known}
        if not extra:
            return value
        base = {k: v for k, v in value.items() if k in known}
        payload = base.get("payload", {})
        if not isinstance(payload, dict):
            return value
        return {**base, "payload": {**payload, **extra}}


class FaultSpec(SpecModel):
    """Inject a fault on the next call(s) of a tool operation (e.g. `timeout`)."""

    tool: Annotated[str, Field(min_length=1)]
    kind: Annotated[str, Field(min_length=1)]
    times: Annotated[int, Field(ge=1)] = 1
    node: Annotated[str, Field(min_length=1)] | None = None


class UserEntry(SpecModel):
    user: UserInput


class ContactEntry(SpecModel):
    contact: ContactSpec


class EventEntry(SpecModel):
    event: EventSpec


class AdvanceEntry(SpecModel):
    """`advance: 16m` (or an integer number of seconds) moves the test clock; timers fire."""

    advance: timedelta

    @field_serializer("advance", when_used="json")
    def _serialize_duration(self, value: timedelta) -> int | str:
        seconds = value.days * 86_400 + value.seconds
        return f"{seconds}.{value.microseconds:06d}s" if value.microseconds else seconds

    @field_validator("advance", mode="before")
    @classmethod
    def _parse_duration(cls, value: object) -> object:
        if isinstance(value, bool):
            raise ValueError("advance takes a duration such as 30s, 16m, 2h, 3d")
        if isinstance(value, int):
            return timedelta(seconds=value)
        if isinstance(value, str):
            return parse_duration(value)
        return value

    @field_validator("advance")
    @classmethod
    def _positive(cls, value: timedelta) -> timedelta:
        if value <= timedelta():
            raise ValueError("advance must move the clock forward")
        return value


class FaultEntry(SpecModel):
    fault: FaultSpec


class CrashEntry(SpecModel):
    """`crash: worker`. Parsed now; running it is deferred ."""

    crash: Literal["worker"]


class ExpectEntry(SpecModel):
    expect: ExpectSpec


ENTRY_KINDS = ("user", "contact", "event", "advance", "fault", "crash", "expect")


def _entry_kind(value: object) -> str | None:
    if isinstance(value, dict):
        keys = [key for key in value if key in ENTRY_KINDS]
        return keys[0] if len(keys) == 1 and len(value) == 1 else None
    if isinstance(value, SpecModel):
        return next((kind for kind in ENTRY_KINDS if kind in type(value).model_fields), None)
    return None


type ScriptEntry = Annotated[
    Annotated[UserEntry, Tag("user")]
    | Annotated[ContactEntry, Tag("contact")]
    | Annotated[EventEntry, Tag("event")]
    | Annotated[AdvanceEntry, Tag("advance")]
    | Annotated[FaultEntry, Tag("fault")]
    | Annotated[CrashEntry, Tag("crash")]
    | Annotated[ExpectEntry, Tag("expect")],
    Discriminator(
        _entry_kind,
        custom_error_type="script_entry",
        custom_error_message=(
            "a script entry is a mapping with exactly one of: " + ", ".join(ENTRY_KINDS)
        ),
    ),
]

type ActionEntry = UserEntry | ContactEntry | EventEntry | AdvanceEntry
"""Entries that act on the world; the replies an `expect` checks are those since the last one."""
