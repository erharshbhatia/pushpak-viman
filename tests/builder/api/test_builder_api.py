"""`/v1/builder/*` endpoint by endpoint: happy paths, the result mapping (Missing 404,
Conflict 409, Refused 422, invalid request 422, missing If-Match 428), ETag and If-Match,
paging, problem-JSON, `X-Actor` in the audit trail, and the loopback peer check."""

from typing import Any
from uuid import UUID

import httpx

from engine.bootstrap import build_builder_services
from engine.domain.graph_check import CheckRunStatus
from engine.entrypoints.api.builder import parse_revision
from tests.builder.api.conftest import (
    BASE,
    CLIENT_HEADERS,
    PREFIX,
    SCENARIOS,
    BuilderApi,
    assert_problem,
    router_app,
)
from tests.reserve.extension import install

# --- catalog -----------------------------------------------------------------------------------


async def test_node_types_list_every_type_and_which_ones_run(api: BuilderApi) -> None:
    response = await api.client.get(f"{PREFIX}/catalog/node-types")

    assert response.status_code == 200
    types = {t["type"]: t for t in response.json()}
    assert len(types) == 18
    assert [name for name, info in types.items() if info["runnable"] is not True] == []
    assert types["FETCH"]["group"] == "data"
    assert "next" in types["RESPOND"]["required_edges"]


async def test_node_type_schema_and_unknown_type(api: BuilderApi) -> None:
    schema = await api.client.get(f"{PREFIX}/catalog/node-types/RESPOND/schema")
    unknown = await api.client.get(f"{PREFIX}/catalog/node-types/NOPE/schema")

    assert schema.status_code == 200
    assert "message" in schema.json()["properties"]
    assert_problem(unknown, 404, "NOT_FOUND")


async def test_graph_schema_types_nodes_by_the_node_union(api: BuilderApi) -> None:
    response = await api.client.get(f"{PREFIX}/catalog/graph-schema")

    assert response.status_code == 200
    body = response.json()
    assert {"graph", "nodes"} <= set(body["properties"])


async def test_tools_types_functions_filters_and_enums(api: BuilderApi) -> None:
    tools = (await api.client.get(f"{PREFIX}/catalog/tools")).json()
    types = (await api.client.get(f"{PREFIX}/catalog/types")).json()
    functions = (await api.client.get(f"{PREFIX}/catalog/functions")).json()
    filters = (await api.client.get(f"{PREFIX}/catalog/filters")).json()
    enums = (await api.client.get(f"{PREFIX}/catalog/enums")).json()

    by_name = {t["name"]: t for t in tools}
    assert by_name["accounts.find_by_phone"]["op_class"] == "READ"
    assert set(by_name["accounts.find_by_phone"]["readiness"]) == {"local", "uat", "prod"}
    assert by_name["accounts.find_by_phone"]["business_errors"] == []
    assert by_name["renewals.create"]["business_errors"] == ["ALREADY_RENEWED", "NOT_FOUND"]
    assert "reserve.Account" in {t["name"] for t in types}
    # Plain labels on the wire.
    renew = by_name["renewals.create"]
    assert renew["title"] == "Request a renewal"
    assert renew["group"] == "Renewals"
    assert renew["identity_inputs"] == ["account_id", "reservation_id"]
    assert renew["business_error_labels"]["ALREADY_RENEWED"] == (
        "This reservation is already renewed"
    )
    # The status updates a write starts, with the source's plain name.
    assert renew["callbacks"] == [
        {
            "source": "renewal",
            "reference": "request_id",
            "title": "Renewal decisions",
        }
    ]
    assert by_name["accounts.find_by_phone"]["callbacks"] == []
    channel = next(f for f in renew["inputs"] if f["name"] == "channel")
    assert channel["title"] == "Send to"
    assert channel["enum_labels"]["CONSOLE"] == "Console"
    update = next(t for t in types if t["name"] == "reserve.RenewalEvent")
    status = next(f for f in update["fields"] if f["name"] == "status")
    assert status["enum_labels"]["APPROVED"] == "Approved"
    assert "reserve.is_account_id" in {f["name"] for f in functions}
    assert "mask" in filters
    assert enums["graph_kinds"] == ["ROOT", "SUBGRAPH"]
    assert "prod" in enums["target_environments"]


async def test_subgraphs_and_event_sources(api: BuilderApi) -> None:
    subgraphs = (await api.client.get(f"{PREFIX}/catalog/subgraphs")).json()
    sources = (await api.client.get(f"{PREFIX}/catalog/event-sources")).json()

    [rating] = subgraphs
    assert rating["ref"] == "toy_rating@1"
    assert rating["outcomes"] == ["RATED", "SKIPPED"]
    assert {s["name"] for s in sources} == {"renewal", "approval_page"}
    decision = next(s for s in sources if s["name"] == "renewal")
    assert decision["title"] == "Renewal decisions"
    assert decision["payload_type"] == "reserve.RenewalEvent"
    assert {"value": "APPROVED", "label": "Approved"} in decision["statuses"]


async def test_teams_come_from_the_teams_file(api: BuilderApi) -> None:
    teams = (await api.client.get(f"{PREFIX}/catalog/teams")).json()

    assert [t["name"] for t in teams] == [
        "emergency",
        "hardware_engineering",
        "platform_support",
        "capacity_team",
        "billing_support",
        "customer_support",
    ]
    assert teams[1]["title"] == "GPU hardware engineers"
    assert teams[1]["reasons"]


# --- graphs --------------------------------------------------------------------------------------


async def test_graph_list_version_and_usage(api: BuilderApi) -> None:
    await api.draft("fresh_graph", from_version=None)

    graphs = {g["graph_id"]: g for g in (await api.client.get(f"{PREFIX}/graphs")).json()}
    version = await api.client.get(f"{PREFIX}/graphs/toy_survey/versions/1")
    usage = await api.client.get(f"{PREFIX}/graphs/toy_survey/versions/1/usage")

    assert graphs["toy_survey"]["active"] == 1
    assert graphs["toy_survey"]["versions"][0]["status"] == "PUBLISHED"
    assert graphs["fresh_graph"] == {
        "graph_id": "fresh_graph",
        "kind": "ROOT",
        "title": "Fresh graph",
        "versions": [],
        "active": None,
        "draft_revision": 1,
    }
    assert version.status_code == 200
    assert version.json()["spec"]["graph"]["id"] == "toy_survey"
    assert version.json()["checksum"]
    assert usage.json() == {
        "ref": "toy_survey@1",
        "kind": "ROOT",
        "status": "PUBLISHED",
        "is_active": True,
        "open_traversals": 0,
    }


async def test_callers_of_a_subgraph_version(api: BuilderApi) -> None:
    """Which stored versions and drafts pin a subgraph version."""
    await api.draft()  # the toy_survey draft, from v1, pins toy_rating@1 too

    rating = await api.client.get(f"{PREFIX}/graphs/toy_rating/versions/1/callers")
    survey = await api.client.get(f"{PREFIX}/graphs/toy_survey/versions/1/callers")

    assert rating.json() == {
        "ref": "toy_rating@1",
        "callers": [
            {
                "ref": "toy_survey@1",
                "graph_id": "toy_survey",
                "version": 1,
                "status": "PUBLISHED",
                "is_active": True,
                "nodes": ["rate"],
            }
        ],
        "drafts": [{"graph_id": "toy_survey", "revision": 1, "nodes": ["rate"]}],
    }
    assert survey.json() == {"ref": "toy_survey@1", "callers": [], "drafts": []}


async def test_unknown_versions_are_404(api: BuilderApi) -> None:
    for path in (
        "/graphs/toy_survey/versions/9",
        "/graphs/toy_survey/versions/9/usage",
        "/graphs/toy_rating/versions/9/callers",
        "/graphs/nope/versions/1/export",
    ):
        assert_problem(await api.client.get(f"{PREFIX}{path}"), 404, "NOT_FOUND")
    bad = await api.client.get(f"{PREFIX}/graphs/toy_survey/versions/0")
    assert_problem(bad, 422, "BAD_REQUEST")


async def test_export_returns_yaml(api: BuilderApi) -> None:
    graph = await api.client.get(f"{PREFIX}/graphs/toy_survey/versions/1/export")
    tests = await api.client.get(f"{PREFIX}/graphs/toy_survey/versions/1/export?file=tests")

    assert graph.status_code == 200
    assert graph.headers["content-type"].startswith("application/yaml")
    assert "id: toy_survey" in graph.text
    assert_problem(tests, 404, "NOT_FOUND")  # the toy graphs have no tests.yaml


async def test_activate_rollback_and_retire(api: BuilderApi) -> None:
    await _publish_v2(api)

    back = await api.client.put(
        f"{PREFIX}/graphs/toy_survey/active", json={"version": 1}, headers={"X-Actor": "ops"}
    )
    again = await api.client.put(f"{PREFIX}/graphs/toy_survey/active", json={"version": 1})
    retired = await api.client.post(
        f"{PREFIX}/graphs/toy_survey/versions/2/retire", json={"confirm": True}
    )

    assert back.json() == {"ref": "toy_survey@1", "previous": 2, "changed": True}
    assert again.json()["changed"] is False
    assert retired.json() == {"ref": "toy_survey@2", "open_traversals": 0}
    usage = (await api.client.get(f"{PREFIX}/graphs/toy_survey/versions/2/usage")).json()
    assert usage["status"] == "RETIRED"


async def test_take_offline_removes_the_active_version_and_is_audited(api: BuilderApi) -> None:
    """`DELETE /graphs/{id}/active`; routing stops offering the graph."""
    active = f"{PREFIX}/graphs/toy_survey/active"

    offline = await api.client.delete(active, headers={"X-Actor": "ops"})
    again = await api.client.delete(active)
    await api.loader.load()
    graphs = (await api.client.get(f"{PREFIX}/graphs")).json()
    events = (await api.client.get(f"{PREFIX}/graphs/toy_survey/events?limit=1")).json()
    subgraph = await api.client.delete(f"{PREFIX}/graphs/toy_rating/active")
    unknown = await api.client.delete(f"{PREFIX}/graphs/nothing_here/active")
    no_header = await api.client.delete(active, headers={"X-Builder-Client": ""})
    back = await api.client.put(active, json={"version": 1})

    assert offline.status_code == 200, offline.text
    assert offline.json() == {
        "graph_id": "toy_survey",
        "previous": 1,
        "changed": True,
        "open_traversals": 0,
        "notes": [],
    }
    assert again.json()["changed"] is False
    assert again.json()["previous"] is None
    assert [g["active"] for g in graphs if g["graph_id"] == "toy_survey"] == [None]
    assert api.registry.active("toy_survey") is None
    assert (events["items"][0]["kind"], events["items"][0]["actor"]) == ("DEACTIVATED", "ops")
    assert "subgraph" in assert_problem(subgraph, 422, "NOT_ACTIVATABLE")["detail"]
    assert_problem(unknown, 404, "NOT_FOUND")
    assert_problem(no_header, 403, "CROSS_SITE")
    assert back.json() == {"ref": "toy_survey@1", "previous": None, "changed": True}


async def test_lifecycle_refusals(api: BuilderApi) -> None:
    subgraph = await api.client.put(f"{PREFIX}/graphs/toy_rating/active", json={"version": 1})
    unknown = await api.client.put(f"{PREFIX}/graphs/toy_survey/active", json={"version": 7})
    active = await api.client.post(
        f"{PREFIX}/graphs/toy_survey/versions/1/retire", json={"confirm": True}
    )
    missing = await api.client.post(
        f"{PREFIX}/graphs/toy_survey/versions/7/retire", json={"confirm": True}
    )
    bad_body = await api.client.put(f"{PREFIX}/graphs/toy_survey/active", json={"v": 1})

    assert "subgraph" in assert_problem(subgraph, 422, "REFUSED")["detail"].lower()
    assert_problem(unknown, 404, "NOT_FOUND")
    assert "active version" in assert_problem(active, 422, "REFUSED")["detail"]
    assert_problem(missing, 404, "NOT_FOUND")
    assert_problem(bad_body, 422, "BAD_REQUEST")


async def test_events_page_newest_first_and_record_the_actor(api: BuilderApi) -> None:
    await api.draft()
    await api.save("toy_survey", 1)
    headers = {"X-Actor": "alice@example"}
    await api.client.delete(f"{PREFIX}/drafts/toy_survey", headers=headers)

    first = (await api.client.get(f"{PREFIX}/graphs/toy_survey/events?limit=2")).json()
    rest = await api.client.get(
        f"{PREFIX}/graphs/toy_survey/events", params={"cursor": first["next_cursor"]}
    )

    assert [e["kind"] for e in first["items"]] == ["DRAFT_DELETED", "DRAFT_SAVED"]
    assert first["items"][0]["actor"] == "alice@example"
    assert first["items"][1]["actor"] == "local"
    assert rest.json()["items"][0]["kind"] == "DRAFT_CREATED"
    garbage = await api.client.get(f"{PREFIX}/graphs/toy_survey/events?cursor=garbage")
    assert_problem(garbage, 422, "BAD_REQUEST")


async def test_a_malformed_actor_is_rejected(api: BuilderApi) -> None:
    for actor in ("has space", "x" * 65, "<script>"):
        response = await api.client.post(
            f"{PREFIX}/drafts",
            json={"graph_id": "x_graph", "kind": "ROOT"},
            headers={"X-Actor": actor},
        )
        assert_problem(response, 422, "BAD_REQUEST")


# --- drafts --------------------------------------------------------------------------------------


async def test_create_a_copy_with_etag_and_location(api: BuilderApi) -> None:
    response = await api.draft()

    assert response.status_code == 201, response.text
    assert response.headers["ETag"] == '"1"'
    assert response.headers["Location"] == f"{PREFIX}/drafts/toy_survey"
    body = response.json()
    assert (body["revision"], body["base_version"], body["kind"]) == (1, 1, "ROOT")
    assert body["created_by"] == "local"


async def test_create_refusals(api: BuilderApi) -> None:
    await api.draft()

    second = await api.draft()
    kind = await api.draft("toy_rating", kind="ROOT")
    unknown = await api.draft("toy_rating", kind="SUBGRAPH", from_version=5)
    bad_id = await api.draft("Bad-Id", from_version=None)
    bad_body = await api.client.post(f"{PREFIX}/drafts", json={"graph_id": "x", "kind": "NOPE"})

    assert_problem(second, 409, "CONFLICT")
    assert_problem(kind, 422, "KIND_MISMATCH")
    assert_problem(unknown, 404, "NOT_FOUND")
    assert_problem(bad_id, 422, "REFUSED")
    body = assert_problem(bad_body, 422, "BAD_REQUEST")
    assert body["diagnostics"][0]["yaml_path"] == "body.kind"


async def test_read_a_draft_and_404(api: BuilderApi) -> None:
    await api.draft()

    found = await api.client.get(f"{PREFIX}/drafts/toy_survey")
    missing = await api.client.get(f"{PREFIX}/drafts/nope")

    assert found.headers["ETag"] == '"1"'
    assert found.json()["spec"]["graph"]["id"] == "toy_survey"
    assert_problem(missing, 404, "NOT_FOUND")


async def test_list_drafts_pages_by_graph_id(api: BuilderApi) -> None:
    for graph_id in ("c_graph", "a_graph", "b_graph"):
        await api.draft(graph_id, from_version=None)

    first = (await api.client.get(f"{PREFIX}/drafts?limit=2")).json()
    second = (
        await api.client.get(
            f"{PREFIX}/drafts", params={"limit": 2, "cursor": first["next_cursor"]}
        )
    ).json()

    assert [d["graph_id"] for d in first["items"]] == ["a_graph", "b_graph"]
    assert [d["graph_id"] for d in second["items"]] == ["c_graph"]
    assert second["next_cursor"] is None
    assert set(first["items"][0]) == {
        "graph_id",
        "kind",
        "revision",
        "base_version",
        "updated_at",
        "updated_by",
    }
    assert_problem(await api.client.get(f"{PREFIX}/drafts?limit=0"), 422, "BAD_REQUEST")


async def test_save_needs_if_match_and_the_current_revision(api: BuilderApi) -> None:
    await api.draft()

    missing = await api.save("toy_survey", None)
    malformed = await api.client.put(
        f"{PREFIX}/drafts/toy_survey",
        json={"spec": {}},
        headers={"If-Match": '"1", "2"'},
    )
    saved = await api.save("toy_survey", 1, scenarios=SCENARIOS)
    stale = await api.save("toy_survey", 1)
    weak = await api.client.put(
        f"{PREFIX}/drafts/toy_survey",
        json={"spec": saved.json()["spec"]},
        headers={"If-Match": 'W/"2"'},
    )
    changed = await api.client.put(
        f"{PREFIX}/drafts/toy_survey",
        json={"spec": saved.json()["spec"], "layout": {"greet": {"x": 1, "y": 2}}},
        headers={"If-Match": '"2"', "X-Actor": "bob"},
    )

    assert_problem(missing, 428, "PRECONDITION_REQUIRED")
    assert_problem(malformed, 422, "BAD_REQUEST")
    assert saved.status_code == 200
    assert saved.headers["ETag"] == '"2"'
    assert saved.json()["scenarios"] == SCENARIOS
    assert_problem(stale, 409, "CONFLICT")
    assert "weak" in assert_problem(weak, 412, "PRECONDITION_FAILED")["detail"]
    assert changed.headers["ETag"] == '"3"'
    assert changed.json()["layout"] == {"greet": {"x": 1, "y": 2}}
    assert changed.json()["scenarios"] == []
    assert changed.json()["updated_by"] == "bob"


async def test_if_match_star_means_the_draft_exists(api: BuilderApi) -> None:
    await api.draft()
    spec = (await api.client.get(f"{PREFIX}/drafts/toy_survey")).json()["spec"]
    star = {"If-Match": "*"}

    saved = await api.client.put(f"{PREFIX}/drafts/toy_survey", json={"spec": spec}, headers=star)
    no_draft = await api.client.put(f"{PREFIX}/drafts/nope", json={"spec": spec}, headers=star)
    deleted = await api.client.delete(f"{PREFIX}/drafts/toy_survey", headers=star)
    gone = await api.client.delete(f"{PREFIX}/drafts/toy_survey", headers=star)
    weak_delete = await api.client.delete(
        f"{PREFIX}/drafts/toy_survey", headers={"If-Match": 'W/"1"'}
    )

    assert saved.status_code == 200
    assert saved.headers["ETag"] == '"2"'
    assert_problem(no_draft, 412, "PRECONDITION_FAILED")
    assert deleted.json() == {"graph_id": "toy_survey", "revision": 2}
    assert_problem(gone, 412, "PRECONDITION_FAILED")
    assert_problem(weak_delete, 412, "PRECONDITION_FAILED")


async def test_an_invalid_document_can_be_saved(api: BuilderApi) -> None:
    await api.draft()

    saved = await api.save("toy_survey", 1, spec={"graph": {"id": "toy_survey"}, "nodes": 3})

    assert saved.status_code == 200
    assert saved.json()["spec"]["nodes"] == 3


async def test_save_of_a_missing_draft_is_404_and_a_bad_body_422(api: BuilderApi) -> None:
    missing = await api.client.put(
        f"{PREFIX}/drafts/nope", json={"spec": {}}, headers={"If-Match": '"1"'}
    )
    no_spec = await api.client.put(
        f"{PREFIX}/drafts/nope", json={"layout": {}}, headers={"If-Match": '"1"'}
    )
    not_json = await api.client.put(
        f"{PREFIX}/drafts/nope",
        content=b"{not json",
        headers={"If-Match": '"1"', "Content-Type": "application/json"},
    )

    assert_problem(missing, 404, "NOT_FOUND")
    assert_problem(no_spec, 422, "BAD_REQUEST")
    assert_problem(not_json, 422, "BAD_REQUEST")


async def test_delete_with_and_without_if_match(api: BuilderApi) -> None:
    await api.draft()
    await api.draft("toy_rating", kind="SUBGRAPH")

    stale = await api.client.delete(f"{PREFIX}/drafts/toy_survey", headers={"If-Match": '"5"'})
    deleted = await api.client.delete(f"{PREFIX}/drafts/toy_survey", headers={"If-Match": '"1"'})
    unconditional = await api.client.delete(f"{PREFIX}/drafts/toy_rating")
    gone = await api.client.delete(f"{PREFIX}/drafts/toy_survey")

    assert_problem(stale, 409, "CONFLICT")
    assert deleted.json() == {"graph_id": "toy_survey", "revision": 1}
    assert unconditional.json() == {"graph_id": "toy_rating", "revision": 1}
    assert_problem(gone, 404, "NOT_FOUND")


def test_if_match_values() -> None:
    assert [parse_revision(v) for v in ('"3"', "3", " 12 ")] == [3, 3, 12]
    assert [parse_revision(v) for v in ("*", 'W/"3"', '"0"', '"-1"', '"a"', '""', "\uff13")] == [
        None
    ] * 7  # a full-width 3


# --- validation ----------------------------------------------------------------------------------


async def test_validate_a_draft_as_its_next_version(api: BuilderApi) -> None:
    await api.draft()
    valid = await api.client.post(f"{PREFIX}/drafts/toy_survey/validate", json={})
    spec = (await api.client.get(f"{PREFIX}/drafts/toy_survey")).json()["spec"]
    spec["nodes"]["greet"]["edges"]["next"] = "nowhere"
    await api.save("toy_survey", 1, spec=spec)

    broken = await api.client.post(f"{PREFIX}/drafts/toy_survey/validate?env=prod", json={})
    missing = await api.client.post(f"{PREFIX}/drafts/nope/validate", json={})
    bad_env = await api.client.post(f"{PREFIX}/drafts/toy_survey/validate?env=moon", json={})

    assert valid.json() == {
        "target": "local",
        "candidate": "toy_survey@2",
        "valid": True,
        "diagnostics": [],
    }
    body = broken.json()
    assert body["target"] == "prod"
    assert body["valid"] is False
    [edge] = [d for d in body["diagnostics"] if d["yaml_path"] == "nodes.greet.edges.next"]
    assert (edge["code"], edge["severity"]) == ("V002", "error")
    assert_problem(missing, 404, "NOT_FOUND")
    assert_problem(bad_env, 422, "BAD_REQUEST")


async def test_validate_an_unsaved_document(api: BuilderApi) -> None:
    document = (await api.client.get(f"{PREFIX}/graphs/toy_survey/versions/1")).json()["spec"]

    valid = await api.client.post(f"{PREFIX}/validate", json={"document": document})
    unparsable = await api.client.post(f"{PREFIX}/validate", json={"document": {"nodes": []}})

    assert valid.json()["valid"] is True
    assert valid.json()["candidate"] == "toy_survey@2"
    assert unparsable.json()["valid"] is False
    assert unparsable.json()["diagnostics"][0]["code"] == "V001"


async def test_expression_checks_in_the_scope_of_a_draft_or_document(api: BuilderApi) -> None:
    await api.draft()
    document = (await api.client.get(f"{PREFIX}/drafts/toy_survey")).json()["spec"]

    in_draft = await api.client.post(
        f"{PREFIX}/validate/expression",
        json={"source": "ctx.rating == '5'", "graph_id": "toy_survey"},
    )
    unknown_slot = await api.client.post(
        f"{PREFIX}/validate/expression",
        json={"source": "ctx.nope == 1", "document": document, "yaml_path": "nodes.x.when"},
    )
    syntax = await api.client.post(f"{PREFIX}/validate/expression", json={"source": "1 +"})
    no_draft = await api.client.post(
        f"{PREFIX}/validate/expression", json={"source": "true", "graph_id": "nope"}
    )
    both = await api.client.post(
        f"{PREFIX}/validate/expression",
        json={"source": "true", "graph_id": "toy_survey", "document": document},
    )

    assert in_draft.json() == {"valid": True, "diagnostics": []}
    assert unknown_slot.json()["valid"] is False
    assert unknown_slot.json()["diagnostics"][0]["yaml_path"] == "nodes.x.when"
    assert syntax.json()["valid"] is False
    assert_problem(no_draft, 404, "NOT_FOUND")
    assert_problem(both, 422, "BAD_REQUEST")


async def test_the_live_check_warns_on_type_wrong_expressions(api: BuilderApi) -> None:
    """A comparison that is never true is still `valid` (it compiles) but
    carries a V023 warning, so the builder no longer shows a bare tick."""
    await api.draft()

    async def check(source: str) -> dict[str, object]:
        response = await api.client.post(
            f"{PREFIX}/validate/expression", json={"source": source, "graph_id": "toy_survey"}
        )
        body: dict[str, object] = response.json()
        return body

    wrong = await check("count(ctx.verdict) == 1 || ctx.likes == 'yes'")
    fine = await check("count(ctx.rating) > 0 && ctx.likes == true")

    assert wrong["valid"] is True
    diagnostics = wrong["diagnostics"]
    assert isinstance(diagnostics, list)
    assert [(d["code"], d["severity"]) for d in diagnostics] == [
        ("V023", "warning"),
        ("V023", "warning"),
    ]
    assert "ctx.verdict is one local.Verdict" in diagnostics[0]["message"]
    assert "ctx.likes is true/false (bool)" in diagnostics[1]["message"]
    assert fine == {"valid": True, "diagnostics": []}


async def test_template_checks(api: BuilderApi) -> None:
    await api.draft()

    good = await api.client.post(
        f"{PREFIX}/validate/template",
        json={"text": "Hi {{ ctx.name }}", "graph_id": "toy_survey"},
    )
    bad = await api.client.post(
        f"{PREFIX}/validate/template",
        json={"text": "Hi {{ ctx.nope | shout }}", "graph_id": "toy_survey"},
    )

    assert good.json() == {"valid": True, "diagnostics": []}
    messages = [d["message"] for d in bad.json()["diagnostics"]]
    assert any("ctx.nope" in m for m in messages)
    assert any("shout" in m for m in messages)


async def test_scenario_syntax_goes_to_the_checker(api: BuilderApi) -> None:
    good = await api.client.post(f"{PREFIX}/validate/scenarios", json={"scenarios": SCENARIOS})
    bad = await api.client.post(f"{PREFIX}/validate/scenarios", json={"scenarios": [{}]})

    assert good.json() == {"valid": True, "diagnostics": []}
    assert bad.json()["valid"] is False
    assert bad.json()["diagnostics"][0]["yaml_path"] == "scenarios[0].id"


async def test_without_a_checker_scenario_syntax_and_checks_are_refused(api: BuilderApi) -> None:
    services = build_builder_services(
        api.container, api.registry, api.loader, checker=None, extension_hooks=[install]
    )
    transport = httpx.ASGITransport(app=router_app(services))
    async with httpx.AsyncClient(
        transport=transport, base_url=BASE, headers=CLIENT_HEADERS
    ) as client:
        await client.post(
            f"{PREFIX}/drafts", json={"graph_id": "toy_survey", "kind": "ROOT", "from_version": 1}
        )
        syntax = await client.post(f"{PREFIX}/validate/scenarios", json={"scenarios": []})
        check = await client.post(f"{PREFIX}/drafts/toy_survey/checks", json={})

    assert "not configured" in assert_problem(syntax, 422, "REFUSED")["detail"]
    assert "not configured" in assert_problem(check, 422, "REFUSED")["detail"]


# --- checks and publish ----------------------------------------------------------------------


async def test_request_and_read_a_check(api: BuilderApi) -> None:
    await api.draft()
    no_scenarios = await api.client.post(f"{PREFIX}/drafts/toy_survey/checks", json={})
    await api.save("toy_survey", 1, scenarios=SCENARIOS)

    queued = await api.client.post(
        f"{PREFIX}/drafts/toy_survey/checks", json={}, headers={"X-Actor": "carol"}
    )
    check_id = queued.json()["check_id"]
    pending = await api.client.get(f"{PREFIX}/checks/{check_id}")
    await api.runner().run_once()
    finished = await api.client.get(queued.headers["Location"])

    assert_problem(no_scenarios, 422, "NO_SCENARIOS")
    assert queued.status_code == 202
    assert queued.headers["Location"] == f"{PREFIX}/checks/{check_id}"
    assert (queued.json()["status"], queued.json()["draft_revision"]) == ("PENDING", 2)
    assert queued.json()["requested_by"] == "carol"
    assert pending.json()["report"] is None
    assert finished.json()["status"] == CheckRunStatus.PASSED.value
    assert finished.json()["report"]["status"] == "PASSED"
    missing = await api.client.get(f"{PREFIX}/checks/01a0e233-2dc0-7124-b9b0-fcce1a2b8f1f")
    assert_problem(missing, 404, "NOT_FOUND")
    assert_problem(await api.client.get(f"{PREFIX}/checks/nope"), 422, "BAD_REQUEST")
    assert_problem(await api.client.post(f"{PREFIX}/drafts/nope/checks", json={}), 404, "NOT_FOUND")


async def test_run_a_published_versions_tests(api: BuilderApi) -> None:
    """A stored version's own tests run as it is, nothing drafted, never a publish."""
    await api.draft()
    await api.save("toy_survey", 1, scenarios=SCENARIOS)
    await api.passed_check("toy_survey")
    assert (await _publish(api, revision=2)).status_code == 201
    url = f"{PREFIX}/graphs/toy_survey/versions/2/checks"

    queued = await api.client.post(url, json={}, headers={"X-Actor": "dana"})
    await api.runner().run_once()
    finished = await api.client.get(queued.headers["Location"])

    assert queued.status_code == 202, queued.text
    body = queued.json()
    assert (body["graph_version"], body["draft_revision"], body["requested_by"]) == (
        2,
        None,
        "dana",
    )
    assert finished.json()["status"] == "PASSED"
    assert api.checker.calls[-1].candidate.install_version == 2
    assert_problem(
        await api.client.post(f"{PREFIX}/graphs/toy_survey/versions/1/checks", json={}),
        422,
        "NO_SCENARIOS",
    )
    assert_problem(
        await api.client.post(f"{PREFIX}/graphs/toy_survey/versions/9/checks", json={}),
        404,
        "NOT_FOUND",
    )
    explore = await api.client.post(
        url, json={"kind": "EXPLORE", "suggestion_ids": [str(UUID(int=1))]}
    )
    assert_problem(explore, 422, "INVALID")


async def test_subset_gate_runs_only_selected_scenarios_without_allowing_publish(
    api: BuilderApi,
) -> None:
    await api.draft()
    await api.save("toy_survey", 1, scenarios=[*SCENARIOS, {**SCENARIOS[0], "id": "T2"}])
    url = f"{PREFIX}/drafts/toy_survey/checks"

    invalid = await api.client.post(url, json={"scenario_ids": ["bad-one", "bad-two"]})
    assert "bad-one, bad-two" in assert_problem(invalid, 422, "INVALID")["detail"]

    queued = await api.client.post(url, json={"scenario_ids": ["T2"]})
    assert queued.status_code == 202, queued.text
    assert queued.json()["scenario_ids"] == ["T2"]
    await api.runner().run_once()
    run = (await api.client.get(queued.headers["Location"])).json()
    assert run["status"] == "PASSED"
    assert api.checker.calls[-1].candidate.scenarios == ({**SCENARIOS[0], "id": "T2"},)
    assert_problem(await _publish(api, revision=2), 422, "CHECK_MISSING")

    await api.passed_check("toy_survey")
    assert (await _publish(api, revision=2)).status_code == 201


async def test_invalid_scenarios_refuse_a_check_with_diagnostics(api: BuilderApi) -> None:
    await api.draft()
    await api.save("toy_survey", 1, scenarios=[{"title": "no id"}])

    refused = await api.client.post(f"{PREFIX}/drafts/toy_survey/checks", json={})

    body = assert_problem(refused, 422, "INVALID")
    assert body["diagnostics"][0]["code"] == "SCENARIO"


async def test_publish_is_gated_by_a_passed_check_on_the_revision(api: BuilderApi) -> None:
    await api.draft()
    await api.save("toy_survey", 1, scenarios=SCENARIOS)

    unchecked = await _publish(api, revision=2)
    await api.passed_check("toy_survey")
    stale = await _publish(api, revision=1)
    missing = await api.client.post(
        f"{PREFIX}/drafts/nope/publish", json={"revision": 1, "env": "local"}
    )
    published = await _publish(api, revision=2, activate=True, actor="dana")

    assert "check" in assert_problem(unchecked, 422, "CHECK_MISSING")["detail"]
    assert_problem(stale, 409, "CONFLICT")
    assert_problem(missing, 404, "NOT_FOUND")
    assert published.status_code == 201, published.text
    assert published.headers["Location"] == f"{PREFIX}/graphs/toy_survey/versions/2"
    assert published.json() == {
        "ref": "toy_survey@2",
        "version": 2,
        "checksum": published.json()["checksum"],
        "activated": True,
        "previous_active": 1,
        "warnings": [],
    }
    assert_problem(await api.client.get(f"{PREFIX}/drafts/toy_survey"), 404, "NOT_FOUND")
    events = (await api.client.get(f"{PREFIX}/graphs/toy_survey/events")).json()["items"]
    # One `now` for both: newest first by (at, event id), so the pointer's event comes first.
    assert [(e["kind"], e["actor"], e["version"]) for e in events[:2]] == [
        ("ACTIVATED", "dana", 2),
        ("PUBLISHED", "dana", 2),
    ]


async def test_publish_refusals_carry_codes_and_diagnostics(api: BuilderApi) -> None:
    await api.draft("toy_rating", kind="SUBGRAPH")
    await api.save("toy_rating", 1, scenarios=SCENARIOS)
    subgraph = await _publish(api, graph_id="toy_rating", revision=2, activate=True)
    spec = (await api.client.get(f"{PREFIX}/drafts/toy_rating")).json()["spec"]
    spec["nodes"] = {}
    await api.save("toy_rating", 2, spec=spec)

    invalid = await _publish(api, graph_id="toy_rating", revision=3)
    bad_body = await api.client.post(
        f"{PREFIX}/drafts/toy_rating/publish", json={"revision": 0, "extra": 1}
    )

    assert_problem(subgraph, 422, "NOT_ACTIVATABLE")
    body = assert_problem(invalid, 422, "INVALID")
    assert body["diagnostics"]
    assert assert_problem(bad_body, 422, "BAD_REQUEST")["diagnostics"]


async def test_publish_note_is_stored_with_the_version_and_its_event(api: BuilderApi) -> None:
    await api.draft()
    await api.save("toy_survey", 1, scenarios=SCENARIOS)
    await api.passed_check("toy_survey")
    too_long = await _publish(api, revision=2, note="x" * 501)
    empty = await _publish(api, revision=2, note="")
    blank = await _publish(api, revision=2, note="   ")

    published = await _publish(api, revision=2, note="  Ask for the rating first  ")

    assert_problem(too_long, 422, "BAD_REQUEST")
    assert_problem(empty, 422, "BAD_REQUEST")
    assert_problem(blank, 422, "BAD_REQUEST")
    assert published.status_code == 201, published.text
    overview = await _overview(api, "toy_survey")
    assert [(v["version"], v["note"]) for v in overview["versions"]] == [
        (1, None),
        (2, "Ask for the rating first"),
    ]
    detail = (await api.client.get(f"{PREFIX}/graphs/toy_survey/versions/2")).json()
    assert detail["note"] == "Ask for the rating first"
    events = (await api.client.get(f"{PREFIX}/graphs/toy_survey/events")).json()["items"]
    assert (events[0]["kind"], events[0]["details"]["note"]) == (
        "PUBLISHED",
        "Ask for the rating first",
    )


async def test_publish_without_a_note_stores_none(api: BuilderApi) -> None:
    await _publish_v2(api)

    overview = await _overview(api, "toy_survey")
    detail = (await api.client.get(f"{PREFIX}/graphs/toy_survey/versions/2")).json()
    events = (await api.client.get(f"{PREFIX}/graphs/toy_survey/events")).json()["items"]

    assert overview["versions"][-1]["note"] is None
    assert detail["note"] is None
    published = next(e for e in events if e["kind"] == "PUBLISHED" and e["version"] == 2)
    assert "note" not in published["details"]


# --- security ------------------------------------------------------------------------------------


async def test_requests_from_other_machines_are_refused(api: BuilderApi) -> None:
    transport = httpx.ASGITransport(app=router_app(api.services), client=("10.1.2.3", 50000))
    async with httpx.AsyncClient(
        transport=transport, base_url=BASE, headers=CLIENT_HEADERS
    ) as remote:
        catalog = await remote.get(f"{PREFIX}/catalog/node-types")
        write = await remote.post(f"{PREFIX}/drafts", json={"graph_id": "x", "kind": "ROOT"})

    assert_problem(catalog, 403, "NOT_LOCAL")
    assert_problem(write, 403, "NOT_LOCAL")
    assert (await api.client.get(f"{PREFIX}/drafts")).json()["items"] == []


# --- helpers ---------------------------------------------------------------------------------------


async def _publish(
    api: BuilderApi,
    *,
    graph_id: str = "toy_survey",
    revision: int,
    activate: bool = False,
    actor: str = "local",
    note: str | None = None,
) -> httpx.Response:
    body: dict[str, Any] = {"revision": revision, "env": "local", "activate": activate}
    if note is not None:
        body["note"] = note
    return await api.client.post(
        f"{PREFIX}/drafts/{graph_id}/publish", json=body, headers={"X-Actor": actor}
    )


async def _overview(api: BuilderApi, graph_id: str) -> dict[str, Any]:
    graphs = (await api.client.get(f"{PREFIX}/graphs")).json()
    return dict(next(g for g in graphs if g["graph_id"] == graph_id))


async def _publish_v2(api: BuilderApi) -> dict[str, Any]:
    await api.draft()
    await api.save("toy_survey", 1, scenarios=SCENARIOS)
    await api.passed_check("toy_survey")
    published = await _publish(api, revision=2, activate=True)
    assert published.status_code == 201, published.text
    return dict(published.json())
