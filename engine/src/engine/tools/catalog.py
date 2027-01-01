"""Tool catalog: connector discovery, and operation specs → graph tool signatures and types.

`register_connector(ext, ConnectorClass)` is what a connector's extension hook calls: it
registers every operation as a `ToolSignature` (V007/V008/V014) and every model the
operations exchange as a `<package>.<Model>` type, derived from the same `OperationSpec`s the
gateway executes, so the validator and the runtime can't disagree.

`build_connectors(specs, deps)` instantiates the connectors named in settings
(`RE_TOOLS__CONNECTORS`, factories `package.module:function`); the engine never names one.
"""

import importlib
import types
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from enum import Enum
from typing import Any, Union, cast, get_args, get_origin

from pydantic import BaseModel

from engine.channels.port import ContactPhonePublisher
from engine.domain.clock import Clock
from engine.graph.extensions import GraphExtensions
from engine.graph.model_types import type_defs_from_model
from engine.graph.tools import ToolSignature
from engine.graph.types import (
    EnumType,
    FieldDef,
    ListType,
    NamedType,
    PrimitiveType,
    TypeDef,
    TypeRef,
)
from engine.persistence.ports.uow import UnitOfWorkFactory
from engine.tools.sdk import Connector, OperationSpec

_PRIMITIVES: dict[type, str] = {bool: "bool", int: "int", str: "string"}


def request_fields(spec: OperationSpec, package: str) -> tuple[dict[str, FieldDef], list[TypeDef]]:
    """The tool's input fields (from the request model) and the nested types they reference."""
    defs = type_defs_from_model(package, spec.request)
    top = f"{package}.{spec.request.__name__}"
    fields = next(d for d in defs if d.qualified_name == top).fields
    return dict(fields), [d for d in defs if d.qualified_name != top]


def response_type(spec: OperationSpec, package: str) -> tuple[TypeRef | None, list[TypeDef]]:
    """The tool's output type and the types it references (`None` = the tool returns no data)."""
    return _ref(package, spec.response)


def _ref(package: str, annotation: Any) -> tuple[TypeRef | None, list[TypeDef]]:
    if annotation is None:
        return None, []
    origin = get_origin(annotation)
    if origin in (Union, types.UnionType):
        members = [a for a in get_args(annotation) if a is not type(None)]
        if len(members) == 1:
            return _ref(package, members[0])
    if origin is list:
        inner, defs = _ref(package, get_args(annotation)[0])
        if inner is None:
            raise TypeError(f"cannot express {annotation!r} as a graph type")
        return ListType(inner), defs
    if isinstance(annotation, type):
        if issubclass(annotation, BaseModel):
            return NamedType(package, annotation.__name__), type_defs_from_model(
                package, annotation
            )
        if issubclass(annotation, Enum):
            return EnumType(tuple(str(member.value) for member in annotation)), []
        for python_type, name in _PRIMITIVES.items():
            if issubclass(annotation, python_type):
                return PrimitiveType(name), []
    raise TypeError(f"cannot express {annotation!r} as a graph type")


def tool_signature(spec: OperationSpec, package: str) -> ToolSignature:
    inputs, _ = request_fields(spec, package)
    output, _ = response_type(spec, package)
    return ToolSignature(
        name=spec.name,
        package=package,
        op_class=spec.op_class,
        inputs=inputs,
        output=output,
        readiness=dict(spec.readiness),
        business_errors=spec.business_errors,
        title=spec.title,
        description=spec.description,
        group=spec.group,
        identity_inputs=spec.identity_inputs,
        business_error_labels=dict(spec.business_error_labels),
        callbacks=spec.callbacks,
    )


def exported_types(specs: Iterable[OperationSpec], package: str) -> list[TypeDef]:
    """Every type the operations' inputs and outputs reference, deduplicated by name."""
    found: dict[str, TypeDef] = {}
    for spec in specs:
        _, request_defs = request_fields(spec, package)
        _, response_defs = response_type(spec, package)
        for type_def in (*request_defs, *response_defs):
            found.setdefault(type_def.qualified_name, type_def)
    return list(found.values())


def register_connector(ext: GraphExtensions, connector: type[Connector]) -> None:
    """Register a connector's operations and exported types (call from its extension hook)."""
    specs = tuple(spec for spec in connector.operation_specs() if spec.graph_visible)
    for type_def in exported_types(specs, connector.package):
        ext.types.register(type_def)
    for spec in specs:
        ext.tools.register(tool_signature(spec, connector.package))


# --- connector discovery ------------------------------------------------------------------


@dataclass(frozen=True, slots=True, kw_only=True)
class ConnectorDeps:
    """What bootstrap hands a connector factory (connectors read their own settings).

    `uow_factory` and `tenant_id` serve engine-hosted connectors that keep state through the
    persistence ports (`connectors_builtin`: counters, contacts); tenant connectors ignore
    them."""

    clock: Clock
    uow_factory: UnitOfWorkFactory | None = None
    tenant_id: str = "default"
    contact_phone: ContactPhonePublisher | None = None
    """Tells a channel's platform the customer's number (`engine.contact.set_phone`)."""


type ConnectorFactory = Callable[[ConnectorDeps], Connector]
"""`package.module:function` named in `RE_TOOLS__CONNECTORS`; builds one connector."""


def load_connector_factory(spec: str) -> ConnectorFactory:
    module_name, _, attribute = spec.partition(":")
    if not module_name or not attribute:
        raise ValueError(f"connector factory {spec!r} must look like 'package.module:function'")
    factory = getattr(importlib.import_module(module_name), attribute)
    if not callable(factory):
        raise TypeError(f"connector factory {spec!r} is not callable")
    return cast(ConnectorFactory, factory)


def build_connectors(specs: Iterable[str], deps: ConnectorDeps) -> list[Connector]:
    """Instantiate every configured connector (each factory once, in order)."""
    connectors: list[Connector] = []
    for spec in dict.fromkeys(specs):
        connector = load_connector_factory(spec)(deps)
        if not isinstance(connector, Connector):
            raise TypeError(f"connector factory {spec!r} did not return a Connector")
        connectors.append(connector)
    return connectors
