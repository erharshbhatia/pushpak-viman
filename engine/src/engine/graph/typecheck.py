"""Field-level checks of expression paths against declared types (V005).

cel-python has no static type checker, so validation resolves every read path instead:
`ctx.account.id` must name a declared slot (V006) whose type has an `id` field, list
elements are selected by index, and map values by key. Deeper type inference (operator
overloads) is left to evaluation.
"""

from collections.abc import Mapping

from engine.expr.port import PathPart
from engine.graph.types import (
    ENGINE,
    LOCAL,
    ListType,
    MapType,
    NamedType,
    TypeParseError,
    TypeRef,
    TypeRegistry,
    named_types_in,
    parse_type,
)

BUILTIN_FIELDS: Mapping[str, frozenset[str]] = {
    "turn": frozenset({"text", "button", "attachments"}),
    "conversation": frozenset({"id", "channel", "language", "contact"}),
    "traversal": frozenset({"id"}),
}


def check_path(root: TypeRef, path: tuple[PathPart, ...], types: TypeRegistry) -> str | None:
    """Walk `path` from a value of type `root`; an error message, or `None` if it resolves.

    Unresolvable named types stop the walk silently (reported where they are declared).
    """
    walked = _walk(root, path, types)
    return walked if isinstance(walked, str) else None


def resolve_path(root: TypeRef, path: tuple[PathPart, ...], types: TypeRegistry) -> TypeRef | None:
    """The type reached by walking `path` from a value of type `root`; None when the walk
    fails or reaches a named type the registry cannot resolve (V005 reports those)."""
    walked = _walk(root, path, types)
    return walked if walked is not None and not isinstance(walked, str) else None


def _walk(root: TypeRef, path: tuple[PathPart, ...], types: TypeRegistry) -> TypeRef | str | None:
    """The type at the end of `path`, why the walk fails (a message), or None when it reaches
    a named type the registry cannot resolve."""
    current = root
    for part in path:
        match current:
            case NamedType():
                type_def = types.resolve(current.qualified_name)
                if type_def is None:
                    return None
                if isinstance(part, int):
                    return f"{current} is not a list; it cannot be indexed"
                field = type_def.fields.get(part)
                if field is None:
                    return f"{current} has no field '{part}'"
                current = field.type
            case ListType(item=item):
                if not isinstance(part, int):
                    return f"{current} has no field '{part}' (select an item by index)"
                current = item
            case MapType(value=value):
                current = value
            case _:
                return f"{current} has no field '{part}'"
    return current


def personal_fields(
    root: TypeRef, path: tuple[PathPart, ...], types: TypeRegistry, *, inside: bool
) -> tuple[str, ...]:
    """The personal fields met on the way along `path`; with `inside`, else the ones anywhere
    in the value it ends at."""
    current = root
    for part in path:
        if isinstance(current, NamedType) and isinstance(part, str):
            type_def = types.resolve(current.qualified_name)
            field = None if type_def is None else type_def.fields.get(part)
            if field is not None and field.pii:
                return (part,)
        reached = _walk(current, (part,), types)
        if reached is None or isinstance(reached, str):
            return ()
        current = reached
    if not inside:
        return ()
    found: dict[str, None] = {}
    seen: set[str] = set()
    pending = [named.qualified_name for named in named_types_in(current)]
    while pending:
        name = pending.pop()
        type_def = None if name in seen else types.resolve(name)
        seen.add(name)
        for field in () if type_def is None else type_def.fields.values():
            if field.pii:
                found[field.name] = None
            pending += [named.qualified_name for named in named_types_in(field.type)]
    return tuple(found)


def type_problem(
    text: str, types: TypeRegistry, *, connectors: frozenset[str]
) -> tuple[TypeRef | None, str | None]:
    """Parse and resolve a declared type: (the type, or None) and an error message, if any."""
    parsed = parse_type(text)
    if isinstance(parsed, TypeParseError):
        return None, parsed.message
    for named in named_types_in(parsed):
        allowed = named.namespace in {LOCAL, ENGINE} or named.namespace in connectors
        if not allowed:
            return parsed, (
                f"type {named} is from connector '{named.namespace}', which the graph does "
                "not declare in graph.connectors"
            )
        if types.resolve(named.qualified_name) is None:
            return parsed, f"unknown type {named}"
    return parsed, None
