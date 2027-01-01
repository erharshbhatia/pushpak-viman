import dataclasses

import pytest

from engine.bootstrap import Container, build_container
from engine.domain.clock import FrozenClock, SystemClock
from engine.domain.ids import UuidV7Generator
from engine.persistence.memory.store import MemoryStore
from engine.persistence.memory.uow import MemoryUnitOfWork
from engine.persistence.postgres.db import PostgresDatabase
from engine.persistence.postgres.uow import PostgresUnitOfWork
from tests.conftest import make_settings


async def test_builds_with_defaults_without_connecting() -> None:
    container = build_container(make_settings())
    try:
        assert isinstance(container.clock, SystemClock)
        assert isinstance(container.ids, UuidV7Generator)
        assert isinstance(container.db, PostgresDatabase)
        assert isinstance(container.uow_factory(), PostgresUnitOfWork)
    finally:
        await container.aclose()


async def test_overrides_replace_clock_ids_and_persistence(
    frozen_clock: FrozenClock, seeded_ids: UuidV7Generator
) -> None:
    container = build_container(
        make_settings(), clock=frozen_clock, ids=seeded_ids, persistence="memory"
    )

    assert container.clock is frozen_clock
    assert container.ids is seeded_ids
    assert isinstance(container.db, MemoryStore)
    assert isinstance(container.uow_factory(), MemoryUnitOfWork)
    await container.db.ping()


def test_memory_units_of_work_share_one_store() -> None:
    container = build_container(make_settings(), persistence="memory")

    first, second = container.uow_factory(), container.uow_factory()

    assert isinstance(first, MemoryUnitOfWork)
    assert isinstance(second, MemoryUnitOfWork)
    assert first is not second
    assert first._store is second._store


def test_container_is_frozen() -> None:
    container = build_container(make_settings(), persistence="memory")

    with pytest.raises(dataclasses.FrozenInstanceError):
        container.__setattr__("clock", SystemClock())
    assert isinstance(container, Container)


async def test_the_reply_speaker_is_built_only_when_the_speaking_step_is_on() -> None:
    from engine.bootstrap import build_reply_speaker
    from engine.response.speaking import ModelReplySpeaker
    from engine.settings import ConversationSettings, SpeakingSettings

    off = build_container(make_settings(), persistence="memory", configure_logs=False)
    assert build_reply_speaker(off) is None
    await off.aclose()

    settings = make_settings().model_copy(
        update={"conversation": ConversationSettings(speaking=SpeakingSettings(enabled=True))}
    )
    on = build_container(settings, persistence="memory", configure_logs=False)
    built = build_reply_speaker(on)
    assert built is not None
    speaker, profile = built
    assert isinstance(speaker, ModelReplySpeaker)
    assert set(profile.menu) == {"en", "bn", "hi"}
    # The three time limits reach the speaker.
    assert (speaker._timeout_s, speaker._attempt_timeout_s, speaker._spoken_timeout_s) == (
        8.0,
        4.0,
        3.0,
    )
    await speaker.aclose()
    await on.aclose()
