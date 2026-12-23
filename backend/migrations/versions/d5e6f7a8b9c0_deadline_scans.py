"""Persist nightly Feature 13 deadline scan results.

Revision ID: d5e6f7a8b9c0
Revises: c4d5e6f7a8b9
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "d5e6f7a8b9c0"
down_revision: Union[str, None] = "c4d5e6f7a8b9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "deadline_scans",
        sa.Column("term_id", sa.Uuid(), nullable=False),
        sa.Column("scan_date", sa.Date(), nullable=False),
        sa.Column("results", sa.JSON(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["term_id"], ["terms.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("term_id", "scan_date"),
    )
    op.create_index("ix_deadline_scans_term_id", "deadline_scans", ["term_id"])
    op.create_index("ix_deadline_scans_scan_date", "deadline_scans", ["scan_date"])


def downgrade() -> None:
    op.drop_index("ix_deadline_scans_scan_date", table_name="deadline_scans")
    op.drop_index("ix_deadline_scans_term_id", table_name="deadline_scans")
    op.drop_table("deadline_scans")
