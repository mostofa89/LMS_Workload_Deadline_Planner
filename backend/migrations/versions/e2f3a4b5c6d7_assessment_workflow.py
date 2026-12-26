"""Assessments, extension requests and submissions get the columns of the workflows from WorkloadHub: publishing later,
the coordinator's decision, files and late days. Uploaded files and estimates get tables. Nothing is removed. Rows that
exist get the due date that counted for them.

Revision ID: e2f3a4b5c6d7
Revises: d1e2f3a4b5c6
"""

import sqlalchemy as sa
from alembic import op

revision = "e2f3a4b5c6d7"
down_revision = "d1e2f3a4b5c6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table("stored_files",
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("purpose", sa.String(length=30), nullable=False),
        sa.Column("original_name", sa.String(length=255), nullable=False),
        sa.Column("content_type", sa.String(length=100), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("storage_key", sa.String(length=300), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["owner_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("storage_key")
    )
    op.create_index("ix_stored_files_owner_id", "stored_files", ["owner_id"])
    op.create_table("workload_estimates",
        sa.Column("assessment_id", sa.Uuid(), nullable=False),
        sa.Column("source", sa.String(length=12), nullable=False),
        sa.Column("hours", sa.Float(), nullable=False),
        sa.Column("created_by", sa.Uuid()),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("hours >= 0", name="workload_estimate_nonnegative"),
        sa.ForeignKeyConstraint(["assessment_id"], ["assessments.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id")
    )
    op.create_index("ix_workload_estimates_assessment", "workload_estimates", ["assessment_id", "created_at"])
    op.create_table("extension_events",
        sa.Column("request_id", sa.Uuid(), nullable=False),
        sa.Column("actor_id", sa.Uuid()),
        sa.Column("actor_role", sa.String(length=30), nullable=False),
        sa.Column("action", sa.String(length=30), nullable=False),
        sa.Column("comment", sa.Text(), nullable=False),
        sa.Column("due_at", sa.DateTime(timezone=True)),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(["actor_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["request_id"], ["extension_requests.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id")
    )
    op.create_index("ix_extension_events_request_id", "extension_events", ["request_id"])
    op.add_column(
        "assessments", sa.Column("weight", sa.Numeric(precision=5, scale=2), server_default="0", nullable=False)
    )
    op.add_column("assessments", sa.Column("difficulty", sa.Integer()))
    op.add_column(
        "assessments", sa.Column("submission_type", sa.String(length=20), server_default="file", nullable=False)
    )
    op.add_column("assessments", sa.Column("publish_at", sa.DateTime(timezone=True)))
    op.add_column("assessments", sa.Column("published_at", sa.DateTime(timezone=True)))
    op.add_column("assessments", sa.Column("version", sa.Integer(), server_default="1", nullable=False))
    op.create_index("ix_assessments_state_due", "assessments", ["state", "due_at"])
    op.create_check_constraint("assessment_weight", "assessments", "weight >= 0 AND weight <= 100")
    op.create_check_constraint(
        "assessment_difficulty", "assessments", "difficulty IS NULL OR (difficulty BETWEEN 1 AND 5)"
    )
    op.add_column("extension_requests", sa.Column("original_due_at", sa.DateTime(timezone=True)))
    op.execute(
        "UPDATE extension_requests r SET original_due_at = a.due_at FROM assessments a WHERE a.id = r.assessment_id"
    )
    op.alter_column("extension_requests", "original_due_at", nullable=False)
    op.add_column("extension_requests", sa.Column("counter_due_at", sa.DateTime(timezone=True)))
    op.add_column("extension_requests", sa.Column("approved_due_at", sa.DateTime(timezone=True)))
    op.execute("UPDATE extension_requests SET approved_due_at = requested_due_at WHERE status = 'approved'")
    op.add_column(
        "extension_requests", sa.Column("requires_coordinator", sa.Boolean(), server_default="false", nullable=False)
    )
    op.add_column("extension_requests", sa.Column("file_ids", sa.JSON(), server_default="[]", nullable=False))
    op.add_column("extension_requests", sa.Column("disputed", sa.Boolean(), server_default="false", nullable=False))
    op.alter_column("extension_requests", "reason", type_=sa.Text())
    op.alter_column("extension_requests", "status", type_=sa.String(length=24))
    op.drop_constraint("ck_extension_request_status", "extension_requests", type_="check")
    op.create_check_constraint(
        "ck_extension_request_status", "extension_requests",
        "status IN ('pending', 'pending_coordinator', 'countered', 'approved', 'rejected', 'withdrawn')",
    )
    op.add_column("grades", sa.Column("version", sa.Integer(), server_default="1", nullable=False))
    op.add_column("late_policies", sa.Column("mode", sa.String(length=20), server_default="per_day", nullable=False))
    op.add_column("submissions", sa.Column("file_id", sa.Uuid()))
    op.add_column("submissions", sa.Column("effective_due_at", sa.DateTime(timezone=True)))
    op.add_column("submissions", sa.Column("is_late", sa.Boolean(), server_default="false", nullable=False))
    op.add_column("submissions", sa.Column("late_days", sa.Integer(), server_default="0", nullable=False))
    op.add_column("submissions", sa.Column("waived_by", sa.Uuid()))
    op.execute(
        "UPDATE submissions s SET effective_due_at = GREATEST(a.due_at, (SELECT o.due_at FROM due_date_overrides o"
        " WHERE o.assessment_id = s.assessment_id AND o.student_id = s.student_id))"
        " FROM assessments a WHERE a.id = s.assessment_id"
    )
    op.execute(  # a day that has started counts, after the grace period
        "UPDATE submissions s SET is_late = true, late_days = CEIL(EXTRACT(EPOCH FROM l.late) / 86400)"
        " FROM (SELECT s2.id, s2.submitted_at - s2.effective_due_at"
        " - COALESCE(p.grace_minutes, 0) * INTERVAL '1 minute' AS late"
        " FROM submissions s2 LEFT JOIN late_policies p ON p.assessment_id = s2.assessment_id) l"
        " WHERE l.id = s.id AND l.late > INTERVAL '0'"
    )
    op.alter_column("submissions", "effective_due_at", nullable=False)
    op.create_index("ix_submissions_file_id", "submissions", ["file_id"])
    op.create_foreign_key(None, "submissions", "users", ["waived_by"], ["id"], ondelete="SET NULL")
    op.create_foreign_key(None, "submissions", "stored_files", ["file_id"], ["id"], ondelete="SET NULL")


def downgrade() -> None:
    # Steps that the older version doesn't know become open requests again.
    op.execute("UPDATE extension_requests SET status = 'pending' WHERE status IN ('pending_coordinator', 'countered')")
    op.drop_constraint("ck_extension_request_status", "extension_requests", type_="check")
    op.create_check_constraint(
        "ck_extension_request_status", "extension_requests",
        "status IN ('pending', 'approved', 'rejected', 'withdrawn')",
    )
    op.drop_index("ix_submissions_file_id", table_name="submissions")
    op.drop_column("submissions", "waived_by")
    op.drop_column("submissions", "late_days")
    op.drop_column("submissions", "is_late")
    op.drop_column("submissions", "effective_due_at")
    op.drop_column("submissions", "file_id")
    op.drop_column("late_policies", "mode")
    op.drop_column("grades", "version")
    op.alter_column("extension_requests", "status", type_=sa.String(length=20))
    op.alter_column(
        "extension_requests", "reason", type_=sa.String(length=2000), postgresql_using="left(reason, 2000)"
    )
    op.drop_column("extension_requests", "disputed")
    op.drop_column("extension_requests", "file_ids")
    op.drop_column("extension_requests", "requires_coordinator")
    op.drop_column("extension_requests", "approved_due_at")
    op.drop_column("extension_requests", "counter_due_at")
    op.drop_column("extension_requests", "original_due_at")
    op.drop_index("ix_assessments_state_due", table_name="assessments")
    op.drop_column("assessments", "version")
    op.drop_column("assessments", "published_at")
    op.drop_column("assessments", "publish_at")
    op.drop_column("assessments", "submission_type")
    op.drop_column("assessments", "difficulty")
    op.drop_column("assessments", "weight")
    op.drop_index("ix_extension_events_request_id", table_name="extension_events")
    op.drop_table("extension_events")
    op.drop_index("ix_workload_estimates_assessment", table_name="workload_estimates")
    op.drop_table("workload_estimates")
    op.drop_index("ix_stored_files_owner_id", table_name="stored_files")
    op.drop_table("stored_files")
