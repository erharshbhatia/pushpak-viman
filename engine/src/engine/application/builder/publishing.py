"""Publishing a draft: the gate, then an immutable `graph_id@next`.

The gate, on the draft exactly as saved at `expected_revision`:
1. validation with 0 errors for the target environment (`CandidateValidator`, judged as the
   version it would become);
2. at least one scenario;
3. the latest GATE check for this revision, draft content and referenced fixture contents
   is PASSED (the same identity the scenario check request uses).

Then one unit of work whose **first write** is `graph_drafts.delete(expected_revision=r)`.
It locks the draft, so a second publisher of the same draft waits and then fails with
`ConcurrencyConflict` or `NotFound`. The deleted draft must be the one the gate passed: the
same generation (`created_at`; revisions restart at 1 for a new draft of the graph id) and the
content the passed check ran on (`candidate_checksum`); otherwise nothing is published and the
draft stays (`Conflict`). Only after it: `next_version`, the published row (spec with
`graph.version` set to that number, layout, scenarios), the optional activation of a root
graph under the tenant's activation lock and intent check (`activation.py`), and the
`PUBLISHED` (+ `ACTIVATED`) events, all stamped with one `now`. The publisher's optional
change `note` is stored on the version row and in the `PUBLISHED` event's details. An `Existing` or
`ConcurrencyConflict` anywhere in it is a `Conflict`, never a success. Every process is told
after the commit (`GraphChangeNotifier`), never before; a failed announcement is logged and
the publish still succeeds.
"""

from dataclasses import dataclass, replace
from datetime import datetime

from engine.application.builder.activation import (
    clash_refusal,
    intent_clashes,
    lock_and_check_intents,
)
from engine.application.builder.announce import announce_change
from engine.application.builder.fixtures import draft_check_checksum
from engine.application.builder.results import Conflict, Missing, RefusalCode, Refused
from engine.application.builder.validation import CandidateValidator
from engine.domain.clock import Clock
from engine.domain.graph_check import CheckRun, CheckRunKind, CheckRunStatus
from engine.domain.graph_event import GraphEvent, GraphEventKind
from engine.domain.graph_record import GraphDraft, GraphKindName
from engine.domain.ids import IdGenerator
from engine.domain.values import JsonValue
from engine.graph.diagnostics import Diagnostic
from engine.graph.tools import TargetEnvironment
from engine.persistence.ports.errors import ConcurrencyConflict, NotFound
from engine.persistence.ports.graph_notifier import GraphChangeNotifier
from engine.persistence.ports.results import Existing
from engine.persistence.ports.uow import UnitOfWork, UnitOfWorkFactory
from engine.runtime.graphs import published_graph


@dataclass(frozen=True, slots=True, kw_only=True)
class Published:
    ref: str
    version: int
    checksum: str
    activated: bool
    previous_active: int | None = None
    """The version that was active before, when this publish activated the new one."""
    warnings: tuple[Diagnostic, ...] = ()


@dataclass(frozen=True, slots=True, kw_only=True)
class _Gated:
    draft: GraphDraft
    check: CheckRun


class PublishService:
    def __init__(
        self,
        *,
        uow_factory: UnitOfWorkFactory,
        validator: CandidateValidator,
        clock: Clock,
        ids: IdGenerator,
        notifier: GraphChangeNotifier,
        tenant_id: str,
    ) -> None:
        self._uow_factory = uow_factory
        self._validator = validator
        self._clock = clock
        self._ids = ids
        self._notifier = notifier
        self._tenant_id = tenant_id

    async def publish(
        self,
        graph_id: str,
        *,
        expected_revision: int,
        target: TargetEnvironment,
        activate: bool,
        actor: str,
        note: str | None = None,
    ) -> Published | Refused | Conflict | Missing:
        """Publish the draft of `graph_id` at `expected_revision` as its next version (see
        the module docstring); with `activate`, a root graph's new version becomes active.
        `note` is the publisher's change note, stored with the version and its audit event."""
        gated = await self._gate(graph_id, expected_revision, target=target, activate=activate)
        if not isinstance(gated, _Gated):
            return gated
        try:
            async with self._uow_factory() as uow:
                outcome = await self._store(
                    uow, gated, target=target, activate=activate, actor=actor, note=note
                )
                if isinstance(outcome, Published):
                    await uow.commit()
        except (ConcurrencyConflict, NotFound):
            return _published_meanwhile(graph_id)
        if isinstance(outcome, Published):
            await announce_change(self._notifier)
        return outcome

    async def _gate(
        self, graph_id: str, revision: int, *, target: TargetEnvironment, activate: bool
    ) -> _Gated | Refused | Conflict | Missing:
        async with self._uow_factory() as uow:
            draft = await uow.graph_drafts.get(self._tenant_id, graph_id)
            if draft is None:
                return Missing(f"{graph_id} has no draft")
            if draft.revision != revision:
                return Conflict(
                    f"{graph_id}'s draft is at revision {draft.revision}, not {revision}; reload it"
                )
            if activate and draft.kind is not GraphKindName.ROOT:
                return _not_activatable(graph_id)
            report = await self._validator.validate(
                uow, draft.spec, target=target, graph_id=graph_id, kind=draft.kind
            )
            if not report.is_valid:
                return Refused(
                    f"{graph_id} has {len(report.errors)} validation error(s) for {target.value}",
                    RefusalCode.INVALID,
                    report.diagnostics,
                )
            if not draft.scenarios:
                return Refused(
                    f"{graph_id} has no scenarios; publishing needs at least one that passes",
                    RefusalCode.NO_SCENARIOS,
                )
            if activate and report.graph is not None:
                # Early answer only; the write unit of work checks again under the lock.
                intents = [intent.id for intent in report.graph.spec.intents or ()]
                clashes = await intent_clashes(
                    uow, self._tenant_id, graph_id=graph_id, intents=intents
                )
                if clashes:
                    return clash_refusal(f"{graph_id}@next", clashes)
            check = await uow.graph_check_runs.latest_for(
                self._tenant_id,
                graph_id,
                draft_revision=revision,
                candidate_checksum=await draft_check_checksum(uow, draft),
            )
        passed = _passed_check(graph_id, revision, check)
        if isinstance(passed, Refused):
            return passed
        return _Gated(draft=draft, check=passed)

    async def _store(
        self,
        uow: UnitOfWork,
        gated: _Gated,
        *,
        target: TargetEnvironment,
        activate: bool,
        actor: str,
        note: str | None,
    ) -> Published | Refused | Conflict:
        graph_id = gated.draft.graph_id
        # The first write: it serializes publishers of this draft (see the module docstring).
        draft = await uow.graph_drafts.delete(
            self._tenant_id, graph_id, expected_revision=gated.draft.revision
        )
        if not _is_gated(draft, gated):
            # A newer draft of this graph id reached the same revision after an earlier
            # publish; returning without a commit keeps it.
            return _published_meanwhile(graph_id)
        if await draft_check_checksum(uow, draft) != gated.check.candidate_checksum:
            return _no_check(graph_id, draft.revision)
        version = await uow.graphs.next_version(self._tenant_id, graph_id)
        report = await self._validator.validate(
            uow, draft.spec, target=target, graph_id=graph_id, kind=draft.kind, version=version
        )
        if report.graph is None or not report.is_valid:
            # Only a change elsewhere since the gate (a subgraph retired, an intent activated)
            # can get here; nothing is committed.
            return Refused(
                f"{graph_id} no longer validates for {target.value}",
                RefusalCode.INVALID,
                report.diagnostics,
            )
        now = self._clock.now()
        row = replace(
            published_graph(
                report.graph,
                tenant_id=self._tenant_id,
                now=now,
                published_by=actor,
                scenarios=draft.scenarios,
                note=note,
            ),
            layout=draft.layout,
        )
        if isinstance(await uow.graphs.publish(row), Existing):
            return _published_meanwhile(graph_id)
        await self._event(
            uow,
            graph_id,
            version,
            GraphEventKind.PUBLISHED,
            actor,
            now,
            checksum=row.checksum,
            base_version=draft.base_version,
            draft_revision=draft.revision,
            check_id=str(gated.check.check_id),
            **({"note": note} if note is not None else {}),
        )
        previous: int | None = None
        if activate:
            refused = await lock_and_check_intents(
                uow,
                self._tenant_id,
                ref=f"{graph_id}@{version}",
                graph_id=graph_id,
                intents=[intent.id for intent in report.graph.spec.intents or ()],
            )
            if refused is not None:
                return refused
            # Read under the lock: no concurrent activation can move it before the commit.
            current = await uow.active_graphs.get(self._tenant_id, graph_id)
            previous = current.version if current is not None else None
            await uow.active_graphs.set(self._tenant_id, graph_id, version, now=now, by=actor)
            await self._event(
                uow, graph_id, version, GraphEventKind.ACTIVATED, actor, now, previous=previous
            )
        return Published(
            ref=f"{graph_id}@{version}",
            version=version,
            checksum=row.checksum,
            activated=activate,
            previous_active=previous,
            warnings=report.warnings,
        )

    async def _event(
        self,
        uow: UnitOfWork,
        graph_id: str,
        version: int,
        kind: GraphEventKind,
        actor: str,
        at: datetime,
        **details: JsonValue,
    ) -> None:
        await uow.graph_events.append(
            GraphEvent(
                event_id=self._ids.new(),
                tenant_id=self._tenant_id,
                graph_id=graph_id,
                version=version,
                kind=kind,
                actor=actor,
                at=at,
                details=details,
            )
        )


def _is_gated(draft: GraphDraft, gated: _Gated) -> bool:
    """Whether the draft just deleted is the one the gate passed: the same draft generation
    and the content its passed check ran on."""
    return (
        draft.created_at == gated.draft.created_at
        and draft.spec == gated.draft.spec
        and draft.scenarios == gated.draft.scenarios
    )


def _passed_check(graph_id: str, revision: int, check: CheckRun | None) -> CheckRun | Refused:
    if check is None or check.kind is not CheckRunKind.GATE:
        return _no_check(graph_id, revision)
    match check.status:
        case CheckRunStatus.PASSED:
            return check
        case CheckRunStatus.PENDING | CheckRunStatus.RUNNING:
            return Refused(
                f"the scenario check {check.check_id} of revision {revision} is still "
                f"{check.status.value}",
                RefusalCode.CHECK_PENDING,
            )
        case CheckRunStatus.FAILED | CheckRunStatus.ERROR:
            return Refused(
                f"the scenario check {check.check_id} of revision {revision} ended "
                f"{check.status.value}; fix the draft and check again",
                RefusalCode.CHECK_FAILED,
            )


def _no_check(graph_id: str, revision: int) -> Refused:
    return Refused(
        f"no scenario check ran on revision {revision} of {graph_id} as saved (none was "
        "requested, or a later save made it stale); request a check",
        RefusalCode.CHECK_MISSING,
    )


def _not_activatable(graph_id: str) -> Refused:
    return Refused(
        f"{graph_id} is a subgraph; subgraphs have no active version (callers pin id@version)",
        RefusalCode.NOT_ACTIVATABLE,
    )


def _published_meanwhile(graph_id: str) -> Conflict:
    return Conflict(
        f"{graph_id}'s draft was published, saved or deleted meanwhile; nothing was published"
    )
