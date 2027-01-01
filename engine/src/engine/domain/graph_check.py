"""Scenario check runs of a graph draft (`graph_check_run`): the publish gate.

A run is requested for one draft revision and candidate checksum (the draft's spec and
scenarios, `candidate_checksum`), claimed by a worker under a lease, and finished with a
report. A gate matches a run only for exactly the content it checked, so any later save that
changes the spec or the scenarios makes the run stale, and so does a deleted and recreated
draft.
"""

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import NewType
from uuid import UUID

from engine.domain.values import JsonValue

CheckRunId = NewType("CheckRunId", UUID)


class CheckRunKind(StrEnum):
    GATE = "GATE"
    EXPLORE = "EXPLORE"


class CheckRunStatus(StrEnum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    PASSED = "PASSED"
    FAILED = "FAILED"
    ERROR = "ERROR"

    @property
    def is_final(self) -> bool:
        return self in FINAL_CHECK_STATUSES


FINAL_CHECK_STATUSES = frozenset(
    {CheckRunStatus.PASSED, CheckRunStatus.FAILED, CheckRunStatus.ERROR}
)


@dataclass(frozen=True, slots=True, kw_only=True)
class CheckRun:
    check_id: CheckRunId
    tenant_id: str
    graph_id: str
    draft_revision: int | None
    """The draft revision the run checks; None for a run of a published version."""
    candidate_checksum: str
    """`candidate_checksum(spec, scenarios)` of the draft content the run checks (for a
    version, of that version's stored content)."""
    status: CheckRunStatus
    requested_at: datetime
    requested_by: str
    kind: CheckRunKind = CheckRunKind.GATE
    suggestion_ids: tuple[UUID, ...] = ()
    scenario_ids: tuple[str, ...] = ()
    lease_owner: str | None = None
    lease_expires_at: datetime | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    report: Mapping[str, JsonValue] | None = None
    """Per scenario: status, failures, model use (written by the checker)."""
    attempts: int = 0
    """How many times a worker claimed the run (`claim_next` adds one per claim)."""
    graph_version: int | None = None
    """A run of a published version's own tests: the version, else None. Exactly
    one of `draft_revision` and `graph_version` is set. A version run never counts for a
    publish: the gate reads only runs of the draft's current revision."""


def candidate_checksum(
    spec: Mapping[str, JsonValue],
    scenarios: Sequence[JsonValue],
    *,
    fixtures: Mapping[str, JsonValue] | None = None,
    scenario_ids: Sequence[str] = (),
) -> str:
    """Hash of the canonical candidate JSON, including resolved fixture content when present."""
    document: dict[str, JsonValue] = {"spec": dict(spec), "scenarios": list(scenarios)}
    if fixtures:
        document["fixtures"] = dict(fixtures)
    if scenario_ids:
        selected: list[JsonValue] = [*sorted(scenario_ids)]
        document["scenario_ids"] = selected
    canonical = json.dumps(document, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()
