"""Drafts: the one working copy per graph id.

A draft holds the raw document the builder sent, so it may be invalid; validation and the
publish gate judge it, never the save. Every write is guarded by the draft's revision
(optimistic concurrency) and appends a `DRAFT_*` audit event in the same unit of work.
Nothing here announces a graph change: drafts are invisible to running processes.
"""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime

from engine.application.builder.results import Conflict, Missing, RefusalCode, Refused
from engine.domain.clock import Clock
from engine.domain.graph_event import GraphEvent, GraphEventKind
from engine.domain.graph_record import GraphDraft, GraphKindName, PublishedGraph
from engine.domain.ids import IdGenerator
from engine.domain.values import JsonValue
from engine.graph.spec.common import IDENTIFIER
from engine.persistence.ports.errors import ConcurrencyConflict, NotFound
from engine.persistence.ports.results import Cursor, Existing, Page
from engine.persistence.ports.uow import UnitOfWork, UnitOfWorkFactory

_GRAPH_ID = re.compile(IDENTIFIER)


@dataclass(frozen=True, slots=True, kw_only=True)
class DraftDeleted:
    graph_id: str
    revision: int
    """The revision the draft had when it was deleted."""


class DraftService:
    def __init__(
        self,
        *,
        uow_factory: UnitOfWorkFactory,
        clock: Clock,
        ids: IdGenerator,
        tenant_id: str,
    ) -> None:
        self._uow_factory = uow_factory
        self._clock = clock
        self._ids = ids
        self._tenant_id = tenant_id

    async def create(
        self,
        graph_id: str,
        *,
        kind: GraphKindName,
        from_version: int | None = None,
        actor: str,
    ) -> GraphDraft | Refused | Conflict | Missing:
        """Start the draft of `graph_id` at revision 1: a copy of `graph_id@from_version`
        (spec, layout, scenarios; `base_version` set), or a minimal skeleton of `kind`.

        Refused for a malformed graph id or a `kind` other than the one the graph id is
        stored with; Missing for an unknown `from_version`; Conflict when the graph id
        already has a draft (one working copy per graph id)."""
        if not _GRAPH_ID.match(graph_id):
            return Refused(f"graph id {graph_id!r} must match {IDENTIFIER}")
        now = self._clock.now()
        async with self._uow_factory() as uow:
            if await uow.graph_drafts.get(self._tenant_id, graph_id) is not None:
                return _already_drafted(graph_id)
            stored_kind = await self._stored_kind(uow, graph_id)
            if stored_kind is not None and stored_kind is not kind:
                return Refused(
                    f"{graph_id} is stored as a {stored_kind.value} graph, not {kind.value}",
                    RefusalCode.KIND_MISMATCH,
                )
            source: PublishedGraph | None = None
            if from_version is not None:
                source = await uow.graphs.get(self._tenant_id, graph_id, from_version)
                if source is None:
                    return Missing(f"{graph_id}@{from_version} is not stored")
            spec: Mapping[str, JsonValue]
            layout: Mapping[str, JsonValue] | None = None
            scenarios: tuple[JsonValue, ...] = ()
            if source is None:
                version = await uow.graphs.next_version(self._tenant_id, graph_id)
                spec = skeleton(graph_id, kind, version=version)
            else:
                spec, layout, scenarios = dict(source.spec), source.layout, source.scenarios
            draft = GraphDraft(
                tenant_id=self._tenant_id,
                graph_id=graph_id,
                kind=kind,
                revision=1,
                spec=spec,
                created_at=now,
                created_by=actor,
                updated_at=now,
                updated_by=actor,
                base_version=from_version,
                layout=layout,
                scenarios=scenarios,
            )
            if isinstance(await uow.graph_drafts.create(draft), Existing):
                return _already_drafted(graph_id)
            await self._event(
                uow,
                draft,
                GraphEventKind.DRAFT_CREATED,
                actor,
                now,
                version=from_version,
                kind=kind.value,
                base_version=from_version,
                revision=1,
            )
            await uow.commit()
        return draft

    async def get(self, graph_id: str) -> GraphDraft | None:
        async with self._uow_factory() as uow:
            return await uow.graph_drafts.get(self._tenant_id, graph_id)

    async def list_drafts(self, *, limit: int, after: Cursor | None = None) -> Page[GraphDraft]:
        """Drafts by graph id (code-point order), at most `limit` per page."""
        async with self._uow_factory() as uow:
            return await uow.graph_drafts.list_drafts(self._tenant_id, limit=limit, after=after)

    async def save(
        self,
        graph_id: str,
        *,
        spec: Mapping[str, JsonValue],
        layout: Mapping[str, JsonValue] | None,
        scenarios: Sequence[JsonValue],
        expected_revision: int,
        actor: str,
    ) -> GraphDraft | Conflict | Missing:
        """Replace the draft's spec, layout and scenarios if it is still at
        `expected_revision` (the client's `If-Match`); the stored revision becomes
        `expected_revision + 1`. Kind and base version stay as created. Any save makes an
        earlier scenario check stale (the gate matches revision and content)."""
        async with self._uow_factory() as uow:
            saved = await self.save_in(
                uow,
                graph_id,
                spec=spec,
                layout=layout,
                scenarios=scenarios,
                expected_revision=expected_revision,
                actor=actor,
            )
            if not isinstance(saved, GraphDraft):
                return saved
            try:
                await uow.commit()
            except ConcurrencyConflict:
                return Conflict(f"{graph_id}'s draft was saved by someone else; reload it")
        return saved

    async def save_in(
        self,
        uow: UnitOfWork,
        graph_id: str,
        *,
        spec: Mapping[str, JsonValue],
        layout: Mapping[str, JsonValue] | None,
        scenarios: Sequence[JsonValue],
        expected_revision: int,
        actor: str,
    ) -> GraphDraft | Conflict | Missing:
        """Stage a draft save and its audit event in the caller's transaction."""
        current = await uow.graph_drafts.get(self._tenant_id, graph_id)
        if current is None:
            return Missing(f"{graph_id} has no draft")
        if current.revision != expected_revision:
            return _stale_revision(graph_id, current.revision, expected_revision)
        now = self._clock.now()
        changed = replace(
            current,
            spec=dict(spec),
            layout=dict(layout) if layout is not None else None,
            scenarios=tuple(scenarios),
            updated_at=now,
            updated_by=actor,
        )
        try:
            saved = await uow.graph_drafts.save(changed, expected_revision=expected_revision)
        except NotFound:
            return Missing(f"{graph_id} has no draft")
        except ConcurrencyConflict:
            return Conflict(f"{graph_id}'s draft was saved by someone else; reload it")
        await self._event(
            uow, saved, GraphEventKind.DRAFT_SAVED, actor, now, revision=saved.revision
        )
        return saved

    async def delete(
        self, graph_id: str, *, expected_revision: int | None = None, actor: str
    ) -> DraftDeleted | Conflict | Missing:
        """Discard the draft (at `expected_revision` when given). Published versions are
        untouched."""
        async with self._uow_factory() as uow:
            current = await uow.graph_drafts.get(self._tenant_id, graph_id)
            if current is None:
                return Missing(f"{graph_id} has no draft")
            revision = expected_revision if expected_revision is not None else current.revision
            if current.revision != revision:
                return _stale_revision(graph_id, current.revision, revision)
            try:
                await uow.graph_drafts.delete(self._tenant_id, graph_id, expected_revision=revision)
            except NotFound:
                return Missing(f"{graph_id} has no draft")
            except ConcurrencyConflict:
                return Conflict(f"{graph_id}'s draft was saved by someone else; reload it")
            await self._event(
                uow,
                current,
                GraphEventKind.DRAFT_DELETED,
                actor,
                self._clock.now(),
                revision=revision,
            )
            try:
                await uow.commit()
            except ConcurrencyConflict:
                return Conflict(f"{graph_id}'s draft changed meanwhile; reload it")
        return DraftDeleted(graph_id=graph_id, revision=revision)

    async def _stored_kind(self, uow: UnitOfWork, graph_id: str) -> GraphKindName | None:
        page = await uow.graphs.list_versions(self._tenant_id, graph_id, limit=1)
        return page.items[0].kind if page.items else None

    async def _event(
        self,
        uow: UnitOfWork,
        draft: GraphDraft,
        event: GraphEventKind,
        actor: str,
        at: datetime,
        *,
        version: int | None = None,
        **details: JsonValue,
    ) -> None:
        """Append the audit event, stamped `at` (the time the draft row records too)."""
        await uow.graph_events.append(
            GraphEvent(
                event_id=self._ids.new(),
                tenant_id=self._tenant_id,
                graph_id=draft.graph_id,
                version=version,
                kind=event,
                actor=actor,
                at=at,
                details=details,
            )
        )


def skeleton(graph_id: str, kind: GraphKindName, *, version: int) -> dict[str, JsonValue]:
    """The smallest document of `kind` that validates: a root graph with one intent that
    replies and completes, or a subgraph with one outcome that completes at once. The root's
    intent id is `<GRAPH_ID>_REQUEST` (upper case, like the seeded graphs' intents), so it
    rarely meets an intent another active graph serves; B002 warns if it does, and activation
    would be refused until it is renamed."""
    title = graph_id.replace("_", " ").capitalize()
    header: dict[str, JsonValue] = {
        "id": graph_id,
        "version": version,
        "kind": kind.value,
        "title": title,
    }
    if kind is GraphKindName.SUBGRAPH:
        return {
            "graph": header,
            "interface": {"inputs": {}, "outputs": {}, "outcomes": ["DONE"]},
            "entry": "done",
            "nodes": {"done": {"type": "COMPLETE", "outcome": "DONE"}},
        }
    return {
        "graph": header,
        "intents": [
            {
                "id": f"{graph_id.upper()}_REQUEST",
                "description": title,
                "examples": {"en": [title.lower()]},
            }
        ],
        "entry": "reply",
        "defaults": {"prompt_ttl": "24h", "on_prompt_expired": "done"},
        "nodes": {
            "reply": {"type": "RESPOND", "message": "reply", "edges": {"next": "done"}},
            "done": {"type": "COMPLETE", "outcome": "DONE"},
        },
        "responses": {"reply": {"mode": "TEMPLATE", "text": {"en": {"default": title}}}},
    }


def _already_drafted(graph_id: str) -> Conflict:
    return Conflict(f"{graph_id} already has a draft; edit it or delete it first")


def _stale_revision(graph_id: str, stored: int, expected: int) -> Conflict:
    return Conflict(f"{graph_id}'s draft is at revision {stored}, not {expected}; reload it")
