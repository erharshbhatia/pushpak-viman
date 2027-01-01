"""Value reading: `model_call.purpose` gains `VALUES`.

The check only widens, so every existing row satisfies it.

Revision ID: 0026_value_reading_purpose
Revises: 0024_objectives
Create Date: 2026-12-14
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0026_value_reading_purpose"
down_revision: str | None = "0025_channel_sessions"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

MODEL_CALL_PURPOSES = "'UNDERSTANDING', 'EXTRACT', 'AGENT', 'PHRASING', 'TRANSLATION', 'VALUES'"


PREVIOUS_PURPOSES = "'UNDERSTANDING', 'EXTRACT', 'AGENT', 'PHRASING', 'TRANSLATION'"


def upgrade() -> None:
    _replace_check(MODEL_CALL_PURPOSES)


def downgrade() -> None:
    # Narrows back; fails if a VALUES row exists (none are written while the switch is off).
    _replace_check(PREVIOUS_PURPOSES)


def _replace_check(values: str) -> None:
    name = op.f("ck_model_call_purpose")
    op.drop_constraint(name, "model_call", type_="check", schema="engine")
    op.create_check_constraint(name, "model_call", f"purpose IN ({values})", schema="engine")
