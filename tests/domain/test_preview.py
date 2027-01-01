"""Preview session values: targets, the frozen snapshot and its stale rule,
session use and expiry, and the clock-advance bounds."""

from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest

from engine.domain.graph_record import GraphKindName
from engine.domain.preview import (
    MAX_CLOCK_ADVANCE,
    DraftTarget,
    PreviewId,
    PreviewSession,
    TargetKind,
    TargetSnapshot,
    VersionTarget,
    clock_advance_refusal,
)

AT = datetime(2026, 10, 3, 10, 0, tzinfo=UTC)
TTL = timedelta(seconds=1800)


def _draft_snapshot() -> TargetSnapshot:
    return TargetSnapshot(
        kind=TargetKind.DRAFT,
        graph_id="toy_survey",
        graph_kind=GraphKindName.ROOT,
        installed_version=2,
        revision=7,
        candidate_checksum="abc",
        base_version=1,
    )


def _session(*, turns: int = 0) -> PreviewSession:
    return PreviewSession(
        preview_id=PreviewId(UUID(int=1)),
        target=_draft_snapshot(),
        channel="web",
        fixture=None,
        user_key="5550000001",
        graphs=("toy_survey@2", "toy_rating@1", "other@3"),
        active=("toy_survey@2", "other@3"),
        notes=(),
        created_at=AT,
        created_by="local",
        last_used_at=AT,
        turns=turns,
    )


def test_targets_know_their_kind() -> None:
    assert DraftTarget(graph_id="g").kind is TargetKind.DRAFT
    assert VersionTarget(graph_id="g", version=3).kind is TargetKind.VERSION


def test_installed_as_names_the_world_version() -> None:
    assert _draft_snapshot().installed_as == "toy_survey@2"


def test_a_draft_snapshot_is_fresh_while_revision_and_content_match() -> None:
    assert not _draft_snapshot().is_stale(7, "abc")


@pytest.mark.parametrize(
    ("revision", "checksum"),
    [(8, "def"), (7, "def"), (8, "abc"), (None, None)],
    ids=["saved", "same-revision-new-content", "new-revision", "deleted"],
)
def test_a_draft_snapshot_goes_stale_once_the_live_draft_differs(
    revision: int | None, checksum: str | None
) -> None:
    assert _draft_snapshot().is_stale(revision, checksum)


def test_a_version_snapshot_never_goes_stale() -> None:
    snapshot = TargetSnapshot(
        kind=TargetKind.VERSION,
        graph_id="toy_survey",
        graph_kind=GraphKindName.ROOT,
        installed_version=1,
        version=1,
    )

    assert not snapshot.is_stale(None, None)


def test_target_ref_names_a_draft_by_revision_and_a_version_by_number() -> None:
    version = TargetSnapshot(
        kind=TargetKind.VERSION,
        graph_id="g",
        graph_kind=GraphKindName.ROOT,
        installed_version=4,
        version=4,
    )

    assert _draft_snapshot().target_ref == "toy_survey@draft:7"
    assert version.target_ref == "g@4"


def test_a_session_names_what_runs_for_each_routed_root() -> None:
    session = _session()

    assert session.ref_of("toy_survey") == "toy_survey@draft:7"
    assert session.ref_of("other") == "other@3"
    assert session.ref_of("toy_rating") is None


def test_a_session_expires_after_its_idle_ttl() -> None:
    session = _session()

    assert session.expires_at(TTL) == AT + TTL
    assert not session.is_expired(AT + TTL - timedelta(seconds=1), TTL)
    assert session.is_expired(AT + TTL, TTL)


def test_use_moves_the_expiry_and_never_back() -> None:
    later = AT + timedelta(minutes=10)

    touched = _session().touched(later)

    assert touched.last_used_at == later
    assert touched.touched(AT).last_used_at == later


def test_a_turn_counts_and_touches() -> None:
    later = AT + timedelta(minutes=1)

    session = _session(turns=4).with_turn(later)

    assert (session.turns, session.last_used_at) == (5, later)
    assert session.turns_left(5) == 0
    assert session.turns_left(3) == 0
    assert session.turns_left(200) == 195


@pytest.mark.parametrize(
    ("delta", "refused"),
    [
        (timedelta(0), True),
        (timedelta(seconds=-1), True),
        (timedelta(seconds=1), False),
        (MAX_CLOCK_ADVANCE, False),
        (MAX_CLOCK_ADVANCE + timedelta(seconds=1), True),
    ],
)
def test_the_clock_moves_forward_at_most_thirty_days(delta: timedelta, refused: bool) -> None:
    assert (clock_advance_refusal(delta) is not None) is refused
