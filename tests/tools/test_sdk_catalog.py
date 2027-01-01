"""Connector SDK declarations and the tool catalog derived from them."""

import pytest

from engine.graph.extensions import GraphExtensions
from engine.graph.tools import OpClass, Readiness, TargetEnvironment
from engine.graph.types import EnumType, ListType, NamedType, PrimitiveType
from engine.tools.catalog import (
    ConnectorDeps,
    build_connectors,
    load_connector_factory,
    register_connector,
    tool_signature,
)
from engine.tools.sdk import NO_RETRY, Freshness, OperationSpec, RetryPolicy
from tests.tools.toy import CreateRequest, Item, ItemRequest, ToyConnector


def test_operation_specs_are_readable_from_the_class() -> None:
    names = [spec.name for spec in ToyConnector.operation_specs()]
    assert names == ["items.create", "items.describe", "items.get", "items.list"]
    get = next(s for s in ToyConnector.operation_specs() if s.name == "items.get")
    assert get.freshness is Freshness.NEAR
    assert get.retry.max_attempts == 3


def test_writes_default_to_no_retry_and_must_not_retry() -> None:
    create = next(s for s in ToyConnector.operation_specs() if s.name == "items.create")
    assert create.retry == NO_RETRY
    with pytest.raises(ValueError, match="never retry"):
        OperationSpec(
            name="x.write",
            op_class=OpClass.WRITE_IDEMPOTENT,
            request=CreateRequest,
            response=Item,
            retry=RetryPolicy(max_attempts=2),
        )


def test_reconcilable_writes_need_a_reconcile_method() -> None:
    with pytest.raises(ValueError, match="reconcile"):
        OperationSpec(
            name="x.write",
            op_class=OpClass.WRITE_RECONCILABLE,
            request=CreateRequest,
            response=Item,
        )


def test_bound_operations_carry_the_reconciler() -> None:
    toy = ToyConnector()
    create = next(b for b in toy.operations() if b.spec.name == "items.create")
    assert create.reconciler is not None
    assert create.package == "acme"


def test_tool_signature_from_spec() -> None:
    specs = {s.name: s for s in ToyConnector.operation_specs()}
    signature = tool_signature(specs["items.list"], "acme")
    assert signature.package == "acme"
    assert signature.op_class is OpClass.READ
    assert signature.inputs["item_id"].type == PrimitiveType("string")
    assert signature.output == ListType(NamedType("acme", "Item"))
    assert signature.readiness_in(TargetEnvironment.LOCAL) is Readiness.ASSUMED
    assert not TargetEnvironment.UAT.accepts(signature.readiness_in(TargetEnvironment.UAT))


def test_register_connector_adds_tools_and_types() -> None:
    ext = GraphExtensions()
    register_connector(ext, ToyConnector)
    assert {"items.get", "items.create", "engine.counter.get"} <= ext.tools.names()
    item_type = ext.types.resolve("acme.Item")
    assert item_type is not None
    assert set(item_type.fields) == {"item_id", "price", "note"}
    assert not item_type.fields["note"].required


def test_enum_outputs_become_enum_types() -> None:
    from enum import StrEnum

    class Colour(StrEnum):
        RED = "RED"
        BLUE = "BLUE"

    spec = OperationSpec(name="c.get", op_class=OpClass.READ, request=ItemRequest, response=Colour)
    assert tool_signature(spec, "acme").output == EnumType(("RED", "BLUE"))


def toy_factory(deps: ConnectorDeps) -> ToyConnector:
    return ToyConnector()


def test_connectors_are_built_from_factory_specs(frozen_clock: object) -> None:
    from engine.domain.clock import FrozenClock

    assert isinstance(frozen_clock, FrozenClock)
    built = build_connectors(
        ["tests.tools.test_sdk_catalog:toy_factory"], ConnectorDeps(clock=frozen_clock)
    )
    assert [type(c) for c in built] == [ToyConnector]
    with pytest.raises(ValueError, match="module:function"):
        load_connector_factory("no_colon")


def test_declared_business_errors_reach_the_tool_signature() -> None:
    """`@operation(business_errors=...)` → `OperationSpec` → `ToolSignature`;
    an operation that declares none carries an empty set ("not declared")."""
    specs = {s.name: s for s in ToyConnector.operation_specs()}
    assert specs["items.get"].business_errors == {"NOT_FOUND", "DISCONTINUED"}
    assert specs["items.list"].business_errors == frozenset()

    ext = GraphExtensions()
    register_connector(ext, ToyConnector)

    get = ext.tools.get("items.get")
    assert get is not None
    assert get.business_errors == {"NOT_FOUND", "DISCONTINUED"}
    listed = ext.tools.get("items.list")
    assert listed is not None
    assert listed.business_errors == frozenset()
