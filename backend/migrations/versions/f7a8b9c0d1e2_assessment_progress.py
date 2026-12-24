"""Feature 22: LMS observations for early warning."""

import sqlalchemy as sa
from alembic import op

revision = "f7a8b9c0d1e2"
down_revision = "e6f7a8b9c0d1"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "assessment_progress",
        sa.Column("student_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("assessment_id", sa.Uuid(), sa.ForeignKey("assessments.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("submission_status", sa.String(20), nullable=False),
        sa.Column("submitted_at", sa.DateTime(timezone=True)),
        sa.Column("extended_due_at", sa.DateTime(timezone=True)),
        sa.Column("tracked_hours", sa.Float()),
        sa.Column("grade_percent", sa.Float()),
        sa.Column("extension_requests", sa.Integer()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_assessment_progress_assessment_id", "assessment_progress", ["assessment_id"])


def downgrade():
    op.drop_table("assessment_progress")
