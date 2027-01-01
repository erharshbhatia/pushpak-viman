"""R14: `upgrade head` on an empty database works and `tables.py` matches the migrations;
The expand-only migrations preserve existing cases and conversations."""

from uuid import UUID

import pytest
from alembic import command
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError
from testcontainers.community.postgres import PostgresContainer

from tests.conftest import POSTGRES_IMAGE, alembic_config

LEGACY_CASE = UUID("018f0000-0000-7000-8000-000000000024")


def test_head_is_applied_and_version_table_lives_in_schema_engine(postgres_url: str) -> None:
    config = alembic_config(postgres_url)
    head = ScriptDirectory.from_config(config).get_current_head()
    engine = create_engine(postgres_url)
    try:
        with engine.connect() as connection:
            version = connection.execute(text("SELECT version_num FROM engine.alembic_version"))
            assert version.scalar_one() == head
    finally:
        engine.dispose()


def test_revisions_form_one_linear_chain_from_the_baseline(postgres_url: str) -> None:
    script = ScriptDirectory.from_config(alembic_config(postgres_url))
    chain = [rev.revision for rev in script.walk_revisions("base", "heads")][::-1]
    assert chain[:3] == ["0001_baseline", "0002_registry_case_traversal", "0003_decision"]
    assert len(script.get_heads()) == 1


def test_tables_py_and_migrations_agree(postgres_url: str) -> None:
    command.check(alembic_config(postgres_url))  # raises if autogenerate finds a difference


def test_upgrade_head_is_idempotent(postgres_url: str) -> None:
    command.upgrade(alembic_config(postgres_url), "head")


def test_0024_objectives_keeps_existing_cases_and_downgrades() -> None:
    """Expand-only on a database holding a case written before 0024."""
    with PostgresContainer(POSTGRES_IMAGE, driver="psycopg") as container:
        url = container.get_connection_url()
        config = alembic_config(url)
        command.upgrade(config, "0023_test_chat_transcripts")
        engine = create_engine(url)
        try:
            with engine.begin() as connection:
                connection.execute(
                    text(
                        "INSERT INTO engine.support_case (case_id, tenant_id, customer_ref, "
                        "status, owner, priority, version, opened_at) VALUES "
                        "(:id, 't1', 'cust:1', 'OPEN', 'AUTOMATION', 3, 1, now())"
                    ),
                    {"id": LEGACY_CASE},
                )
            command.upgrade(config, "head")
            command.check(config)
            with engine.connect() as connection:
                row = connection.execute(
                    text("SELECT intent, details FROM engine.support_case WHERE case_id = :id"),
                    {"id": LEGACY_CASE},
                ).one()
            assert (row.intent, row.details) == (None, {})
            with engine.begin() as connection, pytest.raises(IntegrityError):
                connection.execute(
                    text(
                        "UPDATE engine.support_case SET details = '[]'::jsonb WHERE case_id = :id"
                    ),
                    {"id": LEGACY_CASE},
                )
            command.downgrade(config, "0023_test_chat_transcripts")
            with engine.connect() as connection:
                columns: set[str] = set(
                    connection.execute(
                        text(
                            "SELECT column_name FROM information_schema.columns "
                            "WHERE table_schema = 'engine' AND table_name = 'support_case'"
                        )
                    ).scalars()
                )
                assert {"intent", "details"}.isdisjoint(columns)
            command.upgrade(config, "head")
            command.check(config)
        finally:
            engine.dispose()


def test_0025_channel_sessions_keeps_existing_conversations() -> None:
    with PostgresContainer(POSTGRES_IMAGE, driver="psycopg") as container:
        url = container.get_connection_url()
        config = alembic_config(url)
        command.upgrade(config, "0024_objectives")
        engine = create_engine(url)
        try:
            contact_id = UUID(int=1)
            conversation_id = UUID(int=2)
            with engine.begin() as connection:
                connection.execute(
                    text(
                        "INSERT INTO engine.contact "
                        "(contact_id, tenant_id, channel, channel_user_key, created_at) "
                        "VALUES (:id, 't1', 'WHATSAPP', '445550000001', now())"
                    ),
                    {"id": contact_id},
                )
                connection.execute(
                    text(
                        "INSERT INTO engine.conversation "
                        "(conversation_id, tenant_id, contact_id, channel, status, owner, "
                        "started_at, last_turn_at) VALUES "
                        "(:id, 't1', :contact, 'whatsapp', 'OPEN', 'AUTOMATION', now(), now())"
                    ),
                    {"id": conversation_id, "contact": contact_id},
                )
            command.upgrade(config, "head")
            command.check(config)
            with engine.connect() as connection:
                row = connection.execute(
                    text(
                        "SELECT status, channel_session_id, channel_session_received_at "
                        "FROM engine.conversation WHERE conversation_id = :id"
                    ),
                    {"id": conversation_id},
                ).one()
                assert tuple(row) == ("OPEN", None, None)
        finally:
            engine.dispose()


def test_0032_sends_every_traversal_again_and_leaves_the_turns_position() -> None:
    """What was sent before `active_until` existed is sent once more."""
    with PostgresContainer(POSTGRES_IMAGE, driver="psycopg") as container:
        url = container.get_connection_url()
        config = alembic_config(url)
        command.upgrade(config, "0030_cleaned_turns")
        engine = create_engine(url)
        try:
            with engine.begin() as connection:
                connection.execute(
                    text(
                        "INSERT INTO engine.traversal_export (tenant_id, next_run_at, sent_until, "
                        "sent_id, turns_sent_until, turns_sent_id) "
                        "VALUES ('t1', now(), now(), :sent, now(), :turn)"
                    ),
                    {"sent": UUID(int=1), "turn": UUID(int=2)},
                )
            command.upgrade(config, "0032_resend_traversals")
            with engine.connect() as connection:
                row = connection.execute(
                    text(
                        "SELECT sent_until, sent_id, turns_sent_until IS NOT NULL, turns_sent_id "
                        "FROM engine.traversal_export"
                    )
                ).one()
                assert tuple(row) == (None, None, True, UUID(int=2))
        finally:
            engine.dispose()
