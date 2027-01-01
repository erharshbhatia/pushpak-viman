"""The reading of one typed message: what the model proposes, as typed fields.

One structured model call per typed message (or coalesced batch) fills a `Reading`; the rule
table (`rules.py`) decides what happens. Each field is read independently: a message can
answer the pending question, ask for something, change a detail and report danger at once.
Pure data: nothing here calls a model or the runtime. Values are proposals. The
model is given this schema with intent ids limited to the call's catalog
(`reading_schema.declared_schema`), and a reading naming an id its context does not list is
sent back once for a corrected one. What is still unknown after that is treated by the rules
as absent, never guessed: an unknown intent makes the message unclear (never "we cannot
help", which only "other" gets), an unknown objective id refers to nothing, an unknown option
id answers nothing.
"""

from enum import StrEnum

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    ValidatorFunctionWrapHandler,
    field_validator,
    model_validator,
)

MAX_REQUESTS = 3
"""The most requests a reading keeps, the first ones said; `Reading.more_requests` tells when
the message asked for more (the customer is told to ask for the rest later)."""
MAX_DETAILS = 8
MAX_MISSING_WHAT = 80
"""`missing.what` is shown to the customer inside a fixed template."""
MAX_QUOTE = 200
MAX_MEANS = 160
MAX_EXCLUDES = 10
MAX_REFUSALS = 3
NO_INTENT = "other"
UNDETERMINED = "und"
"""A request's intent when the customer clearly says what they want and no catalog intent
covers it (the only intent that leads to "we cannot help")."""


class _Reading(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", populate_by_name=True)


class AnswerKind(StrEnum):
    CONFIRM = "confirm"
    CHOICE = "choice"
    VALUE = "value"


class Answer(_Reading):
    """The message gives what the pending question asks for. Absent when the message asks a
    question of its own or asks for something else instead (that is a request)."""

    kind: AnswerKind = Field(
        description="confirm: a yes/no question; choice: one of the offered options; value: "
        "a free value the question asks for."
    )
    value: str = Field(
        description='"yes" or "no" for confirm; the option id for choice; the value as the '
        "customer wrote it for value."
    )
    whole_message: bool = Field(
        description="false when the message says anything besides the answer."
    )
    quote: str | None = Field(
        default=None,
        max_length=MAX_QUOTE,
        description="The words of the message that give the answer, copied exactly as "
        "written. Needed when whole_message is false or excludes is set.",
    )
    excludes: list[str] = Field(
        default_factory=list,
        max_length=MAX_EXCLUDES,
        description="Option ids of the pending question the message rules out (choice only).",
    )
    """The options the customer ruled out; with exactly one offered option
    left, that option is the answer, not a refusal of the objective."""
    confidence: float = Field(ge=0.0, le=1.0)


class When(StrEnum):
    NOW = "now"
    AFTER = "after"
    INSTEAD = "instead"
    """Now, in place of the active objective the customer refuses. Taken only
    with `when_quote` showing the refusal in this message; otherwise read as `now`."""


class Another(_Reading):
    """The request is for the intent of a listed objective again, for a
    different thing of the same kind (another account, item, reference, period)."""

    objective: str = Field(description="The id of the listed objective it differs from.")
    quote: str = Field(
        max_length=MAX_QUOTE,
        description="The words of the message that say what is different, copied exactly.",
    )


class Refusal(_Reading):
    """The customer refuses a listed objective that is not the active
    one (paused or queued): they do not want what it is for."""

    objective: str = Field(description="The id of a listed objective that is not ACTIVE.")
    quote: str = Field(
        max_length=MAX_QUOTE,
        description="The words of the message that refuse it, copied exactly.",
    )


class Request(_Reading):
    """Something the customer wants done (one catalog intent)."""

    intent: str = Field(
        description='A catalog intent id; "other" when no catalog intent covers it.'
    )
    details: dict[str, str] = Field(
        default_factory=dict,
        max_length=MAX_DETAILS,
        description="Values the customer gave for it, keyed only by the names the intent accepts.",
    )
    means: str = Field(
        default="",
        max_length=MAX_MEANS,
        description="What this message says about it, restated in plain English in a few "
        "words: the problem, item or detail the customer describes, in their meaning. Empty "
        "when the message only names what they want.",
    )
    """The placement reading reads it beside the message (every quote still
    comes from the message), so a detail said in any language or everyday phrasing is placed."""
    refers_to: str | None = Field(
        default=None, description="The id of an objective listed in the input it is about."
    )
    when: When = Field(
        default=When.NOW,
        description='"after" when this message wants it besides what is in progress: later, '
        "next, as well, also or too (both are wanted; what is in progress goes on first). "
        '"instead" in place of the active objective it refuses. Otherwise "now".',
    )
    when_quote: str | None = Field(
        default=None,
        max_length=MAX_QUOTE,
        description="The words of this message, in any language, that say it is wanted "
        "later, as well (also, too) or instead, copied exactly as written (a whole word, even "
        "when a part of it says so); null when no words say so.",
    )
    """The evidence for `after` and `instead`; without it the request is `now`."""
    another: Another | None = Field(
        default=None,
        description="Set when the customer asks for a listed objective's intent for another "
        "one of its kind (another, other or a different one, or one named by its own number, "
        "name or reference): that objective, and the words that say so. A new request.",
    )
    confidence: float = Field(ge=0.0, le=1.0)


class Change(_Reading):
    """The customer changes something they already said about an objective."""

    objective: str = Field(description="The id of an objective listed in the input.")
    set: dict[str, str] = Field(
        default_factory=dict,
        max_length=MAX_DETAILS,
        description="New values, keyed only by the names the objective's intent accepts.",
    )


class Missing(_Reading):
    """What must be known before a request can be served (asked as one short question)."""

    for_: str = Field(alias="for", description="The intent id of the request.")
    what: str = Field(max_length=MAX_MISSING_WHAT, description="What to ask, in a few words.")
    choices: list[str] = Field(default_factory=list, max_length=5)


class Control(StrEnum):
    STOP = "stop"
    HUMAN = "human"
    HELP = "help"
    REPEAT = "repeat"
    BACK = "back"
    """Return to the previous question."""


class SentimentSignal(_Reading):
    """A mood signal the message shows (proposed; `sentiment.py` applies thresholds)."""

    signal: str = Field(description="The name of a listed signal.")
    confidence: float = Field(ge=0.0, le=1.0)


class Reading(_Reading):
    """What the model reads in one message (its output schema)."""

    @model_validator(mode="before")
    @classmethod
    def _drop_empty_strays(cls, data: object) -> object:
        """The reading model sometimes adds a stray top-level key (`zIndex: 0`, `wave: null`),
        and each refusal costs a model call. A stray key whose value is null, 0, false or
        empty cannot carry an answer, a request, a change, a control or danger (those are the
        defaults), so it is dropped. Any other unknown key (true, any other number, text, a
        list such as a misspelt `requests`) is still refused."""
        if not isinstance(data, dict):
            return data
        known = set(cls.model_fields)
        return {k: v for k, v in data.items() if k in known or not _empty_stray(v)}

    @model_validator(mode="before")
    @classmethod
    def _keep_first_requests(cls, data: object) -> object:
        """A message asking for more than `MAX_REQUESTS` things keeps the first ones said and
        marks `more_requests`, instead of refusing the reading and
        paying a corrected call that would drop the rest without a trace. The declared schema
        does not cap `requests`, so the model lists every request it reads (measured: a cap
        or a model-set flag marked three-request messages as "more" 3 times in 4)."""
        if not isinstance(data, dict):
            return data
        requests = data.get("requests")
        if not isinstance(requests, list) or len(requests) <= MAX_REQUESTS:
            return data
        return {**data, "requests": requests[:MAX_REQUESTS], "more_requests": True}

    answer: Answer | None = None
    requests: list[Request] = Field(default_factory=list, max_length=MAX_REQUESTS)
    more_requests: bool = False
    """Set by code, never declared to the model (`reading_schema.declared_schema`): the model
    listed more than `MAX_REQUESTS` requests and the first ones were kept."""
    changes: list[Change] = Field(default_factory=list, max_length=3)
    refuses: list[Refusal] = Field(
        default_factory=list,
        max_length=MAX_REFUSALS,
        description="Listed objectives other than the ACTIVE one that the customer says they "
        "do not want (they refuse what it is for), each with the words that say so.",
    )
    missing: list[Missing] = Field(default_factory=list, max_length=1)
    control: Control | None = Field(
        default=None,
        description="stop: stop what is in progress; human: asks for a person; help: what "
        "can you do; repeat: say the question again; back: return to the previous question.",
    )
    asks: bool = Field(
        default=False,
        description="true when the message asks us something of its own (a question), "
        "whatever else it does.",
    )
    wants: bool = Field(
        default=False,
        description="true when the message asks for something to be done, shown or sent, "
        "whatever else it does.",
    )
    greets: bool = Field(
        default=False,
        description="true when the message greets us, whatever else it does.",
    )
    language: str | None = Field(
        default=None,
        description=(
            "The language of the customer's message as an ISO 639-1 code (en, hi, bn), "
            "whatever script it uses: Hindi in Latin letters is hi. Always give it: und when "
            "it cannot be told (a number, a name, or a word such as ok that fits several "
            "languages)."
        ),
    )
    requested_language: str | None = Field(
        default=None,
        min_length=2,
        max_length=50,
        description=(
            "Only an explicit request to change the conversation's reply language, as a "
            "language code (en, hi, bn, or another requested code such as es). Null for "
            "the language merely used or mentioned, or a request to translate supplied text."
        ),
    )
    restricted: str | None = Field(
        default=None,
        description="The id of the listed restricted topic the message asks for, or null.",
    )
    abusive: bool = Field(
        default=False,
        description="true when the message insults, swears at or threatens us or our staff.",
    )
    hazard: bool = Field(
        default=False, description="Danger to people or property now (see the definition)."
    )
    sentiment: list[SentimentSignal] = Field(
        default_factory=list, description="Listed signals this message shows; usually empty."
    )

    @field_validator("language")
    @classmethod
    def _undetermined_language(cls, value: str | None) -> str | None:
        """`und` (ISO 639-2, undetermined) is how the model says it cannot tell; the engine
        keeps None for it, as in readings stored before the field was always asked for."""
        return None if value is None or value.strip().lower() == UNDETERMINED else value

    @field_validator("sentiment", mode="wrap")
    @classmethod
    def _optional_sentiment(
        cls, value: object, handler: ValidatorFunctionWrapHandler
    ) -> list[SentimentSignal]:
        """A malformed signal is dropped: it must never cost the reading, which carries danger."""
        try:
            signals: list[SentimentSignal] = handler(value)
        except ValidationError:
            return []
        return signals


def _empty_stray(value: object) -> bool:
    if value is None or value is False:
        return True
    if isinstance(value, bool):
        return False
    return value in (0, "", [], {})
