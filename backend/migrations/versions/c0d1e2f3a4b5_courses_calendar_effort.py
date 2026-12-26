"""Course management, attendance, calendar, milestones and effort (features 4, 6, 9, 10).

Combines Asif's five migrations (c3d4e5f6a7b8, d4e5f6a7b8c9, e5f6a7b8c9d0, f6a7b8c9d0e1, a7b8c9d0e1f2). The tables
that the others already have get his columns; the rest are created. Nothing that is stored changes.

Revision ID: c0d1e2f3a4b5
Revises: b9c0d1e2f3a4
"""

import sqlalchemy as sa
from alembic import op

revision = "c0d1e2f3a4b5"
down_revision = "b9c0d1e2f3a4"
branch_labels = None
depends_on = None

# table, column, table it points to: the link now also checks that both belong to the same institution.
SAME_INSTITUTION = (("programs", "department_id", "departments"), ("courses", "department_id", "departments"),
                    ("courses", "term_id", "terms"), ("sections", "course_id", "courses"))
CHECKS = (("terms", "term_status", "status IN ('active','closed','archived')"),
          ("terms", "term_dates", "end_date >= start_date"),
          ("courses", "course_status", "status IN ('active','archived')"),
          ("courses", "course_credits", "credits BETWEEN 0 AND 30"),
          ("enrollments", "enrollment_status", "status IN ('active','dropped')"),
          ("assessments", "assessment_effort_nonnegative", "estimated_effort_hours >= 0"),
          ("assessments", "assessment_nonnegative_marks", "max_marks >= 0"))
ADDED = (("terms", "timetable_published_at"), ("terms", "timetable_published_by"), ("courses", "credits"),
         ("courses", "icon"), ("courses", "objectives"), ("sections", "schedule"), ("enrollments", "source"),
         ("assessments", "canceled_at"))


def _key() -> sa.Column:
    return sa.Column("id", sa.Uuid(), primary_key=True)


def _stamps() -> tuple[sa.Column, sa.Column]:
    return (sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False))


def _link(name: str, target: str, ondelete: str | None = "CASCADE", **options) -> sa.Column:
    options.setdefault("nullable", False)
    return sa.Column(name, sa.Uuid(), sa.ForeignKey(f"{target}.id", ondelete=ondelete), **options)


def upgrade() -> None:
    _extend_shared_tables()
    _create_course_tables()
    _create_calendar_tables()
    _create_effort_tables()


def _extend_shared_tables() -> None:
    op.add_column("terms", sa.Column("timetable_published_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("terms", _link("timetable_published_by", "users", None, nullable=True))
    op.add_column("courses", sa.Column("credits", sa.Numeric(4, 1), server_default="3", nullable=False))
    op.add_column("courses", sa.Column("icon", sa.String(40), server_default="BookOpen", nullable=False))
    op.add_column("courses", sa.Column("objectives", sa.JSON(), server_default="[]", nullable=False))
    op.alter_column("courses", "color", server_default="#6366f1")  # for new courses only
    op.add_column("sections", sa.Column("schedule", sa.JSON(), server_default="[]", nullable=False))
    op.add_column("enrollments", sa.Column("source", sa.String(20), server_default="staff", nullable=False))
    op.add_column("assessments", sa.Column("canceled_at", sa.DateTime(timezone=True), nullable=True))
    for table, name, rule in CHECKS:
        op.create_check_constraint(name, table, rule)

    op.add_column("sections", sa.Column("institution_id", sa.Uuid(), nullable=True))
    op.execute("UPDATE sections s SET institution_id = c.institution_id FROM courses c WHERE c.id = s.course_id")
    op.alter_column("sections", "institution_id", nullable=False)
    op.create_index("ix_sections_institution_id", "sections", ["institution_id"])
    for table in ("departments", "programs", "terms", "courses"):
        op.create_unique_constraint(f"{table}_institution_id_id_key", table, ["institution_id", "id"])
    for table, column, target in SAME_INSTITUTION:
        op.drop_constraint(f"{table}_{column}_fkey", table, type_="foreignkey")
        op.create_foreign_key(f"{table}_institution_id_{column}_fkey", table, target,
                              ["institution_id", column], ["institution_id", "id"], ondelete="CASCADE")


def _create_course_tables() -> None:
    op.create_table(
        "cohorts",
        _link("institution_id", "institutions", index=True),
        sa.Column("program_id", sa.Uuid(), nullable=False, index=True),
        sa.Column("code", sa.String(30), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        _key(), *_stamps(),
        sa.ForeignKeyConstraint(["institution_id", "program_id"], ["programs.institution_id", "programs.id"],
                                ondelete="CASCADE"),
        sa.UniqueConstraint("institution_id", "id"),
        sa.UniqueConstraint("program_id", "code"),
    )
    op.add_column("sections", sa.Column("cohort_id", sa.Uuid(), nullable=True))
    op.create_index("ix_sections_cohort_id", "sections", ["cohort_id"])
    op.create_foreign_key("sections_institution_id_cohort_id_fkey", "sections", "cohorts",
                          ["institution_id", "cohort_id"], ["institution_id", "id"])
    op.create_table(
        "holidays",
        _link("institution_id", "institutions", index=True),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        _key(), *_stamps(),
        sa.UniqueConstraint("institution_id", "day"),
    )
    op.create_table(
        "course_modules",
        _link("course_id", "courses", index=True),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        _key(), *_stamps(),
    )
    op.create_table(
        "course_lessons",
        _link("module_id", "course_modules", index=True),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("kind", sa.String(10), nullable=False),
        sa.Column("duration_minutes", sa.Integer(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        _key(), *_stamps(),
        sa.CheckConstraint("kind IN ('video','pdf','reading','quiz')", name="lesson_kind"),
    )
    op.create_table(
        "lesson_progress",
        _link("lesson_id", "course_lessons", primary_key=True),
        _link("student_id", "users", primary_key=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
    )
    op.create_table(
        "attendance_records",
        sa.Column("section_id", sa.Uuid(), nullable=False),
        sa.Column("student_id", sa.Uuid(), nullable=False, index=True),
        sa.Column("session_date", sa.Date(), nullable=False),
        sa.Column("status", sa.String(10), nullable=False),
        _key(),
        sa.ForeignKeyConstraint(["section_id", "student_id"], ["enrollments.section_id", "enrollments.student_id"]),
        sa.UniqueConstraint("section_id", "student_id", "session_date"),
        sa.CheckConstraint("status IN ('present','late','absent','excused')", name="attendance_status"),
    )


def _create_calendar_tables() -> None:
    op.create_table(
        "milestones",
        _link("assessment_id", "assessments", index=True),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("deliverable", sa.String(300), nullable=False),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("weight", sa.Float(), nullable=False),
        sa.Column("progress", sa.Integer(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        _key(), *_stamps(),
    )
    op.create_table(
        "milestone_dependencies",
        _link("milestone_id", "milestones", primary_key=True),
        _link("depends_on_id", "milestones", primary_key=True, index=True),
        sa.CheckConstraint("milestone_id <> depends_on_id", name="milestone_not_self"),
    )
    op.create_table(
        "exam_sessions",
        _link("assessment_id", "assessments"),
        _link("term_id", "terms"),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("duration_minutes", sa.Integer(), nullable=False),
        sa.Column("room", sa.String(60), nullable=False),
        _key(), *_stamps(),
        sa.UniqueConstraint("assessment_id"),
        sa.CheckConstraint("duration_minutes > 0 AND duration_minutes <= 600", name="duration"),
    )
    op.create_index("ix_exam_sessions_term_start", "exam_sessions", ["term_id", "starts_at"])
    op.create_table(
        "study_blocks",
        _link("student_id", "users"),
        _link("assessment_id", "assessments", nullable=True),
        sa.Column("start_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("end_at", sa.DateTime(timezone=True), nullable=False),
        _key(), *_stamps(),
        sa.CheckConstraint("end_at > start_at", name="positive"),
    )
    op.create_index("ix_study_blocks_student_start", "study_blocks", ["student_id", "start_at"])


def _create_effort_tables() -> None:
    op.create_table(
        "student_estimates",
        _link("assessment_id", "assessments"),
        _link("student_id", "users"),
        sa.Column("hours", sa.Float(), nullable=False),
        sa.Column("note", sa.String(300), server_default="", nullable=False),
        _key(), *_stamps(),
        sa.CheckConstraint("hours > 0 AND hours <= 500", name="range"),
    )
    op.create_index("ix_student_estimates_assessment", "student_estimates", ["assessment_id"])
    op.create_index("ix_student_estimates_student_assessment", "student_estimates",
                    ["student_id", "assessment_id", "created_at"])
    op.create_table(
        "effort_logs",
        _link("student_id", "users"),
        _link("assessment_id", "assessments"),
        sa.Column("hours", sa.Float(), nullable=False),
        sa.Column("source", sa.String(12), nullable=False),
        _key(), *_stamps(),
        sa.UniqueConstraint("student_id", "assessment_id"),
        sa.CheckConstraint("hours >= 0 AND hours <= 500", name="range"),
    )
    op.create_index("ix_effort_logs_assessment", "effort_logs", ["assessment_id"])
    op.create_table(
        "time_entries",
        _link("student_id", "users"),
        _link("assessment_id", "assessments", "SET NULL", nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("accumulated_seconds", sa.Integer(), nullable=False),
        _key(), *_stamps(),
        sa.CheckConstraint("accumulated_seconds >= 0", name="time_entry_nonnegative"),
    )
    op.create_index("ix_time_entries_student_assessment", "time_entries", ["student_id", "assessment_id"])


def downgrade() -> None:
    """Drops what this migration added, with what was stored there."""
    for table in ("time_entries", "effort_logs", "student_estimates", "study_blocks", "exam_sessions",
                  "milestone_dependencies", "milestones", "attendance_records", "lesson_progress", "course_lessons",
                  "course_modules", "holidays"):
        op.drop_table(table)
    for table, column, target in SAME_INSTITUTION:
        op.drop_constraint(f"{table}_institution_id_{column}_fkey", table, type_="foreignkey")
        op.create_foreign_key(f"{table}_{column}_fkey", table, target, [column], ["id"], ondelete="CASCADE")
    op.drop_column("sections", "cohort_id")
    op.drop_column("sections", "institution_id")
    op.drop_table("cohorts")
    for table in ("departments", "programs", "terms", "courses"):
        op.drop_constraint(f"{table}_institution_id_id_key", table, type_="unique")
    for table, name, _ in CHECKS:
        op.drop_constraint(name, table, type_="check")
    for table, column in ADDED:
        op.drop_column(table, column)
    op.alter_column("courses", "color", server_default="#3b4fd8")
