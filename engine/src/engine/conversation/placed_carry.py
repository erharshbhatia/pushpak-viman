"""Placed answers of an ended request carried to the next run of the same workflow.

The placement reading keeps what a message answered for later questions on its objective
(`engine.domain.placement`). When that objective ends before its run reaches those questions
(a question expired, the customer stopped, the run failed) and the customer asks for the same
workflow again in the same conversation, the new objective is a new row: without a carry, what
the first message said is lost and the question is asked again.

At every start of a run on an objective (`ObjectiveBook.start`), the placed answers of the
newest earlier objective of the same intent in this conversation, when it has no live run, are
kept on the new objective, as the original placement kept them, when:

- the message that gave them is within the placed-answer age (`PlacedAnswer.max_age`, kept
  from that message: carrying never makes an answer younger);
- no run of that objective visited the question (an answer a run used, refused or asked about
  is never carried; a carried answer the next run uses is then used there, so it is carried
  once: the run after that reads only the newest earlier objective);
- the new run's workflow map still lists the question (so a confirmation, a gated write, an
  approval, a secret or a slot enterprise data fills, which the map never lists, is never
  carried);
- the new objective holds no answer for it (a value the current message gives wins);
- it is not a value given earlier (`PlacedAnswer.given`): those are offered on every start by
  the given values themselves;
- the account rule of the given values holds (`given_values._offered`): an answer from an
  objective tagged with an account only while that account is the confirmed one; from an
  untagged objective only when nobody is confirmed, or when it was given after the current
  confirmation.

Every check the question itself runs still runs when the run reaches it
(`engine.nodes.prefill.placed_prefill`). Nothing here knows any workflow: keys are
`<graph id>/<node id>` (or a message value's `…#<slot>`), values what the customer said.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime

from engine.domain.case import CaseId
from engine.domain.conversation import ConfirmedCustomer
from engine.domain.placement import PlacedAnswer
from engine.graph.analysis.message_values import VALUE_MARK


@dataclass(frozen=True, slots=True, kw_only=True)
class CarryScope:
    """What a start needs to carry placed answers of an ended request: the account confirmed
    now (the account rule)."""

    confirmed: ConfirmedCustomer | None


@dataclass(frozen=True, slots=True, kw_only=True)
class EarlierObjective:
    """An earlier objective of the same intent in the conversation."""

    id: CaseId
    account: str | None
    """The account it is tagged with, if any."""
    opened_at: datetime
    placed: Mapping[str, PlacedAnswer]
    live: bool = False
    """It has a run that has not ended."""


def source_of(
    earlier: Sequence[EarlierObjective], confirmed: ConfirmedCustomer | None
) -> EarlierObjective | None:
    """The objective answers are carried from: the newest earlier one the account rule lets
    this conversation read now (another account's never), when it has ended. When the newest
    is still live, the new one is another of its kind beside it (a verified "another one"),
    and nothing is carried; an older one is never read past the newest."""
    readable = [o for o in earlier if o.account is None or _confirmed(o.account, confirmed)]
    newest = max(readable, key=lambda o: (o.opened_at, o.id), default=None)
    return None if newest is None or newest.live else newest


def carried(
    source: EarlierObjective,
    *,
    reached: frozenset[str],
    keys: frozenset[str],
    held: frozenset[str],
    confirmed: ConfirmedCustomer | None,
    now: datetime,
) -> list[PlacedAnswer]:
    """The answers of `source` the new objective keeps (module docstring). `reached`: the
    question keys (`<graph id>/<node id>`) its runs visited; `keys`: every question and
    message-value key of the new run's workflow map; `held`: the keys the new objective
    already holds an answer for."""
    return [
        replace(answer, jump=False)
        for key, answer in sorted(source.placed.items())
        if key in keys
        and key not in held
        and question_of(key) not in reached
        and not answer.given
        and answer.is_fresh(now)
        and (source.account is not None or _untagged_readable(answer, confirmed))
    ]


def question_of(key: str) -> str:
    """The question key a placed answer's key names (a message value's key without its slot)."""
    return key.partition(VALUE_MARK)[0]


def _confirmed(account: str, confirmed: ConfirmedCustomer | None) -> bool:
    return confirmed is not None and confirmed.ref == account


def _untagged_readable(answer: PlacedAnswer, confirmed: ConfirmedCustomer | None) -> bool:
    return confirmed is None or answer.observed_at >= confirmed.confirmed_at
