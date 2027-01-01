"""Built-in tools (`engine.counter.*`, `engine.contact.link_customer`, graph-format §6.6)
through the gateway bootstrap builds, on memory storage (ID-7)."""

from collections.abc import AsyncIterator, Mapping
from datetime import timedelta

import pytest

from connectors_builtin.connector import BuiltinConnector
from engine.bootstrap import Container, ToolBundle, build_container, build_tools
from engine.domain.clock import FrozenClock
from engine.domain.contact import Contact, ContactChannel, ContactId
from engine.domain.ids import UuidV7Generator
from engine.graph.tools import builtin_tools
from engine.tools.errors import ToolErrorCategory
from engine.tools.results import CallScope, Failure, Success
from engine.tools.sdk import OpClass
from tests.conftest import make_settings

SUBJECT = {"namespace": "flow.failures", "subject": "customer:1"}


@pytest.fixture
async def tools(
    frozen_clock: FrozenClock, seeded_ids: UuidV7Generator
) -> AsyncIterator[tuple[Container, ToolBundle]]:
    container = build_container(
        make_settings(),
        clock=frozen_clock,
        ids=seeded_ids,
        persistence="memory",
        configure_logs=False,
    )
    bundle = build_tools(container, connectors=[])
    yield container, bundle
    await bundle.aclose()
    await container.aclose()


def test_operations_match_the_signatures_the_validator_uses() -> None:
    specs = {spec.name: spec for spec in BuiltinConnector.operation_specs()}
    signatures = {signature.name: signature for signature in builtin_tools()}
    assert specs.keys() == signatures.keys()
    for name, signature in signatures.items():
        spec = specs[name]
        assert OpClass(spec.op_class.value) is signature.op_class, name
        assert set(spec.request.model_fields) == set(signature.inputs), name
        # The builder labels, the same on both sides and filled in for every tool.
        assert (spec.title, spec.description, spec.group) == (
            signature.title,
            signature.description,
            signature.group,
        ), name
        assert spec.identity_inputs == signature.identity_inputs, name
        assert signature.title, name
        assert signature.description, name
        assert signature.group, name
        assert all(field.title and field.description for field in signature.inputs.values())
        assert signature.identity_inputs, name  # every built-in tool is about one subject


async def call(bundle: ToolBundle, name: str, request: Mapping[str, object]) -> Success | Failure:
    return await bundle.gateway.call(name, request, CallScope())


async def test_counter_counts_each_event_once_and_resets(
    tools: tuple[Container, ToolBundle], frozen_clock: FrozenClock
) -> None:
    _, bundle = tools
    empty = await call(bundle, "engine.counter.get", SUBJECT)
    assert isinstance(empty, Success)
    assert empty.data == {
        "count": 0,
        "window_started_at": None,
        "last_event_at": None,
        "last_event_ref": None,
    }
    window = timedelta(hours=24)
    for ref in ("evt-1", "evt-2", "evt-1"):
        frozen_clock.advance(timedelta(minutes=1))
        counted = await call(
            bundle, "engine.counter.increment", {**SUBJECT, "event_ref": ref, "window": window}
        )
        assert isinstance(counted, Success)
    current = await call(bundle, "engine.counter.get", SUBJECT)
    assert isinstance(current, Success)
    assert isinstance(current.data, dict)
    assert current.data["count"] == 2
    assert current.data["last_event_ref"] == "evt-2"
    reset = await call(bundle, "engine.counter.reset", SUBJECT)
    assert isinstance(reset, Success)
    assert isinstance(reset.data, dict)
    assert reset.data["count"] == 0
    assert reset.data["window_started_at"] == frozen_clock.now()


async def test_link_customer_remembers_the_link(
    tools: tuple[Container, ToolBundle], frozen_clock: FrozenClock, seeded_ids: UuidV7Generator
) -> None:
    container, bundle = tools
    contact = Contact(
        contact_id=ContactId(seeded_ids.new()),
        tenant_id=container.settings.runtime.tenant_id,
        channel=ContactChannel.CLI,
        channel_user_key="+10000000001",
        created_at=frozen_clock.now(),
    )
    async with container.uow_factory() as uow:
        await uow.contacts.get_or_create(contact)
        await uow.commit()
    request = {"contact": str(contact.contact_id), "customer_ref": "ref:1"}
    assert isinstance(await call(bundle, "engine.contact.link_customer", request), Success)
    assert isinstance(await call(bundle, "engine.contact.link_customer", request), Success)
    async with container.uow_factory() as uow:
        links = await uow.contacts.linked_customers(contact.contact_id, limit=10)
    assert [link.customer_ref for link in links] == ["ref:1"]


async def test_link_customer_reports_bad_or_unknown_contacts(
    tools: tuple[Container, ToolBundle], seeded_ids: UuidV7Generator
) -> None:
    _, bundle = tools
    bad = await call(bundle, "engine.contact.link_customer", {"contact": "x", "customer_ref": "r"})
    unknown = await call(
        bundle,
        "engine.contact.link_customer",
        {"contact": str(seeded_ids.new()), "customer_ref": "ref:1"},
    )
    assert isinstance(bad, Failure)
    assert bad.category is ToolErrorCategory.INVALID_INPUT
    assert isinstance(unknown, Failure)
    assert unknown.category is ToolErrorCategory.NOT_FOUND
