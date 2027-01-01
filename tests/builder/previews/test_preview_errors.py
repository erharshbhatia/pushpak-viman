"""A draft that fails validation is previewable.

- Only blocking errors refuse it: no parse or compile, no way in (V002 on `entry`, V013), a
  mismatched id or kind (B001), or a write-safety error (V008, V009).
- Any other error rides on the session as `draft_errors`; the run goes as far as it can and
  stops at the broken node, which the session's `failure` names with a stable code.
- Isolation holds for such a draft as for any preview: the live store, routing
  and the live connector are untouched.

The end-to-end cases use the real simulator adapter and buttons only (no model call).
"""

import copy
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import httpx
import pytest

from engine.application.builder.ports import FailedVisit
from engine.application.builder.preview_errors import blocking_errors
from engine.application.builder.preview_failures import FailureCode, explain
from engine.bootstrap import Container, build_engine_api
from engine.graph.diagnostics import Diagnostic, Severity
from engine.persistence.memory.store import MemoryStore
from engine.settings import ModelSettings
from simulator.preview import SimulatorPreviewWorlds
from tests.builder.api.conftest import BASE, CLIENT_HEADERS, PREFIX
from tests.builder.checks.conftest import ScriptedChecker
from tests.builder.previews.test_preview_isolation import _option
from tests.reserve.backend import ReserveBackend
from tests.reserve.connector import ReserveConnector

PREVIEWS = f"{PREFIX}/previews"
FIXTURE = "one_account_one_due"
DRAFT = {"kind": "draft", "graph_id": "renew_reservation"}


def _error(code: str, path: str = "nodes.x") -> Diagnostic:
    return Diagnostic(code=code, severity=Severity.ERROR, message="m", yaml_path=path)


def test_blocking_errors_are_no_way_in_identity_and_write_safety() -> None:
    errors = [
        _error("V001"),
        _error("V002", "entry"),
        _error("V002", "nodes.a.edges.next"),
        _error("V003"),
        _error("V006"),
        _error("V008"),
        _error("V009"),
        _error("V013", "intents"),
        _error("V016"),
        _error("B001", "graph.id"),
    ]

    blocking = blocking_errors(errors)

    assert [(e.code, e.yaml_path) for e in blocking] == [
        ("V001", "nodes.x"),
        ("V002", "entry"),
        ("V008", "nodes.x"),
        ("V009", "nodes.x"),
        ("V013", "intents"),
        ("B001", "graph.id"),
    ]


@pytest.mark.parametrize(
    ("reason", "node_type", "code"),
    [
        ("node 'a' has no 'next' edge", "SET", FailureCode.EDGE_MISSING),
        ("node 'a' has no 'unknown' edge", "BRANCH", FailureCode.EDGE_MISSING),
        ("edge 'next' of node 'a' points to missing node 'b'", "SET", FailureCode.NODE_MISSING),
        ("defaults.on_prompt_expired names missing node 'b'", "COLLECT", FailureCode.NODE_MISSING),
        ("DECIDE node 'd' names missing policy 'p'", "DECIDE", FailureCode.POLICY_MISSING),
        ("a guard on edge 'next' of node 'a' is UNKNOWN", "BRANCH", FailureCode.CONDITION_UNKNOWN),
        ("no branch of edge 'next' of node 'a' matched", "BRANCH", FailureCode.NO_BRANCH),
        ("expression failed at node 'a': boom", "SET", FailureCode.EXPRESSION_FAILED),
        ("edge guard failed at node 'a': boom", "SET", FailureCode.EXPRESSION_FAILED),
        ("response 'r' could not be rendered: x", "RESPOND", FailureCode.MESSAGE_NOT_WRITTEN),
        ("graph g@2 is not registered", "SUBGRAPH", FailureCode.PART_MISSING),
        ("VISIT_BUDGET_EXCEEDED", "", FailureCode.LOOP_LIMIT),
        ("PROMPT_EXPIRED", "COLLECT", FailureCode.PROMPT_EXPIRED),
        ("the customer is not eligible", "FAIL", FailureCode.ENDED_WITH_PROBLEM),
        ("something else", "ACT", FailureCode.ENGINE_ERROR),
        ("", "", FailureCode.ENGINE_ERROR),
    ],
)  # fmt: skip
def test_stop_codes_follow_the_runtime_reasons(
    reason: str, node_type: str, code: FailureCode
) -> None:
    """The draft-with-errors stops share the preview failure codes."""
    failed = FailedVisit(
        traversal_id=UUID(int=1),
        graph="g@1",
        node_id="a",
        node_type=node_type,
        reason=reason,
        at=datetime(2026, 10, 4, tzinfo=UTC),
    )
    explained = explain(failed)
    assert explained.reason_code is code
    assert explained.detail == reason
    assert "'" not in explained.message or code is FailureCode.ENDED_WITH_PROBLEM


# --- end to end -------------------------------------------------------------------------------


def _broken(spec: dict[str, Any], change: str) -> dict[str, Any]:
    broken = copy.deepcopy(spec)
    nodes = broken["nodes"]
    if change == "dangling":  # V002 (and V003, V004 follow): an edge to a missing node
        nodes["init_attempts"]["edges"]["next"] = "nowhere"
    elif change == "missing_edge":  # V016: the SET node has no `next` edge
        nodes["init_attempts"]["edges"] = {}
    elif change == "no_idempotency":  # V009: write safety blocks the preview
        del nodes["clear_expired_lock"]["idempotency_key"]
    return broken


async def _save(client: httpx.AsyncClient, change: str) -> dict[str, Any]:
    current = (await client.get(f"{PREFIX}/drafts/renew_reservation")).json()
    saved = await client.put(
        f"{PREFIX}/drafts/renew_reservation",
        json={
            "spec": _broken(current["spec"], change),
            "layout": current["layout"],
            "scenarios": current["scenarios"],
        },
        headers={"If-Match": f'"{current["revision"]}"'},
    )
    assert saved.status_code == 200, saved.text
    return dict(saved.json())


async def _run_to_the_break(client: httpx.AsyncClient, revision: int) -> dict[str, Any]:
    created = await client.post(
        PREVIEWS,
        json={
            "target": {**DRAFT, "revision": revision},
            "fixture": FIXTURE,
            "start": {"intent": "RENEW_RESERVATION"},
        },
    )
    assert created.status_code == 201, created.text
    feed = created.json()
    assert feed["session"]["draft_errors"], "the session lists the errors as warnings"
    assert any("validation error" in note for note in feed["session"]["notes"])
    turn = await client.post(
        f"{PREVIEWS}/{feed['preview_id']}/turns",
        json={"message_id": "m0", "button": _option(feed, "yes")},
    )
    assert turn.status_code == 200, turn.text
    return dict(turn.json())


async def test_a_broken_draft_runs_until_the_broken_node_and_stays_isolated(
    live: Container,
) -> None:
    live_backend = ReserveBackend(live.clock)
    worlds = SimulatorPreviewWorlds(models=ModelSettings(google_api_key=None))
    app = build_engine_api(
        live,
        connectors=[ReserveConnector(live_backend)],
        checker=ScriptedChecker(),
        preview_worlds=worlds,
    )
    assert isinstance(live.db, MemoryStore)

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url=BASE, headers=CLIENT_HEADERS
        ) as client,
    ):
        created = await client.post(
            f"{PREFIX}/drafts",
            json={"graph_id": "renew_reservation", "kind": "ROOT", "from_version": 1},
        )
        assert created.status_code == 201
        dangling = await _save(client, "dangling")
        before = live.db.snapshot()
        stopped = await _run_to_the_break(client, dangling["revision"])
        after_first = live.db.snapshot()

        missing = await _save(client, "missing_edge")
        before_second = live.db.snapshot()
        stopped_again = await _run_to_the_break(client, missing["revision"])
        after_second = live.db.snapshot()

        blocked = await _save(client, "no_idempotency")
        refused = await client.post(
            PREVIEWS, json={"target": {**DRAFT, "revision": blocked["revision"]}}
        )
        publish = await client.post(
            f"{PREFIX}/drafts/renew_reservation/publish", json={"revision": blocked["revision"]}
        )
        graphs = (await client.get(f"{PREFIX}/graphs")).json()

    failure = stopped["session"]["failure"]
    assert failure["node_id"] == "init_attempts"
    assert failure["reason_code"] == "NODE_MISSING"
    assert "does not exist" in failure["message"]
    assert "nowhere" in failure["detail"]
    assert failure["graph"] == "renew_reservation@2"
    codes = {error["code"] for error in stopped["session"]["draft_errors"]}
    assert "V002" in codes

    second = stopped_again["session"]["failure"]
    assert (second["node_id"], second["reason_code"]) == ("init_attempts", "EDGE_MISSING")

    assert refused.status_code == 422
    assert refused.json()["code"] == "INVALID"
    assert {d["code"] for d in refused.json()["diagnostics"]} == {"V009"}
    # Publishing still needs a valid draft and a passing check.
    assert publish.status_code == 422
    assert publish.json()["code"] == "INVALID"

    # The previews wrote nothing live; only the author's own saves did.
    assert after_first == before
    assert after_second == before_second
    assert [g["active"] for g in graphs if g["graph_id"] == "renew_reservation"] == [1]
    assert live_backend.calls == []
