"""Extension requests, due-date overrides, late policies, and submissions (F7, F8).

Revision ID: d4e5f6a7b8c9
Revises: c3d4e5f6a7b8
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "d4e5f6a7b8c9"
down_revision: Union[str, None] = "c3d4e5f6a7b8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "extension_requests",
        sa.Column("assessment_id", sa.Uuid(), nullable=False),
        sa.Column("student_id", sa.Uuid(), nullable=False),
        sa.Column("requested_due_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reason", sa.String(2000), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("reviewed_by", sa.Uuid(), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("review_note", sa.String(2000), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('pending', 'approved', 'rejected', 'withdrawn')",
            name="ck_extension_request_status",
        ),
        sa.ForeignKeyConstraint(["assessment_id"], ["assessments.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["student_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["reviewed_by"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_extension_requests_assessment_id", "extension_requests", ["assessment_id"])
    op.create_index("ix_extension_requests_student_id", "extension_requests", ["student_id"])
    op.create_index(
        "ix_extension_requests_assessment_status", "extension_requests", ["assessment_id", "status"]
    )
    op.create_index(
        "ix_extension_requests_student_status", "extension_requests", ["student_id", "status"]
    )

    op.create_table(
        "due_date_overrides",
        sa.Column("assessment_id", sa.Uuid(), nullable=False),
        sa.Column("student_id", sa.Uuid(), nullable=False),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("approved_by", sa.Uuid(), nullable=False),
        sa.Column("extension_request_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["assessment_id"], ["assessments.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["student_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["approved_by"], ["users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["extension_request_id"], ["extension_requests.id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("assessment_id", "student_id"),
        sa.UniqueConstraint("extension_request_id"),
    )
    op.create_index("ix_due_date_overrides_assessment_id", "due_date_overrides", ["assessment_id"])
    op.create_index("ix_due_date_overrides_student_id", "due_date_overrides", ["student_id"])

    op.create_table(
        "late_policies",
        sa.Column("assessment_id", sa.Uuid(), nullable=False),
        sa.Column("grace_minutes", sa.Integer(), nullable=False),
        sa.Column("penalty_percent_per_day", sa.Float(), nullable=False),
        sa.Column("max_penalty_percent", sa.Float(), nullable=False),
        sa.Column("hard_cutoff_hours", sa.Float(), nullable=True),
        sa.Column("updated_by", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("grace_minutes >= 0", name="ck_late_policy_grace"),
        sa.CheckConstraint(
            "penalty_percent_per_day >= 0 AND penalty_percent_per_day <= 100",
            name="ck_late_policy_daily_penalty",
        ),
        sa.CheckConstraint(
            "max_penalty_percent >= 0 AND max_penalty_percent <= 100",
            name="ck_late_policy_max_penalty",
        ),
        sa.CheckConstraint(
            "hard_cutoff_hours IS NULL OR hard_cutoff_hours >= 0",
            name="ck_late_policy_hard_cutoff",
        ),
        sa.ForeignKeyConstraint(["assessment_id"], ["assessments.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["updated_by"], ["users.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("assessment_id"),
    )
    op.create_index("ix_late_policies_assessment_id", "late_policies", ["assessment_id"])

    op.create_table(
        "submissions",
        sa.Column("assessment_id", sa.Uuid(), nullable=False),
        sa.Column("student_id", sa.Uuid(), nullable=False),
        sa.Column("submission_text", sa.String(10000), nullable=False),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("raw_score", sa.Float(), nullable=True),
        sa.Column("penalty_percent", sa.Float(), nullable=False),
        sa.Column("final_score", sa.Float(), nullable=True),
        sa.Column("penalty_waived", sa.Boolean(), nullable=False),
        sa.Column("graded_by", sa.Uuid(), nullable=True),
        sa.Column("graded_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("grading_feedback", sa.String(4000), nullable=False),
        sa.Column("penalty_waiver_reason", sa.String(1000), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["assessment_id"], ["assessments.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["student_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["graded_by"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("assessment_id", "student_id"),
    )
    op.create_index("ix_submissions_assessment_id", "submissions", ["assessment_id"])
    op.create_index("ix_submissions_student_id", "submissions", ["student_id"])
    op.create_index(
        "ix_submissions_assessment_submitted", "submissions", ["assessment_id", "submitted_at"]
    )


def downgrade() -> None:
    op.drop_index("ix_submissions_assessment_submitted", table_name="submissions")
    op.drop_index("ix_submissions_student_id", table_name="submissions")
    op.drop_index("ix_submissions_assessment_id", table_name="submissions")
    op.drop_table("submissions")
    op.drop_index("ix_late_policies_assessment_id", table_name="late_policies")
    op.drop_table("late_policies")
    op.drop_index("ix_due_date_overrides_student_id", table_name="due_date_overrides")
    op.drop_index("ix_due_date_overrides_assessment_id", table_name="due_date_overrides")
    op.drop_table("due_date_overrides")
    op.drop_index("ix_extension_requests_student_status", table_name="extension_requests")
    op.drop_index("ix_extension_requests_assessment_status", table_name="extension_requests")
    op.drop_index("ix_extension_requests_student_id", table_name="extension_requests")
    op.drop_index("ix_extension_requests_assessment_id", table_name="extension_requests")
    op.drop_table("extension_requests")