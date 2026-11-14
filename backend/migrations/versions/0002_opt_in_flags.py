"""Add opt-in flags (leaderboards, AI suggestions) to user preferences.

Both default to false for existing rows: competitive features and AI are
off unless the student opts in.

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-04
"""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("user_preferences",
                  sa.Column("leaderboard_opt_in", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("user_preferences",
                  sa.Column("ai_opt_in", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    op.drop_column("user_preferences", "ai_opt_in")
    op.drop_column("user_preferences", "leaderboard_opt_in")
