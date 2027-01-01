"""The reading's schema for one call: every id the reading returns is a listed one.

`Reading` is the one static type the rules use; what the model is given for one call is that
schema narrowed to the ids of this call's context: a catalog intent id (or "other") for a
request's `intent` and `missing.for`. The rest of the ids (objectives, the pending question's
options) are checked in code, not declared, so the declaration stays the same from turn to
turn (stable for the model's implicit cache, unlike a per-turn variant). `unknown_ids` lists
every id of a
reading that the context does not list: the reader sends it back once for a corrected
reading, and the rules treat what is still unknown as absent (an unknown intent is unclear,
never "we cannot help"). Pure: no model, no I/O.
"""

import copy
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from engine.conversation.reading import NO_INTENT, AnswerKind, Reading
from engine.conversation.reading_input import ReadingInput

CONFIRM = "CONFIRM"

_BASE_SCHEMA: Mapping[str, Any] = Reading.model_json_schema(by_alias=True)


@dataclass(frozen=True, slots=True, kw_only=True)
class ReadingIds:
    """The ids one reading may use: listed in the context of its call."""

    intents: tuple[str, ...]
    """Catalog intent ids, in catalog order ("other" is always allowed besides)."""
    objectives: frozenset[str]
    options: frozenset[str]
    """Option ids of the pending question when it takes a choice (not a confirmation)."""
    topics: tuple[str, ...] = ()
    """Restricted topic ids."""

    @classmethod
    def of(cls, context: ReadingInput) -> "ReadingIds":
        question = context.question
        options: frozenset[str] = frozenset()
        if question is not None and question.node_type != CONFIRM:
            options = frozenset(o.id for o in question.options)
        return cls(
            intents=tuple(dict.fromkeys(e.intent for e in context.intents)),
            objectives=frozenset(o.id for o in context.objectives),
            options=options,
            topics=tuple(context.restricted_topics),
        )


def declared_schema(ids: ReadingIds, signals: tuple[str, ...] = ()) -> dict[str, Any]:
    """`Reading`'s JSON schema with a request's `intent` and `missing.for` limited to the
    catalog ids and "other", `restricted` to the listed topics and
    `sentiment` to the configured `signals` (each left out when there is none); `requests` not
    capped and `more_requests` left out (code sets it); `language` always asked for."""
    schema = copy.deepcopy(dict(_BASE_SCHEMA))
    # Every request is listed; code keeps the first `MAX_REQUESTS`
    # and sets `more_requests` itself (`Reading._keep_first_requests`).
    del schema["properties"]["requests"]["maxItems"], schema["properties"]["more_requests"]
    # An optional language was left blank for about one message in four, and a first message
    # with no language is answered in the default one; `und` says it cannot be told.
    language = schema["properties"]["language"]
    schema["properties"]["language"] = {
        "type": "string",
        "description": language["description"],
    }
    schema["required"] = [*schema.get("required", []), "language"]
    allowed = [*ids.intents, NO_INTENT]
    definitions = schema["$defs"]
    definitions["Request"]["properties"]["intent"]["enum"] = allowed
    definitions["Missing"]["properties"]["for"]["enum"] = allowed
    if ids.topics:
        schema["properties"]["restricted"]["anyOf"][0]["enum"] = list(ids.topics)
    else:
        del schema["properties"]["restricted"]
    if signals:
        definitions["SentimentSignal"]["properties"]["signal"]["enum"] = list(signals)
    else:
        del schema["properties"]["sentiment"], definitions["SentimentSignal"]
    return schema


def unknown_ids(reading: Reading, ids: ReadingIds) -> tuple[str, ...]:
    """Every id of `reading` its context does not list, as `field = value` (empty: none)."""
    intents = {*ids.intents, NO_INTENT}
    found: list[str] = []
    for request in reading.requests:
        if request.intent not in intents:
            found.append(f"requests.intent = {request.intent}")
        if request.refers_to is not None and request.refers_to not in ids.objectives:
            found.append(f"requests.refers_to = {request.refers_to}")
        if request.another is not None and request.another.objective not in ids.objectives:
            found.append(f"requests.another.objective = {request.another.objective}")
    found += [f"missing.for = {m.for_}" for m in reading.missing if m.for_ not in intents]
    found += [
        f"changes.objective = {c.objective}"
        for c in reading.changes
        if c.objective not in ids.objectives
    ]
    found += [
        f"refuses.objective = {r.objective}"
        for r in reading.refuses
        if r.objective not in ids.objectives
    ]
    if reading.restricted is not None and reading.restricted not in ids.topics:
        found.append(f"restricted = {reading.restricted}")
    answer = reading.answer
    if (
        answer is not None
        and answer.kind is AnswerKind.CHOICE
        and ids.options
        and answer.value not in ids.options
    ):
        found.append(f"answer.value = {answer.value}")
    if answer is not None and ids.options:
        found += [f"answer.excludes = {e}" for e in answer.excludes if e not in ids.options]
    return tuple(found)


def correction(problems: tuple[str, ...]) -> str | None:
    """The message sent back to the model for a reading with unknown ids (None: none)."""
    if not problems:
        return None
    return (
        "These ids are not listed in the context: "
        + "; ".join(problems)
        + '. Use only the ids given to you (an intent id from intent_catalog or "other", an '
        "objective id from objectives, an option id of pending_question), or leave the field "
        "out."
    )
