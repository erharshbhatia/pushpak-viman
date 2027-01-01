"""R11 completeness check: every repository port has a Postgres implementation, a memory
twin, a contract suite, and is exposed by both units of work.

Conventions: port `FooRepository` in `<ports>/<module>.py` →
`Postgres` + name in `<postgres repositories>/<module>.py`, `Memory` + name in
`<memory repositories>/<module>.py`, suite `<contracts dir>/test_<module>.py`, and a property
on the unit-of-work Protocol returning the port, present on both unit-of-work classes.
"""

import importlib
import inspect
import pkgutil
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import get_type_hints


@dataclass(frozen=True, slots=True)
class PersistenceLayout:
    ports_package: str
    postgres_repositories: str
    memory_repositories: str
    contracts_dir: Path
    uow_protocol: type
    postgres_uow: type
    memory_uow: type


@dataclass(frozen=True, slots=True)
class RepositoryPort:
    module: str
    port: type


def find_repository_ports(ports_package: str) -> list[RepositoryPort]:
    package = importlib.import_module(ports_package)
    found: list[RepositoryPort] = []
    for info in pkgutil.iter_modules(package.__path__):
        module = importlib.import_module(f"{ports_package}.{info.name}")
        for name, obj in inspect.getmembers(module, inspect.isclass):
            is_protocol = bool(getattr(obj, "_is_protocol", False))
            if obj.__module__ == module.__name__ and is_protocol and name.endswith("Repository"):
                found.append(RepositoryPort(module=info.name, port=obj))
    return found


def find_gaps(layout: PersistenceLayout) -> list[str]:
    exposed = _uow_exposed_ports(layout.uow_protocol)
    gaps: list[str] = []
    for entry in find_repository_ports(layout.ports_package):
        name = entry.port.__name__
        for prefix, package in (
            ("Postgres", layout.postgres_repositories),
            ("Memory", layout.memory_repositories),
        ):
            gaps.extend(_implementation_gaps(entry, f"{prefix}{name}", f"{package}.{entry.module}"))
        suite = layout.contracts_dir / f"test_{entry.module}.py"
        if not suite.is_file():
            gaps.append(f"{name}: no contract suite at {suite}")
        attribute = exposed.get(entry.port)
        if attribute is None:
            gaps.append(f"{name}: not exposed by {layout.uow_protocol.__name__}")
            continue
        for uow in (layout.postgres_uow, layout.memory_uow):
            if not hasattr(uow, attribute):
                gaps.append(f"{name}: {uow.__name__} lacks `{attribute}`")
    return gaps


def _implementation_gaps(entry: RepositoryPort, class_name: str, module_name: str) -> list[str]:
    module = _import_or_none(module_name)
    implementation = getattr(module, class_name, None) if module is not None else None
    if not isinstance(implementation, type):
        return [f"{entry.port.__name__}: missing {class_name} in {module_name}"]
    missing = [m for m in _public_members(entry.port) if not hasattr(implementation, m)]
    return [f"{class_name}: lacks {', '.join(missing)}"] if missing else []


def _public_members(port: type) -> list[str]:
    return sorted(name for name in vars(port) if not name.startswith("_"))


def _uow_exposed_ports(uow_protocol: type) -> dict[type, str]:
    exposed: dict[type, str] = {}
    for klass in reversed(uow_protocol.__mro__):
        for attribute, member in vars(klass).items():
            if isinstance(member, property) and member.fget is not None:
                returned = get_type_hints(member.fget).get("return")
                if isinstance(returned, type):
                    exposed[returned] = attribute
    return exposed


def _import_or_none(module_name: str) -> ModuleType | None:
    try:
        return importlib.import_module(module_name)
    except ModuleNotFoundError:
        return None
