"""`GatewayToolset`: which operations an agent gets, under what names, and what it is told."""

import json

import pytest
from pydantic import BaseModel, ValidationError

from engine.domain.clock import FrozenClock
from engine.domain.ids import IdGenerator
from engine.graph.tools import OpClass, TargetEnvironment
from engine.models.toolset import AgentToolFailure, AgentToolSuccess
from engine.tools.agent_toolset import (
    DescribedToolGateway,
    GatewayToolset,
    ToolsetProblem,
    gateway_toolset,
)
from engine.tools.gateway import ToolGateway
from engine.tools.results import CallScope
from engine.tools.scoped import ScopedTools
from engine.tools.sdk import (
    Connector,
    OperationContext,
    OperationOutcome,
    RawResponse,
    operation,
)
from tests.nodes.depot import SECRET, DepotConnector, HolderQuery, ItemQuery
from tests.nodes.support import TRAVERSAL


def scoped(
    clock: FrozenClock, ids: IdGenerator, *tools: str, connector: Connector | None = None
) -> ScopedTools:
    return ScopedTools(
        ToolGateway([connector or DepotConnector()], clock=clock, target=TargetEnvironment.LOCAL),
        tools=frozenset(tools),
        scope=CallScope(traversal_id=TRAVERSAL, node_id="look", visit_seq=1),
        ids=ids,
    )


def built(tools: DescribedToolGateway, *names: str) -> GatewayToolset:
    toolset = gateway_toolset(tools, names, deadline=None)
    assert isinstance(toolset, GatewayToolset), toolset
    return toolset


def test_each_operation_is_offered_with_its_description_and_request_model(
    frozen_clock: FrozenClock, seeded_ids: IdGenerator
) -> None:
    toolset = built(scoped(frozen_clock, seeded_ids, "depot.get_item"), "depot.get_item")

    (spec,) = toolset.specs()

    assert spec.name == "depot_get_item"
    assert spec.description == "Look up an item\nWhere the item is and who holds it."
    assert spec.request_model is ItemQuery
    assert toolset.operation_name("depot_get_item") == "depot.get_item"
    assert toolset.operation_name("depot_scrap") is None


async def test_a_result_carries_its_evidence_and_withholds_personal_data(
    frozen_clock: FrozenClock, seeded_ids: IdGenerator
) -> None:
    toolset = built(scoped(frozen_clock, seeded_ids, "depot.get_item"), "depot.get_item")

    result = await toolset.call("depot_get_item", ItemQuery(item_id="i-1"))

    assert isinstance(result, AgentToolSuccess)
    assert result.data.model_dump(mode="json") == {
        "item_id": "i-1",
        "status": "STUCK",
        "owner_phone": "[REDACTED]",
    }
    assert result.evidence_ref is not None
    assert toolset.evidence_refs == {result.evidence_ref}


@pytest.mark.parametrize(
    ("item_id", "code", "message"),
    [
        ("gone", "NOT_FOUND", "Nothing was found for these arguments."),
        ("retired", "RETIRED", "The item was taken out of use."),
    ],
)
async def test_a_failure_is_a_code_and_a_fixed_sentence_never_the_providers_text(
    frozen_clock: FrozenClock, seeded_ids: IdGenerator, item_id: str, code: str, message: str
) -> None:
    toolset = built(scoped(frozen_clock, seeded_ids, "depot.get_item"), "depot.get_item")

    result = await toolset.call("depot_get_item", ItemQuery(item_id=item_id))

    assert isinstance(result, AgentToolFailure)
    assert (result.code, result.message) == (code, message)
    assert SECRET not in json.dumps([result.code, result.message])
    assert result.evidence_ref is not None  # recorded, but nothing can rest on it
    assert toolset.evidence_refs == frozenset()


def test_a_write_or_an_undeclared_tool_is_never_offered(
    frozen_clock: FrozenClock, seeded_ids: IdGenerator
) -> None:
    tools = scoped(frozen_clock, seeded_ids, "depot.get_item", "depot.scrap")

    write = gateway_toolset(tools, ["depot.get_item", "depot.scrap"], deadline=None)
    undeclared = gateway_toolset(tools, ["depot.events"], deadline=None)

    assert write == ToolsetProblem("tool 'depot.scrap' is WRITE_IDEMPOTENT, not READ")
    assert undeclared == ToolsetProblem("tool 'depot.events' is not available")


class Clashing(Connector):
    package = "clash"

    @operation("a.b_c", op_class=OpClass.READ, request=ItemQuery, response=None)
    async def first(self, request: BaseModel, context: OperationContext) -> OperationOutcome:
        return RawResponse(None)

    @operation("a_b.c", op_class=OpClass.READ, request=ItemQuery, response=None)
    async def second(self, request: BaseModel, context: OperationContext) -> OperationOutcome:
        return RawResponse(None)

    @operation("submit.result", op_class=OpClass.READ, request=ItemQuery, response=None)
    async def third(self, request: BaseModel, context: OperationContext) -> OperationOutcome:
        return RawResponse(None)

    @operation("9." + "x" * 80, op_class=OpClass.READ, request=ItemQuery, response=None)
    async def fourth(self, request: BaseModel, context: OperationContext) -> OperationOutcome:
        return RawResponse(None)


def test_function_names_are_legal_unique_and_map_back(
    frozen_clock: FrozenClock, seeded_ids: IdGenerator
) -> None:
    names = ("a.b_c", "a_b.c", "submit.result", "9." + "x" * 80)
    toolset = built(scoped(frozen_clock, seeded_ids, *names, connector=Clashing()), *names)

    given = [spec.name for spec in toolset.specs()]

    assert given == ["a_b_c", "a_b_c_2", "submit_result_2", "_9_" + "x" * 61]
    assert [toolset.operation_name(name) for name in given] == list(names)


# --- arguments the workflow binds ---------------------------------------------------------


def bound_toolset(tools: DescribedToolGateway) -> GatewayToolset:
    toolset = gateway_toolset(
        tools, ["depot.held"], deadline=None, bound={"depot.held": {"holder_id": "h-1"}}
    )
    assert isinstance(toolset, GatewayToolset), toolset
    return toolset


def test_a_bound_argument_is_not_in_the_schema_and_is_refused_when_sent(
    frozen_clock: FrozenClock, seeded_ids: IdGenerator
) -> None:
    (spec,) = bound_toolset(scoped(frozen_clock, seeded_ids, "depot.held")).specs()

    schema = spec.request_model.model_json_schema()

    assert set(schema["properties"]) == {"status"}
    assert schema["properties"]["status"]["description"] == "Only items in this state."
    assert "holder_id" not in json.dumps(schema)
    for sent in ("h-1", "h-2"):
        with pytest.raises(ValidationError, match="holder_id"):
            spec.request_model.model_validate({"holder_id": sent})
    assert set(HolderQuery.model_fields) == {"holder_id", "status"}


async def test_the_bound_value_is_the_one_the_tool_gets(
    frozen_clock: FrozenClock, seeded_ids: IdGenerator
) -> None:
    depot = DepotConnector()
    toolset = bound_toolset(scoped(frozen_clock, seeded_ids, "depot.held", connector=depot))
    (spec,) = toolset.specs()

    await toolset.call(spec.name, spec.request_model(status="STUCK"))
    # Even arguments that reached the toolset unchecked cannot replace it.
    await toolset.call(spec.name, HolderQuery(holder_id="h-2"))

    assert depot.calls == [("depot.held", "h-1"), ("depot.held", "h-1")]


def test_an_open_identity_input_or_an_unknown_binding_gives_no_toolset(
    frozen_clock: FrozenClock, seeded_ids: IdGenerator
) -> None:
    tools = scoped(frozen_clock, seeded_ids, "depot.held")

    unbound = gateway_toolset(tools, ["depot.held"], deadline=None)
    other_only = gateway_toolset(
        tools, ["depot.held"], deadline=None, bound={"depot.held": {"status": "STUCK"}}
    )
    unknown = gateway_toolset(
        tools, ["depot.held"], deadline=None, bound={"depot.held": {"holder_id": "h", "who": "x"}}
    )

    needed = ToolsetProblem("tool 'depot.held' needs holder_id bound by the workflow")
    assert (unbound, other_only) == (needed, needed)
    assert unknown == ToolsetProblem("tool 'depot.held' has no input who to bind")
