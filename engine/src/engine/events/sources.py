"""Event sources: per-source signature secret, body model, ids, and kind.

Configured in `config/event_sources.yaml`; everything source-specific (the body model, which
field holds the event id and the correlation key) lives there or in the connector package that
owns the model, never in engine code. Example:

    order_callback:
      kind: AUTHORITATIVE            # or HINT (follows the wait's `hint.<source>` edge)
      secret_env: RE_SECRET_ACME     # read by settings (every RE_SECRET_* variable)
      model: acme_connector.models:Callback   # optional Pydantic body model
      event_id_field: event_id
      key_field: reference_id
      correlation_source: order_callback    # optional; the `correlate.source` it routes by
      title: Order updates           # optional; the builder's plain name for the source
      status_field: status           # optional; the body field the builder lists values of
"""

import importlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, SecretStr, StringConstraints, ValidationError
from ruamel.yaml import YAML

from engine.domain.errors import EngineError
from engine.domain.inbox import EventKind
from engine.expr.unknown import Unknown, Value
from engine.tools.values import to_value

SECRET_ENV_PREFIX = "RE_SECRET_"
DEFAULT_SIGNATURE_HEADER = "X-Signature-256"
DEFAULT_STATUS_FIELD = "status"

SecretEnv = Annotated[str, StringConstraints(pattern=r"^RE_SECRET_[A-Z0-9_]+$")]


class EventSourceConfigError(EngineError):
    """`event_sources.yaml` is malformed or names a body model that cannot be imported."""


class EventSourceSpec(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: EventKind
    secret_env: SecretEnv
    event_id_field: str = Field(min_length=1)
    key_field: str = Field(min_length=1)
    model: str | None = None
    """`package.module:Class`: a Pydantic model the body must validate against."""
    correlation_source: str | None = None
    """The correlation namespace (`ACT correlate.source`) this source routes by; defaults to
    the source's own name. A hint source usually shares its authoritative source's."""
    signature_header: str = DEFAULT_SIGNATURE_HEADER
    title: str | None = None
    """The plain name the builder shows; None: the source name."""
    status_field: str | None = None
    """The body field whose values the builder lists as the event's statuses; None:
    `status` when the body model has such a field."""


@dataclass(frozen=True, slots=True, kw_only=True)
class NormalizedEvent:
    event_id: str
    correlation_key: str
    payload: Mapping[str, Value]


@dataclass(frozen=True, slots=True)
class InvalidBody:
    """The body is not JSON, fails the source's model, or lacks its id/key fields."""

    reason: str


@dataclass(frozen=True, slots=True, kw_only=True)
class EventSource:
    name: str
    spec: EventSourceSpec
    secret: SecretStr | None
    body_model: type[BaseModel] | None = None

    @property
    def kind(self) -> EventKind:
        return self.spec.kind

    @property
    def correlation_source(self) -> str:
        return self.spec.correlation_source or self.name

    @property
    def status_field(self) -> str | None:
        """The body field holding the event's status, if the source has one."""
        if self.spec.status_field is not None:
            return self.spec.status_field
        fields = self.body_model.model_fields if self.body_model is not None else {}
        return DEFAULT_STATUS_FIELD if DEFAULT_STATUS_FIELD in fields else None

    def normalize(self, raw_body: bytes) -> NormalizedEvent | InvalidBody:
        """Validate the body and extract its event id and correlation key. The payload is
        the validated body as expression values (`None` fields omitted, so graphs read them as
        `UNKNOWN`)."""
        try:
            data: object = json.loads(raw_body)
            if self.body_model is not None:
                data = self.body_model.model_validate(data)
        except (ValueError, ValidationError) as error:
            return InvalidBody(f"body rejected by source {self.name!r}: {_short(error)}")
        payload = to_value(data, omit_none=True)
        if not isinstance(payload, dict):
            return InvalidBody(f"source {self.name!r} expects a JSON object")
        event_id = payload.get(self.spec.event_id_field)
        key = payload.get(self.spec.key_field)
        if not isinstance(event_id, str | int) or not isinstance(key, str | int):
            return InvalidBody(
                f"source {self.name!r} needs {self.spec.event_id_field!r} and "
                f"{self.spec.key_field!r} in the body"
            )
        values = {name: v for name, v in payload.items() if not isinstance(v, Unknown)}
        return NormalizedEvent(event_id=str(event_id), correlation_key=str(key), payload=values)


class EventSourceRegistry:
    def __init__(self, sources: Mapping[str, EventSource]) -> None:
        self._sources = dict(sources)

    def get(self, name: str) -> EventSource | None:
        return self._sources.get(name)

    def routed_by(self, correlation_source: str) -> tuple[EventSource, ...]:
        """Every source whose events route through `correlation_source` registrations."""
        return tuple(
            s for s in self._sources.values() if s.correlation_source == correlation_source
        )

    def names(self) -> tuple[str, ...]:
        return tuple(sorted(self._sources))


def load_event_sources(path: Path, secrets: Mapping[str, SecretStr]) -> EventSourceRegistry:
    """Read the source file; a missing file means no sources (every webhook is refused)."""
    if not path.is_file():
        return EventSourceRegistry({})
    document = YAML(typ="safe").load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(document, dict):
        raise EventSourceConfigError(f"{path}: expected a mapping of source name → settings")
    sources: dict[str, EventSource] = {}
    for name, raw in document.items():
        try:
            spec = EventSourceSpec.model_validate(raw)
        except ValidationError as error:
            raise EventSourceConfigError(f"{path}: source {name!r}: {error}") from error
        sources[str(name)] = EventSource(
            name=str(name),
            spec=spec,
            secret=secrets.get(spec.secret_env),
            body_model=_import_model(spec.model) if spec.model else None,
        )
    return EventSourceRegistry(sources)


def _import_model(reference: str) -> type[BaseModel]:
    module_name, _, attribute = reference.partition(":")
    try:
        found = getattr(importlib.import_module(module_name), attribute)
    except (ImportError, AttributeError) as error:
        raise EventSourceConfigError(f"cannot import body model {reference!r}") from error
    if not (isinstance(found, type) and issubclass(found, BaseModel)):
        raise EventSourceConfigError(f"{reference!r} is not a Pydantic model")
    return found


def _short(error: Exception) -> str:
    if isinstance(error, ValidationError):
        return f"{error.error_count()} validation error(s)"
    return type(error).__name__
