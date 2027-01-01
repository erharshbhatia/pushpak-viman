"""`CatalogService`: what the builder's palettes and forms offer (`/catalog/*`)."""

from engine.domain.inbox import EventKind
from engine.graph.compiled import GraphRef
from engine.graph.tools import OpClass, Readiness, TargetEnvironment
from tests.builder.services.conftest import ACTOR, Builder


def test_node_types_list_all_eighteen_with_groups_edges_and_runnability(builder: Builder) -> None:
    types = {info.type: info for info in builder.catalog.node_types()}

    assert len(types) == 18
    assert [name for name, info in types.items() if not info.runnable] == []
    assert types["ACT"].group == "effect"
    assert types["ACT"].required_edges == ("confirmed", "failed", "unknown")
    assert types["COLLECT"].group == "dialogue"
    assert types["COLLECT"].optional_edges == ("attachment",)
    assert "bounded" in types["COLLECT"].traits
    assert "asks_question" in types["COLLECT"].traits
    assert types["FETCH"].optional_edge_prefixes == ("business_error.",)
    # A blank CHOOSE has no fixed answers, so `next` is required and `choice.<value>`
    # labels come from a node's own `choices`, never from a prefix (V016 checks each answer).
    assert (types["CHOOSE"].required_edges, types["CHOOSE"].optional_edge_prefixes) == (
        ("next",),
        (),
    )
    assert types["WAIT_EVENT"].traits == ("wait", "pauses")
    assert types["SUBGRAPH"].any_label is True
    assert types["COMPLETE"].group == types["FAIL"].group == "sink"
    assert types["COMPLETE"].common_edges == ("error", "skip", "timeout", "unknown")
    assert {info.group for info in types.values()} == {
        "dialogue",
        "data",
        "ai",
        "effect",
        "async",
        "hierarchy",
        "sink",
    }


def test_json_schemas_generate_for_every_node_type_and_the_whole_graph(builder: Builder) -> None:
    for info in builder.catalog.node_types():
        schema = builder.catalog.node_type_schema(info.type)
        assert schema is not None, info.type
        assert schema["type"] == "object", info.type
    assert builder.catalog.node_type_schema("NOPE") is None

    graph = builder.catalog.graph_schema()
    properties = graph["properties"]
    assert isinstance(properties, dict)
    nodes = properties["nodes"]
    assert isinstance(nodes, dict)
    union = nodes["additionalProperties"]
    assert isinstance(union, dict)
    assert "oneOf" in union
    assert "discriminator" in union
    definitions = graph["$defs"]
    assert isinstance(definitions, dict)
    assert "ActSpec" in definitions
    assert "NodeSpecBase" not in definitions


def test_tools_come_from_the_extension_hook_with_readiness_per_environment(
    builder: Builder,
) -> None:
    tools = {tool.name: tool for tool in builder.catalog.tools()}

    counter = tools["engine.counter.get"]
    assert counter.package == "engine"
    assert counter.op_class is OpClass.READ
    assert [f.name for f in counter.inputs] == ["namespace", "subject"]
    assert counter.output == "engine.Counter"
    assert counter.readiness[TargetEnvironment.PROD] is Readiness.READY
    connector_tools = [tool for tool in tools.values() if tool.package != "engine"]
    assert {tool.name for tool in connector_tools if not tool.op_class.is_write} == {
        "accounts.find_by_phone",
        "accounts.get",
        "renewals.get_status",
        "reports.get_utilisation",
        "reservations.get_quote",
        "reservations.list_due",
        "tickets.list",
    }
    assert {tool.name for tool in connector_tools if tool.op_class.is_write} == {
        "feedback.save",
        "renewals.create",
        "tickets.create",
    }
    assert all(set(tool.readiness) == set(TargetEnvironment) for tool in tools.values())
    # Declared business error codes, sorted; built-in tools declare none.
    assert tools["renewals.create"].business_errors == ("ALREADY_RENEWED", "NOT_FOUND")
    assert tools["accounts.get"].business_errors == ("NOT_FOUND",)
    unconfirmed = tools["reports.get_utilisation"].readiness
    assert unconfirmed[TargetEnvironment.UAT] is Readiness.ASSUMED
    assert counter.business_errors == ()


def test_tools_carry_plain_titles_groups_identity_and_labels(builder: Builder) -> None:
    """What the builder shows instead of operation names, field names and codes."""
    tools = {tool.name: tool for tool in builder.catalog.tools()}

    create = tools["renewals.create"]
    assert create.title == "Request a renewal"
    assert create.group == "Renewals"
    assert create.description
    assert create.business_error_labels["ALREADY_RENEWED"] == "This reservation is already renewed"
    channel = next(field for field in create.inputs if field.name == "channel")
    assert channel.title == "Send to"
    assert channel.enum_labels == {"EMAIL": "Email", "CONSOLE": "Console", "SLACK": "Slack"}
    assert create.identity_inputs == ("account_id", "reservation_id")
    assert tools["feedback.save"].identity_inputs == ()
    counter = tools["engine.counter.increment"]
    assert (counter.title, counter.group) == ("Add one to a count", "Counters")
    assert counter.identity_inputs == ("namespace", "subject", "event_ref")
    assert all(tool.title and tool.group for tool in tools.values())


def test_tools_list_the_status_updates_they_start(builder: Builder) -> None:
    """A write's declared callbacks, with the event source's plain name; every
    declared source is a configured event source; reads and other writes declare none."""
    tools = {tool.name: tool for tool in builder.catalog.tools()}
    sources = {s.name for s in builder.catalog.event_sources()}

    (decision,) = tools["renewals.create"].callbacks
    assert (decision.source, decision.reference, decision.title) == (
        "renewal",
        "request_id",
        "Renewal decisions",
    )
    with_callbacks = {name for name, tool in tools.items() if tool.callbacks}
    assert with_callbacks == {"renewals.create"}
    assert all(c.source in sources for t in tools.values() for c in t.callbacks)


def test_type_fields_carry_enum_value_labels(builder: Builder) -> None:
    types = {t.name: t for t in builder.catalog.types()}
    status = next(f for f in types["reserve.RenewalEvent"].fields if f.name == "status")

    assert status.enum_labels["PENDING"] == "Waiting for approval"
    pool = next(f for f in types["reserve.DueReservation"].fields if f.name == "pool")
    assert pool.enum_labels["FLEX"] == "Flexible GPU hours"


def test_types_functions_filters_and_enums(builder: Builder) -> None:
    types = {t.name: t for t in builder.catalog.types()}
    assert "count" in {f.name for f in types["engine.Counter"].fields}
    assert any(name.startswith("reserve.") for name in types)
    assert types["engine.Counter"].namespace == "engine"

    functions = {f.name: f for f in builder.catalog.functions()}
    assert functions["first"].arity == 1
    assert functions["first"].may_return_unknown
    assert functions["reserve.is_account_id"].namespace == "reserve"

    assert "inr" in builder.catalog.filters()
    enums = builder.catalog.enums()
    assert enums.fact_sources == ("ENTERPRISE", "CUSTOMER", "MODEL", "COMPUTED")
    assert enums.freshness_classes == ("NEAR", "REALTIME", "SLOW", "STATIC")
    assert enums.target_environments == ("local", "uat", "prod")
    assert enums.graph_kinds == ("ROOT", "SUBGRAPH")


def test_event_sources_come_from_the_configured_file(builder: Builder) -> None:
    sources = {s.name: s for s in builder.catalog.event_sources()}

    decision = sources["renewal"]
    assert decision.kind is EventKind.AUTHORITATIVE
    assert decision.payload_model == "tests.reserve.models:RenewalEvent"
    assert {"request_id", "status", "price", "occurred_at"} <= set(decision.payload_fields)
    # A plain name, the body's graph type, and the statuses in order with labels.
    assert decision.title == "Renewal decisions"
    assert decision.payload_type == "reserve.RenewalEvent"
    assert decision.status_field == "status"
    assert [s.value for s in decision.statuses][:2] == ["PENDING", "APPROVED"]
    assert decision.statuses[0].label == "Waiting for approval"
    hint = sources["approval_page"]
    assert hint.kind is EventKind.HINT
    assert hint.correlation_source == "renewal"
    labels = {s.value: s.label for s in hint.statuses}
    assert labels["clicked_approve"] == "Approve was clicked (not yet confirmed)"


async def test_subgraphs_are_published_versions_with_their_interface(seeded: Builder) -> None:
    subgraphs = await seeded.catalog.subgraphs()

    assert [s.ref for s in subgraphs] == ["toy_rating@1"]
    rating = subgraphs[0]
    assert rating.outcomes == ("RATED", "SKIPPED")
    assert [(f.name, f.type, f.required) for f in rating.inputs] == [("topic", "string", True)]
    assert [f.name for f in rating.outputs] == ["rating"]


async def test_retired_subgraph_versions_are_not_offered(seeded: Builder) -> None:
    await seeded.lifecycle.retire(GraphRef("toy_rating", 1), actor=ACTOR)

    assert await seeded.catalog.subgraphs() == ()


def test_every_node_type_schema_offers_an_optional_title(builder: Builder) -> None:
    """`title` is on the node spec base, so every node type's form can show it."""
    for info in builder.catalog.node_types():
        schema = builder.catalog.node_type_schema(info.type)
        assert schema is not None
        properties, required = schema["properties"], schema.get("required", [])
        assert isinstance(properties, dict)
        assert isinstance(required, list)
        assert "title" in properties, info.type
        assert "title" not in required, info.type
