"""`ValidationService`: a candidate judged as its next version, with cross-graph checks
(`/validate`), and the as-you-type expression and template checks."""

from engine.application.builder.results import Missing
from engine.application.builder.validation import ValidationReport
from engine.domain.graph_record import GraphDraft, GraphKindName
from engine.domain.values import JsonValue
from engine.graph.compiled import GraphRef
from engine.graph.diagnostics import Diagnostic
from engine.graph.tools import Readiness, TargetEnvironment
from engine.runtime.graphs import spec_document
from tests.builder.services.conftest import ACTOR, Builder, draft_of

LOCAL = TargetEnvironment.LOCAL


def _codes(report: ValidationReport | Missing) -> dict[str, str]:
    """yaml_path → code of every error."""
    assert isinstance(report, ValidationReport)
    return {d.yaml_path: d.code for d in report.errors}


async def _save(builder: Builder, draft: GraphDraft, spec: dict[str, JsonValue]) -> GraphDraft:
    saved = await builder.drafts.save(
        draft.graph_id,
        spec=spec,
        layout=draft.layout,
        scenarios=draft.scenarios,
        expected_revision=draft.revision,
        actor=ACTOR,
    )
    assert isinstance(saved, GraphDraft)
    return saved


def _survey_calling(builder: Builder, graph_id: str, ref: str) -> dict[str, JsonValue]:
    """A copy of `toy_survey@1`'s spec as `graph_id`, its `rate` node pinned to `ref`."""
    stored = builder.registry.require("toy_survey@1")
    spec = spec_document(stored.spec)
    header = spec["graph"]
    nodes = spec["nodes"]
    intents = spec["intents"]
    assert isinstance(header, dict)
    assert isinstance(nodes, dict)
    assert isinstance(intents, list)
    rate = nodes["rate"]
    assert isinstance(rate, dict)
    return {
        **spec,
        "graph": {**header, "id": graph_id},
        "intents": [
            {**intent, "id": f"{graph_id}_intent"} for intent in intents if isinstance(intent, dict)
        ],
        "nodes": {**nodes, "rate": {**rate, "graph": ref}},
    }


async def test_a_draft_copied_from_a_version_is_judged_as_the_next_version(
    seeded: Builder,
) -> None:
    await draft_of(seeded, "toy_rating", 1)

    report = await seeded.validation.validate_draft("toy_rating", target=LOCAL)

    assert isinstance(report, ValidationReport)
    assert report.is_valid
    assert report.candidate == "toy_rating@2"
    assert report.graph is not None
    assert str(report.graph.ref) == "toy_rating@2"


async def test_validating_a_missing_draft_is_missing(builder: Builder) -> None:
    assert isinstance(await builder.validation.validate_draft("ghost", target=LOCAL), Missing)


async def test_diagnostics_carry_the_yaml_path_of_the_problem(seeded: Builder) -> None:
    draft = await draft_of(seeded, "toy_survey", 1)
    spec = dict(draft.spec)
    nodes = spec["nodes"]
    assert isinstance(nodes, dict)
    greet = nodes["greet"]
    assert isinstance(greet, dict)
    await _save(
        seeded,
        draft,
        {**spec, "nodes": {**nodes, "greet": {**greet, "edges": {"next": "nowhere"}}}},
    )

    codes = _codes(await seeded.validation.validate_draft("toy_survey", target=LOCAL))

    assert codes.get("nodes.greet.edges.next") == "V002"


async def test_an_unparsable_document_reports_structure_errors(builder: Builder) -> None:
    report = await builder.validation.validate_document(
        {"graph": {"id": "broken", "version": 1, "kind": "ROOT"}, "nodes": {}}, target=LOCAL
    )

    assert report.graph is None
    assert not report.is_valid
    assert {d.code for d in report.errors} == {"V001"}
    assert report.candidate == "broken@1"


async def test_subgraph_references_resolve_against_the_stored_graphs(seeded: Builder) -> None:
    good = await seeded.validation.validate_document(
        _survey_calling(seeded, "caller", "toy_rating@1"), target=LOCAL
    )
    unknown = await seeded.validation.validate_document(
        _survey_calling(seeded, "caller", "toy_rating@9"), target=LOCAL
    )

    assert good.is_valid, [d.render() for d in good.errors]
    assert good.candidate == "caller@1"
    assert _codes(unknown)["nodes.rate.graph"] == "V012"


async def test_pinning_a_retired_subgraph_is_an_error(seeded: Builder) -> None:
    await seeded.lifecycle.retire(GraphRef("toy_rating", 1), actor=ACTOR)
    await seeded.loader.load()

    report = await seeded.validation.validate_document(
        _survey_calling(seeded, "caller", "toy_rating@1"), target=LOCAL
    )

    assert _codes(report)["nodes.rate.graph"] == "B003"


async def test_an_intent_served_by_another_active_root_is_a_clash_warning(
    seeded: Builder,
) -> None:
    """B002 is read from the database and only warns: the version may be published, but
    activating it is refused under the activation lock (see test_publishing)."""
    clashing = _survey_calling(seeded, "caller", "toy_rating@1")
    clashing["intents"] = [
        {"id": "toy_survey", "description": "the same intent", "examples": {"en": ["survey"]}}
    ]

    report = await seeded.validation.validate_document(clashing, target=LOCAL)
    own = await seeded.validation.validate_document(
        _survey_calling(seeded, "toy_survey", "toy_rating@1") | {"intents": clashing["intents"]},
        target=LOCAL,
    )

    clash = next(d for d in report.warnings if d.code == "B002")
    assert clash.yaml_path == "intents[0].id"
    assert "toy_survey@1" in clash.message
    assert report.is_valid
    assert not [d for d in own.diagnostics if d.code == "B002"]  # its own active version


async def test_the_draft_must_keep_its_graph_id_and_kind(seeded: Builder) -> None:
    draft = await draft_of(seeded, "toy_survey", 1)
    header = draft.spec["graph"]
    assert isinstance(header, dict)
    await _save(seeded, draft, {**draft.spec, "graph": {**header, "id": "renamed"}})

    codes = _codes(await seeded.validation.validate_draft("toy_survey", target=LOCAL))

    assert codes["graph.id"] == "B001"


async def test_a_graph_id_keeps_the_kind_it_is_stored_with(seeded: Builder) -> None:
    created = await seeded.drafts.create("toy_rating", kind=GraphKindName.SUBGRAPH, actor=ACTOR)
    assert isinstance(created, GraphDraft)
    as_root = _survey_calling(seeded, "toy_rating", "toy_rating@1")

    report = await seeded.validation.validate_document(as_root, target=LOCAL)

    assert _codes(report)["graph.kind"] == "B001"


async def test_the_target_environment_changes_readiness_checks(builder: Builder) -> None:
    """An ASSUMED operation (built against an assumed contract) is accepted in `local` only
    (V014)."""
    created = await builder.drafts.create("reader", kind=GraphKindName.ROOT, actor=ACTOR)
    assert isinstance(created, GraphDraft)
    assumed = next(
        tool
        for tool in builder.catalog.tools()
        if tool.readiness[TargetEnvironment.LOCAL] is Readiness.ASSUMED
        and not tool.op_class.is_write
    )
    header = created.spec["graph"]
    nodes = created.spec["nodes"]
    assert isinstance(header, dict)
    assert isinstance(nodes, dict)
    inputs: dict[str, JsonValue] = {f.name: "'x'" for f in assumed.inputs if f.required}
    reply: dict[str, JsonValue] = {"type": "RESPOND", "message": "reply", "edges": {"next": "read"}}
    read: dict[str, JsonValue] = {
        "type": "FETCH",
        "calls": {"one": {"tool": assumed.name, "input": inputs}},
        "edges": {"next": "done", "error": "done"},
    }
    spec: dict[str, JsonValue] = {
        **created.spec,
        "graph": {**header, "connectors": [assumed.package]},
        "nodes": {**nodes, "reply": reply, "read": read},
    }
    await _save(builder, created, spec)

    local = await builder.validation.validate_draft("reader", target=TargetEnvironment.LOCAL)
    prod = await builder.validation.validate_draft("reader", target=TargetEnvironment.PROD)

    assert "V014" not in {d.code for d in _errors(local)}
    assert "V014" in {d.code for d in _errors(prod)}


def _errors(report: ValidationReport | Missing) -> tuple[Diagnostic, ...]:
    assert isinstance(report, ValidationReport)
    return report.errors


def test_an_expression_is_compiled_and_its_paths_resolved_against_the_document(
    seeded: Builder,
) -> None:
    document = _survey_calling(seeded, "caller", "toy_rating@1")
    check = seeded.validation.validate_expression

    assert check("ctx.rating == '5'", document=document) == ()
    assert check("size(item) > 0", local_names=frozenset({"item"}), document=document) == ()
    syntax = check("ctx.rating ==", document=document, yaml_path="nodes.x.guard")
    assert [(d.code, d.yaml_path) for d in syntax] == [("V005", "nodes.x.guard")]
    assert [d.code for d in check("ctx.nope == 1", document=document)] == ["V006"]
    assert [d.code for d in check("ctx.verdict.sad", document=document)] == ["V005"]
    assert [d.code for d in check("params.missing", document=document)] == ["V005"]
    assert [d.code for d in check("input.topic", document=document)] == ["V005"]  # ROOT: no input
    assert [d.code for d in check("turn.nope", document=document)] == ["V005"]
    assert check("ctx.anything.at.all") == ()  # without a document only syntax and names


def test_expressions_see_connector_functions_and_the_local_names_given(builder: Builder) -> None:
    check = builder.validation.validate_expression

    assert check("reserve.is_account_id(value)", local_names=frozenset({"value"})) == ()
    assert [d.code for d in check("reserve.is_account_id(value)")] == [
        "V005"
    ]  # `value` not in scope
    assert [d.code for d in check("nope.fn(1)")] == ["V005"]


def test_a_template_is_parsed_and_its_variables_and_filters_checked(seeded: Builder) -> None:
    document = _survey_calling(seeded, "caller", "toy_rating@1")
    check = seeded.validation.validate_template

    assert check("Hi {{ ctx.name | upper }}", document=document) == ()
    assert [d.code for d in check("{% if %}", document=document)] == ["V011"]
    messages = [
        d.message
        for d in check("{{ ctx.nope }} {{ stranger }} {{ ctx.name | shout }}", document=document)
    ]
    assert messages == [
        "template reads unknown variable 'stranger'",
        "template reads undeclared ctx.nope",
        "template uses unknown filter 'shout'",
    ]
