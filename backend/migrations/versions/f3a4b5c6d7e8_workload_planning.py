"""Study plans, records of clashing deadlines and requests to move a due date get tables. Study blocks and time entries
get the columns of the planner and the timer. Study blocks that exist count as the student's own, so a new plan keeps
them.

Revision ID: f3a4b5c6d7e8
Revises: e2f3a4b5c6d7
"""

import sqlalchemy as sa
from alembic import op

revision = "f3a4b5c6d7e8"
down_revision = "e2f3a4b5c6d7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table("study_plans",
        sa.Column("student_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=12), nullable=False),
        sa.Column("horizon_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("horizon_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("blocks_created", sa.Integer(), nullable=False),
        sa.Column("blocks_kept", sa.Integer(), nullable=False),
        sa.Column("unscheduled", sa.JSON(), nullable=False),
        sa.Column("notes", sa.JSON(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["student_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id")
    )
    op.create_index("ix_study_plans_student_created", "study_plans", ["student_id", "created_at"])
    op.create_table("clash_records",
        sa.Column("institution_id", sa.Uuid(), nullable=False),
        sa.Column("run_key", sa.String(length=40), nullable=False),
        sa.Column("assessment_a_id", sa.Uuid(), nullable=False),
        sa.Column("assessment_b_id", sa.Uuid(), nullable=False),
        sa.Column("affected_students", sa.Integer(), nullable=False),
        sa.Column("detected_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("note", sa.Text(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(["assessment_a_id"], ["assessments.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["assessment_b_id"], ["assessments.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["institution_id"], ["institutions.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id")
    )
    op.create_index("ix_clash_records_institution_id", "clash_records", ["institution_id"])
    op.create_index("ix_clash_run", "clash_records", ["run_key"])
    op.create_table("deadline_change_requests",
        sa.Column("assessment_id", sa.Uuid(), nullable=False),
        sa.Column("requested_by", sa.Uuid(), nullable=False),
        sa.Column("proposed_due_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=12), nullable=False),
        sa.Column("decided_by", sa.Uuid()),
        sa.Column("decision_comment", sa.Text()),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["assessment_id"], ["assessments.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["decided_by"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["requested_by"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id")
    )
    op.create_index("ix_deadline_change_requests_assessment_id", "deadline_change_requests", ["assessment_id"])
    op.add_column("study_blocks", sa.Column("plan_id", sa.Uuid()))
    op.add_column("study_blocks", sa.Column("status", sa.String(length=12), server_default="accepted", nullable=False))
    op.add_column("study_blocks", sa.Column("locked", sa.Boolean(), server_default="true", nullable=False))
    op.alter_column("study_blocks", "status", server_default=None)
    op.alter_column("study_blocks", "locked", server_default=None)
    op.create_index("ix_study_blocks_plan_id", "study_blocks", ["plan_id"])
    op.create_foreign_key(None, "study_blocks", "study_plans", ["plan_id"], ["id"], ondelete="SET NULL")
    op.add_column("time_entries", sa.Column("ended_at", sa.DateTime(timezone=True)))
    op.add_column("time_entries", sa.Column("state", sa.String(length=10), server_default="stopped", nullable=False))
    op.add_column("time_entries", sa.Column("source", sa.String(length=10), server_default="manual", nullable=False))
    op.add_column("time_entries", sa.Column("note", sa.String(length=300), server_default="", nullable=False))
    op.create_index("ix_time_entries_student_started", "time_entries", ["student_id", "started_at"])


def downgrade() -> None:
    op.drop_index("ix_time_entries_student_started", table_name="time_entries")
    op.drop_column("time_entries", "note")
    op.drop_column("time_entries", "source")
    op.drop_column("time_entries", "state")
    op.drop_column("time_entries", "ended_at")
    op.drop_index("ix_study_blocks_plan_id", table_name="study_blocks")
    op.drop_column("study_blocks", "locked")
    op.drop_column("study_blocks", "status")
    op.drop_column("study_blocks", "plan_id")
    op.drop_index("ix_deadline_change_requests_assessment_id", table_name="deadline_change_requests")
    op.drop_table("deadline_change_requests")
    op.drop_index("ix_clash_run", table_name="clash_records")
    op.drop_index("ix_clash_records_institution_id", table_name="clash_records")
    op.drop_table("clash_records")
    op.drop_index("ix_study_plans_student_created", table_name="study_plans")
    op.drop_table("study_plans")
