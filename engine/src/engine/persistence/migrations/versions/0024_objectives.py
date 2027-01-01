"""A case is one objective: `support_case.intent` and `support_case.details`.

Expand-only: a nullable column and a column with a constant default (a catalog change on
Postgres 16, no table rewrite). Existing rows read `intent = NULL`, `details = '{}'` and pass
the check. No index: the objective queries are served by `ix_support_case_customer_open`,
`ix_case_conversation_conversation` and `ix_traversal_case`.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0024_objectives"
down_revision: str | None = "0023_test_chat_transcripts"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("support_case", sa.Column("intent", sa.Text()), schema="engine")
    op.add_column(
        "support_case",
        sa.Column("details", JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        schema="engine",
    )
    op.create_check_constraint(
        op.f("ck_support_case_details_object"),
        "support_case",
        "jsonb_typeof(details) = 'object'",
        schema="engine",
    )


def downgrade() -> None:
    op.drop_constraint(
        op.f("ck_support_case_details_object"), "support_case", type_="check", schema="engine"
    )
    op.drop_column("support_case", "details", schema="engine")
    op.drop_column("support_case", "intent", schema="engine")
