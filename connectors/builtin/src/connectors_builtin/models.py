"""Request and response models of the built-in tools (graph-format §6.6; the signatures the
validator uses are `engine.graph.tools.builtin_tools()`)."""

from datetime import datetime, timedelta

from pydantic import BaseModel, ConfigDict, Field

from engine.domain.customer_context import CustomerRef
from engine.tools.sdk import PII


class BuiltinModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class CounterSubject(BuiltinModel):
    """`engine.counter.get` / `engine.counter.reset`: which counter."""

    namespace: str = Field(min_length=1)
    subject: str = Field(min_length=1)


class CounterIncrement(CounterSubject):
    """`engine.counter.increment`: count `event_ref` once within a rolling `window`."""

    event_ref: str = Field(min_length=1)
    window: timedelta


class CounterView(BuiltinModel):
    """`engine.Counter` (engine.graph.types.engine_types): absent fields read `UNKNOWN`."""

    count: int
    window_started_at: datetime | None = None
    last_event_at: datetime | None = None
    last_event_ref: str | None = None


class SetPhone(BuiltinModel):
    """`engine.contact.set_phone`: the conversation's customer gave this mobile number."""

    mobile: str = Field(min_length=1, json_schema_extra=PII)


class LinkCustomer(BuiltinModel):
    """`engine.contact.link_customer`: the contact (id) confirmed this opaque customer ref."""

    contact: str
    customer_ref: CustomerRef = Field(json_schema_extra=PII)
