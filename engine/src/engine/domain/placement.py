"""Answers the placement reading found in a message for later questions of a workflow.

They are kept on the objective (`support_case.details`, under the reserved key `_placed`),
so they last as long as the objective and reach every frame of its run, subgraphs
included. A question with no declared `when_known` uses a matching one once, checked by its
own rules (`engine.nodes.prefill`). Everything here is generic: keys are
`<graph id>/<node id>`, values are what the customer said.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta

from engine.domain.facts import CarriedFrom
from engine.domain.values import JsonValue

PLACED_KEY = "_placed"
"""Reserved objective-details key; details keys starting with `_` belong to the engine."""


@dataclass(frozen=True, slots=True, kw_only=True)
class PlacedAnswer:
    key: str
    """`<graph id>/<node id>` of the question it answers."""
    value: str
    """An option id for a fixed-choice question, the quoted value for a text question."""
    observed_at: datetime
    max_age: timedelta
    label: str = ""
    """What was used, for logs and the visit audit only (never said to the customer): the option's
    label, or the value masked."""
    confirm: str | None = None
    """The keep-or-change question for a text question with no pattern; None: skip."""
    jump: bool = False
    """The run was moved back to this menu for it: it replaces the answer
    the menu holds from before the message, once."""
    turn: str | None = None
    """The id of the message that gave it: a jump replaces a held answer only while that
    message is handled (turn order, never wall-clock order)."""
    given: bool = False
    """A value the customer gave to another question earlier in the conversation, kept for
    this one without the message pointing to it. It is offered once in a run: a question
    reached after the run took it, or after its offer was answered, asks for another one.
    A value a reply points to at the question it is asked at ("use the earlier one") is
    not marked: it is offered because the customer asked for it."""

    def is_fresh(self, now: datetime) -> bool:
        return now - self.observed_at <= self.max_age

    def as_json(self) -> dict[str, JsonValue]:
        return {
            "value": self.value,
            "at": self.observed_at.isoformat(),
            "max_age_s": self.max_age.total_seconds(),
            "label": self.label,
            "confirm": self.confirm,
            "jump": self.jump,
            "turn": self.turn,
            "given": self.given,
        }


def placed_answers(details: Mapping[str, JsonValue]) -> dict[str, PlacedAnswer]:
    """The placed answers stored in an objective's details (malformed entries are skipped)."""
    stored = details.get(PLACED_KEY)
    if not isinstance(stored, dict):
        return {}
    found: dict[str, PlacedAnswer] = {}
    for key, entry in stored.items():
        if not isinstance(entry, dict):
            continue
        # Entries stored by an earlier version carry a `line` and no `label`: they still parse.
        value, at, age, label = (entry.get(k) for k in ("value", "at", "max_age_s", "label"))
        confirm = entry.get("confirm")
        if not (isinstance(value, str) and isinstance(at, str)):
            continue
        if not isinstance(age, int | float) or isinstance(age, bool):
            continue
        try:
            observed = datetime.fromisoformat(at)
        except ValueError:
            continue
        found[key] = PlacedAnswer(
            key=key,
            value=value,
            observed_at=observed,
            max_age=timedelta(seconds=age),
            label=label if isinstance(label, str) else "",
            confirm=confirm if isinstance(confirm, str) else None,
            jump=entry.get("jump") is True,
            turn=turn if isinstance(turn := entry.get("turn"), str) else None,
            given=entry.get("given") is True,
        )
    return found


def without_engine_keys(details: Mapping[str, JsonValue]) -> dict[str, JsonValue]:
    """The customer's details only: the engine's reserved `_` keys removed."""
    return {k: v for k, v in details.items() if not k.startswith("_")}


NOT_ASKED = "refused"
"""The `prefilled.outcome` of a placed value the question itself refused."""


@dataclass(frozen=True, slots=True)
class OfferedRef:
    """Which placed answer a visit used or asked about: its question key and the label the
    visit recorded (the value as logs show it, masked when personal). A question key that
    was given another value later holds another answer, which that visit never offered; the
    same value kept for the question again (on a return) is still the answer it asked about."""

    key: str
    label: str | None = None

    def names(self, answer: PlacedAnswer) -> bool:
        return self.label is None or self.label == answer.label


def offered_ref(result: Mapping[str, JsonValue]) -> OfferedRef | None:
    """The placed answer a visit used or asked about (skipped, kept, changed, lapsed or a
    value typed at the offer), from the visit's result; None when it used none or the
    question's own checks refused the value (the customer was never asked)."""
    audit = result.get("audit")
    prefilled = audit.get("prefilled") if isinstance(audit, dict) else None
    if not isinstance(prefilled, dict) or prefilled.get("origin") != CarriedFrom.PLACEMENT.value:
        return None
    if prefilled.get("outcome") == NOT_ASKED:
        return None
    ref, label = prefilled.get("ref"), prefilled.get("label")
    if not isinstance(ref, str):
        return None
    return OfferedRef(key=ref, label=label if isinstance(label, str) else None)


def without_offered(
    placed: Mapping[str, PlacedAnswer], refs: Iterable[OfferedRef]
) -> Mapping[str, PlacedAnswer]:
    """A value given earlier is offered once in a run: once the placed answer one
    of `refs` names has been used or asked about, the same value given earlier is not
    offered at another question of the run, whichever frame took it."""
    answered = {
        placed[ref.key].value for ref in refs if ref.key in placed and ref.names(placed[ref.key])
    }
    if not answered:
        return placed
    return {
        key: answer
        for key, answer in placed.items()
        if not (answer.given and answer.value in answered)
    }
