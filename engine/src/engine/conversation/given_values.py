"""Values the customer gave earlier in this conversation: offered to a
later workflow's question that asks for the same thing, always as keep-or-change.

A given value is what a run of one of this conversation's objectives saved to a slot
declared `CUSTOMER`, by a question the root graph's full workflow map lists (so a
confirmation, a gated write's path, a sign-in code, consent, or a slot enterprise data fills
is never one: the map's own exclusions, plus `excluded_slot`), or by a message value of
that map. It comes from any run, whatever its state: finished, ended, replaced, paused or
live (context is never lost). It is short: text or a number of at most
`MAX_WINDOW` words (reasons and comments are not values). Menu answers are not remembered:
option ids are graph-local, a menu is answered from the message by meaning, and offering
them as well made the model drop the value a later question needs.

Nothing new is stored: the visit log (`node_visit.result.writes`) is the source of truth and
this is a read model over it, newest first, the latest write of each slot per run deciding
(a later answer supersedes it; an empty or cleared write forgets it). A later write by the
workflow itself (an assignment that is not a customer's answer, such as a lookup's normalised
form of the value) does not: the customer's own value stays offerable.

Account rule: a value from an objective tagged with an account is
offered only while that account is the one confirmed now; a value from an untagged objective
only when nobody is confirmed, or when it was given after the current confirmation. Account
A's values never reach account B.

The value itself never goes to a model or a log: the placement reading sees its form
(`value_form`), the question it was given at, and what its slot holds.
"""

import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol
from uuid import UUID

from engine.conversation.value_reading import MASK_KEEP, MAX_WINDOW, ValueInput, candidates
from engine.domain.case import CaseId
from engine.domain.conversation import ConfirmedCustomer
from engine.domain.traversal import Traversal
from engine.domain.visit import NodeVisit
from engine.expr.functions import mask
from engine.graph.analysis.message_values import excluded_slot
from engine.graph.analysis.question_map import MapQuestion, WorkflowMap
from engine.graph.spec.common import ctx_slot
from engine.persistence.ports.uow import UnitOfWorkFactory

MAX_GIVEN = 8
"""The most given values offered to one start, newest first."""
MAX_OBJECTIVES = 20
MAX_RUNS = 200
MAX_VISITS = 400
"""Question and assignment visits read per recall, newest first."""
SOURCE_TYPES = ("COLLECT", "SET")
SINCE = datetime(1970, 1, 1, tzinfo=UTC)
"""The whole conversation (no age limit)."""
SEPARATORS = re.compile(r"[\s\-]+")


@dataclass(frozen=True, slots=True, kw_only=True)
class GivenValue:
    id: str
    """`g1`, `g2`… per recall, newest first: how the model names it."""
    value: str
    """As saved; never sent to a model or a log."""
    form: str
    slot_type: str | None
    source: str
    """The key of the question (or message value) it was given at."""
    asks: str
    """That question's prompt: where it was given."""
    describe: str | None = None
    pii: bool = False
    observed_at: datetime
    traversal_id: UUID
    objective: UUID
    slot: str = ""
    """The name it was saved under (`ctx.…`)."""
    pattern: str | None = None
    """The pattern the question it was given at declares."""

    @property
    def label(self) -> str:
        """The value masked: what logs, the visit audit, traces and models ever see of it, whatever
        its slot."""
        return str(mask(self.value, MASK_KEEP))

    @property
    def shown(self) -> str:
        """What the customer is shown of it when it is offered back: their own value, masked
        when its slot is personal. Only the offer's wording uses it."""
        return self.label if self.pii else self.value


def value_form(value: str) -> str:
    """The shape of a value without its characters: each digit `9`, each letter `A`, the
    rest as written (any script: `str.isdigit` / `str.isalpha`)."""
    return "".join("9" if c.isdigit() else "A" if c.isalpha() else c for c in value)


@dataclass(frozen=True, slots=True, kw_only=True)
class RunScope:
    """What the account rule needs to know of a run."""

    traversal_id: UUID
    objective: UUID
    root: str
    """`<graph id>@<version>` of the run's root graph."""
    account: str | None
    """The account its objective is tagged with, if any."""


def remembered(
    visits: Sequence[NodeVisit],
    runs: Mapping[UUID, RunScope],
    maps: Callable[[str], WorkflowMap | None],
    *,
    confirmed: ConfirmedCustomer | None,
    limit: int = MAX_GIVEN,
) -> tuple[GivenValue, ...]:
    """The given values in `visits` (newest first), as the module docstring defines them."""
    decided: set[tuple[UUID, str, str]] = set()
    seen_values: set[tuple[str, str]] = set()
    found: list[GivenValue] = []
    ordered = sorted(visits, key=lambda v: (v.ended_at, v.visit_seq), reverse=True)
    for visit in ordered:
        run = runs.get(visit.traversal_id)
        writes = visit.result.get("writes")
        if run is None or not isinstance(writes, dict):
            continue
        workflow = maps(run.root)
        for path, written in writes.items():
            slot = (visit.traversal_id, visit.graph_id, path)
            if slot in decided:
                continue
            source = _source(workflow, visit, path)
            value = _value(written)
            if source is None and value is not None:
                # The workflow's own write (not a customer's answer) never supersedes what
                # the customer gave at that slot.
                continue
            decided.add(slot)
            if source is None or value is None or not _offered(run, visit, confirmed):
                continue
            normal = (source.slot_type or "", " ".join(value.casefold().split()))
            if normal in seen_values:
                continue
            seen_values.add(normal)
            found.append(
                GivenValue(
                    id=f"g{len(found) + 1}",
                    value=value,
                    form=value_form(value),
                    slot_type=source.slot_type,
                    source=source.key,
                    asks=source.prompt,
                    describe=source.describe,
                    pii=source.pii,
                    observed_at=visit.ended_at,
                    traversal_id=visit.traversal_id,
                    objective=run.objective,
                    slot=source.save_as,
                    pattern=source.slot_pattern,
                )
            )
            if len(found) >= limit:
                return tuple(found)
    return tuple(found)


def _source(workflow: WorkflowMap | None, visit: NodeVisit, path: str) -> MapQuestion | None:
    """The mapped question (or message value) this write is a customer's answer to."""
    if workflow is None or not path.startswith("ctx.") or excluded_slot(ctx_slot(path)):
        return None
    key = f"{visit.graph_id}/{visit.node_id}"
    if visit.node_type == "SET":
        return next(
            (q for q in workflow.values if q.key.startswith(f"{key}#") and q.save_as == path),
            None,
        )
    question = workflow.question(key)
    if question is None or question.save_as != path or not question.customer:
        return None
    return None if question.options else question


def _value(written: object) -> str | None:
    if isinstance(written, bool) or not isinstance(written, str | int | float):
        return None
    text = str(written).strip()
    if not text or len(text.split()) > MAX_WINDOW:
        return None
    return text


def _offered(run: RunScope, visit: NodeVisit, confirmed: ConfirmedCustomer | None) -> bool:
    if run.account is not None:
        return confirmed is not None and confirmed.ref == run.account
    return confirmed is None or visit.ended_at >= confirmed.confirmed_at


def fits(given: GivenValue, target: MapQuestion) -> bool:
    """`given` may be offered for `target` by structure: a question without options that
    saves a customer's value of the same type, whose pattern, if any, the value fully matches
    as written or with separators removed."""
    if target.options or target.node_type != "COLLECT" or not target.customer:
        return False
    if (given.slot_type or "string") != (target.slot_type or "string"):
        return False
    if target.slot_pattern is None:
        return True
    return any(
        _full(target.slot_pattern, form) for form in (given.value, SEPARATORS.sub("", given.value))
    )


def same_thing(given: GivenValue, target: MapQuestion) -> bool:
    """`target` asks for what `given` was given for, by declaration alone: it takes
    a value of a set form (a `pattern`, which `given` matches) and either saves it under the
    same name (workflows name a shared detail alike) or declares the very same pattern. No
    model is needed to tell, so none can miss it. Free text is never the same thing."""
    if target.slot_pattern is None or given.pattern is None or not fits(given, target):
        return False
    return given.slot == target.save_as or given.pattern == target.slot_pattern


def for_same_thing(
    given: Sequence[GivenValue], workflow: WorkflowMap, target: MapQuestion
) -> GivenValue | None:
    """The newest given value (`given` is newest first) that `target` asks for again: by its
    own declaration, or by that of a question of the same workflow with the very same pattern
    that is itself a first ask (a subgraph it calls asks for the same detail under a name of
    its own)."""
    alike = [
        q
        for q in workflow.questions
        if q.key == target.key
        or (
            q.slot_pattern is not None
            and q.slot_pattern == target.slot_pattern
            and first_of_slot(workflow, q)
        )
    ]
    return next(
        (g for g in given if fits(g, target) and any(same_thing(g, q) for q in alike)), None
    )


def first_of_slot(workflow: WorkflowMap, question: MapQuestion) -> bool:
    """No question its own graph asks earlier saves under the same name: `question` is not
    the one that asks again after the first answer was refused. Another graph of the workflow
    that happens to use the same name says nothing about it."""
    graph = _graph(question.key)
    return not any(
        q.reach < question.reach and q.save_as == question.save_as and _graph(q.key) == graph
        for q in workflow.questions
    )


def _graph(key: str) -> str:
    return key.partition("/")[0]


def holds_value_for(text: str, target: MapQuestion) -> bool:
    """A part of the message could itself be the value `target` asks for: read as the value
    reading reads it (`value_reading.candidates`), so punctuation at a word's edge and a
    value written in a few words are seen."""
    pattern = target.slot_pattern
    if pattern is None:
        return False
    asked = ValueInput(name=target.key, keys=(target.key,), slot_type="string", pattern=pattern)
    return bool(candidates(text, (asked,)))


def _full(pattern: str, value: str) -> bool:
    try:
        return re.fullmatch(pattern, value) is not None
    except re.error:
        return False


def fitting(
    workflow: WorkflowMap, given: Sequence[GivenValue]
) -> tuple[tuple[GivenValue, ...], frozenset[str]]:
    """The given values that fit at least one question of `workflow`, and the keys of the
    questions they fit."""
    kept: list[GivenValue] = []
    targets: set[str] = set()
    for value in given:
        keys = {q.key for q in workflow.questions if fits(value, q)}
        if keys:
            kept.append(value)
            targets |= keys
    return tuple(kept), frozenset(targets)


class GivenValues(Protocol):
    async def recall(
        self, conversation_id: UUID, *, confirmed: ConfirmedCustomer | None
    ) -> tuple[GivenValue, ...]:
        """This conversation's given values, newest first (module docstring)."""
        ...


class NoGivenValues:
    """Implements `GivenValues`: remembers nothing."""

    async def recall(
        self, conversation_id: UUID, *, confirmed: ConfirmedCustomer | None
    ) -> tuple[GivenValue, ...]:
        return ()


class VisitLogGivenValues:
    """Implements `GivenValues` over the visit log: the conversation's objectives, their
    runs, and their question and assignment visits (one unit of work, reads only)."""

    def __init__(
        self, uow_factory: UnitOfWorkFactory, maps: Callable[[str], WorkflowMap | None]
    ) -> None:
        self._uow_factory = uow_factory
        self._maps = maps

    async def recall(
        self, conversation_id: UUID, *, confirmed: ConfirmedCustomer | None
    ) -> tuple[GivenValue, ...]:
        async with self._uow_factory() as uow:
            cases = await uow.cases.list_for_conversation(
                conversation_id, opened_since=SINCE, limit=MAX_OBJECTIVES
            )
            if not cases:
                return ()
            accounts: dict[CaseId, str | None] = {c.case_id: c.customer_ref for c in cases}
            runs: list[Traversal] = await uow.traversals.list_for_cases(
                list(accounts), limit=MAX_RUNS
            )
            if not runs:
                return ()
            visits = await uow.node_visits.list_completed_of_types(
                [r.id for r in runs], node_types=SOURCE_TYPES, limit=MAX_VISITS
            )
        scopes: dict[UUID, RunScope] = {
            r.id: RunScope(
                traversal_id=r.id,
                objective=r.case_id,
                root=f"{r.graph_id}@{r.graph_version}",
                account=accounts.get(CaseId(r.case_id)),
            )
            for r in runs
        }
        return remembered(visits, scopes, self._maps, confirmed=confirmed)
