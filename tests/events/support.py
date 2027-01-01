"""Event test support: event sources over a test body model, signed webhook bodies, and an
event environment (intake, early-event delivery, correlation registrar, human tasks) on a
runtime harness."""

import json
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, SecretStr

from engine.bootstrap import build_event_intake, build_human_tasks, build_unmatched_delivery
from engine.domain.traversal import TraversalId
from engine.events.intake import EventIntake
from engine.events.signature import sign
from engine.events.sources import EventSource, EventSourceRegistry, EventSourceSpec
from engine.humans.tasks import HumanTasks
from engine.tools.correlation import CorrelationRegistrar
from engine.tools.results import Correlated
from tests.runtime.harness import Harness

GRAPHS = Path(__file__).parent / "fixtures" / "graphs"
SECRET = SecretStr("callback-secret")
HINT_SECRET = SecretStr("hint-secret")
AUTHORITATIVE = "order_callback"
HINT = "order_hint"


class OrderCallback(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event_id: str
    reference_id: str
    status: Literal["PAID", "FAILED"]
    note: str | None = None


class OrderHint(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    reference_id: str
    status: str


def order_sources() -> EventSourceRegistry:
    callback = EventSourceSpec.model_validate(
        {
            "kind": "AUTHORITATIVE",
            "secret_env": "RE_SECRET_ORDER",
            "model": "tests.events.support:OrderCallback",
            "event_id_field": "event_id",
            "key_field": "reference_id",
        }
    )
    hint = EventSourceSpec.model_validate(
        {
            "kind": "HINT",
            "secret_env": "RE_SECRET_ORDER_HINT",
            "event_id_field": "id",
            "key_field": "reference_id",
            "correlation_source": AUTHORITATIVE,
        }
    )
    return EventSourceRegistry(
        {
            AUTHORITATIVE: EventSource(
                name=AUTHORITATIVE, spec=callback, secret=SECRET, body_model=OrderCallback
            ),
            HINT: EventSource(name=HINT, spec=hint, secret=HINT_SECRET, body_model=OrderHint),
        }
    )


def callback_body(event_id: str = "ref-1-PAID", status: str = "PAID", ref: str = "ref-1") -> bytes:
    return json.dumps({"event_id": event_id, "reference_id": ref, "status": status}).encode()


def hint_body(event_id: str = "hint-ref-1", ref: str = "ref-1") -> bytes:
    return json.dumps({"id": event_id, "reference_id": ref, "status": "captured"}).encode()


def signed(body: bytes, secret: SecretStr = SECRET) -> dict[str, str]:
    return {"X-Signature-256": sign(secret, body), "Content-Type": "application/json"}


@dataclass
class EventEnv:
    harness: Harness
    intake: EventIntake
    registrar: CorrelationRegistrar
    tasks: HumanTasks

    async def register(self, traversal_id: TraversalId, key: str = "ref-1") -> Correlated:
        """What an `ACT` node's `correlate` does after a confirmed write."""
        return await self.registrar.register(
            source=AUTHORITATIVE, key=key, traversal_id=traversal_id, node_id="create_order"
        )


def event_env(harness: Harness) -> EventEnv:
    container = harness.container
    sources = order_sources()
    registrar = CorrelationRegistrar(
        container.uow_factory,
        clock=harness.clock,
        tenant_id=container.settings.runtime.tenant_id,
        ttl=timedelta(hours=2),
        listener=build_unmatched_delivery(container, sources),
    )
    return EventEnv(
        harness=harness,
        intake=build_event_intake(container, sources),
        registrar=registrar,
        tasks=build_human_tasks(container),
    )
