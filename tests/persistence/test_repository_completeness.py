"""Every persistence port has Postgres + memory implementations and a contract suite."""

from pathlib import Path

from engine.persistence.memory.uow import MemoryUnitOfWork
from engine.persistence.ports.uow import UnitOfWork
from engine.persistence.postgres.uow import PostgresUnitOfWork
from tests.persistence.completeness import PersistenceLayout, find_gaps, find_repository_ports
from tests.persistence.sample.memory.repositories.echo import MemoryEchoUnitOfWork
from tests.persistence.sample.ports.echo import EchoUnitOfWork
from tests.persistence.sample.postgres.repositories.echo import PostgresEchoUnitOfWork

CONTRACTS_DIR = Path(__file__).parent / "contracts"

ENGINE_LAYOUT = PersistenceLayout(
    ports_package="engine.persistence.ports",
    postgres_repositories="engine.persistence.postgres.repositories",
    memory_repositories="engine.persistence.memory.repositories",
    contracts_dir=CONTRACTS_DIR,
    uow_protocol=UnitOfWork,
    postgres_uow=PostgresUnitOfWork,
    memory_uow=MemoryUnitOfWork,
)

SAMPLE_LAYOUT = PersistenceLayout(
    ports_package="tests.persistence.sample.ports",
    postgres_repositories="tests.persistence.sample.postgres.repositories",
    memory_repositories="tests.persistence.sample.memory.repositories",
    contracts_dir=CONTRACTS_DIR,
    uow_protocol=EchoUnitOfWork,
    postgres_uow=PostgresEchoUnitOfWork,
    memory_uow=MemoryEchoUnitOfWork,
)


def test_every_engine_repository_port_is_complete() -> None:
    assert find_gaps(ENGINE_LAYOUT) == []


def test_sample_layout_is_found_and_complete() -> None:
    ports = [entry.port.__name__ for entry in find_repository_ports(SAMPLE_LAYOUT.ports_package)]
    assert ports == ["EchoRepository"]
    assert find_gaps(SAMPLE_LAYOUT) == []


def test_a_port_without_implementations_or_suite_is_reported() -> None:
    layout = PersistenceLayout(
        ports_package="tests.persistence.sample_incomplete.ports",
        postgres_repositories="tests.persistence.sample_incomplete.postgres.repositories",
        memory_repositories="tests.persistence.sample_incomplete.memory.repositories",
        contracts_dir=CONTRACTS_DIR,
        uow_protocol=EchoUnitOfWork,
        postgres_uow=PostgresEchoUnitOfWork,
        memory_uow=MemoryEchoUnitOfWork,
    )

    gaps = find_gaps(layout)

    assert any("missing PostgresGhostRepository" in gap for gap in gaps)
    assert any("missing MemoryGhostRepository" in gap for gap in gaps)
    assert any("no contract suite" in gap for gap in gaps)
    assert any("not exposed by EchoUnitOfWork" in gap for gap in gaps)
