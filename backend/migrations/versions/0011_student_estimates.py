"""Student effort estimates with history (F10): one row per estimate or revision.

Revision ID: 0011
Revises: 0010
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0011"
down_revision: str | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "student_estimates",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("assessment_id", sa.Uuid(), nullable=False),
        sa.Column("student_id", sa.Uuid(), nullable=False),
        sa.Column("hours", sa.Float(), nullable=False),
        sa.Column("note", sa.String(length=300), server_default="", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("hours > 0 AND hours <= 500", name=op.f("ck_student_estimates_range")),
        sa.ForeignKeyConstraint(
            ["assessment_id"], ["assessments.id"], name=op.f("fk_student_estimates_assessment_id_assessments"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["student_id"], ["users.id"], name=op.f("fk_student_estimates_student_id_users"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_student_estimates")),
    )
    op.create_index(
        "ix_student_estimates_student_assessment", "student_estimates", ["student_id", "assessment_id", "created_at"]
    )
    op.create_index("ix_student_estimates_assessment", "student_estimates", ["assessment_id"])


def downgrade() -> None:
    op.drop_index("ix_student_estimates_assessment", table_name="student_estimates")
    op.drop_index("ix_student_estimates_student_assessment", table_name="student_estimates")
    op.drop_table("student_estimates")
