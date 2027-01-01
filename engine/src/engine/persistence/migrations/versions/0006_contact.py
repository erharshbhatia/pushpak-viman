"""Contacts: contact, contact_customer — channel identities and the customer references
they confirmed.

Revision ID: 0006_contact
Revises: 0005_correlation
Create Date: 2026-09-27
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006_contact"
down_revision: str | None = "0005_correlation"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "contact",
        sa.Column("contact_id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Text(), nullable=False),
        sa.Column("channel", sa.Text(), nullable=False),
        sa.Column("channel_user_key", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "channel IN ('WEB', 'WHATSAPP', 'EMAIL', 'SOCIAL', 'VOICE', 'CLI')",
            name=op.f("ck_contact_channel"),
        ),
        sa.PrimaryKeyConstraint("contact_id", name=op.f("pk_contact")),
        sa.UniqueConstraint(
            "tenant_id", "channel", "channel_user_key", name="uq_contact_channel_user"
        ),
        schema="engine",
    )
    op.create_table(
        "contact_customer",
        sa.Column("contact_id", sa.Uuid(), nullable=False),
        sa.Column("customer_ref", sa.Text(), nullable=False),
        sa.Column("tenant_id", sa.Text(), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("linked_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "source IN ('CUSTOMER_CONFIRMED', 'AGENT', 'IMPORT')",
            name=op.f("ck_contact_customer_source"),
        ),
        sa.ForeignKeyConstraint(
            ["contact_id"],
            ["engine.contact.contact_id"],
            name=op.f("fk_contact_customer_contact"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("contact_id", "customer_ref", name=op.f("pk_contact_customer")),
        schema="engine",
    )
    op.create_index(
        "ix_contact_customer_ref",
        "contact_customer",
        ["tenant_id", "customer_ref"],
        unique=False,
        schema="engine",
    )


def downgrade() -> None:
    # Forward-only migrations.
    raise NotImplementedError("forward-only migration")
