"""One shape for the academic tables of all members (features 5, 7, 8, 20).

Each assessment now belongs to exactly one section. Work that was linked to several sections becomes one copy for
each of them, with the same `external_id`, and every student's progress follows their own section.

Combines Fahim's three migrations (c3d4e5f6a7b8, d4e5f6a7b8c9, e5f6a7b8c9d0), whose IDs were also used on Asif's
branch for other tables.

Revision ID: b9c0d1e2f3a4
Revises: a8b9c0d1e2f3
"""

import sqlalchemy as sa
from alembic import op

revision = "b9c0d1e2f3a4"
down_revision = "a8b9c0d1e2f3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    _extend_courses()
    _give_each_assessment_its_section()
    _create_extension_tables()
    _create_submission_tables()
    _create_discussion_tables()


def _extend_courses() -> None:
    op.add_column("courses", sa.Column("description", sa.Text(), server_default="", nullable=False))
    op.add_column("courses", sa.Column("status", sa.String(20), server_default="active", nullable=False))
    op.add_column("courses", sa.Column("created_by", sa.Uuid(), nullable=True))
    op.create_foreign_key(None, "courses", "users", ["created_by"], ["id"], ondelete="RESTRICT")

    op.add_column("courses", sa.Column("department_id", sa.Uuid(), nullable=True))
    op.execute("""UPDATE courses c SET department_id = p.department_id FROM programs p WHERE p.id = c.program_id""")
    # A course without a program has no department to take over.
    op.execute("""
        INSERT INTO departments (id, institution_id, code, name, created_at, updated_at)
        SELECT gen_random_uuid(), institution_id, 'GENERAL', 'General', now(), now()
        FROM courses WHERE department_id IS NULL GROUP BY institution_id
        ON CONFLICT (institution_id, code) DO NOTHING""")
    op.execute("""
        UPDATE courses c SET department_id = d.id FROM departments d
        WHERE c.department_id IS NULL AND d.institution_id = c.institution_id AND d.code = 'GENERAL'""")
    op.alter_column("courses", "department_id", nullable=False)
    op.create_foreign_key(None, "courses", "departments", ["department_id"], ["id"], ondelete="CASCADE")
    op.create_index("ix_courses_department_id", "courses", ["department_id"])

    op.add_column("sections", sa.Column("instructor_id", sa.Uuid(), nullable=True))
    op.add_column("sections", sa.Column("schedule_info", sa.String(500), server_default="", nullable=False))
    op.add_column("sections", sa.Column("is_active", sa.Boolean(), server_default="true", nullable=False))
    op.create_foreign_key(None, "sections", "users", ["instructor_id"], ["id"], ondelete="SET NULL")
    op.add_column("enrollments", sa.Column("enrolled_by", sa.Uuid(), nullable=True))
    op.create_foreign_key(None, "enrollments", "users", ["enrolled_by"], ["id"], ondelete="SET NULL")


def _give_each_assessment_its_section() -> None:
    op.alter_column("assessments", "type", new_column_name="kind")
    op.alter_column("assessments", "estimated_hours", new_column_name="estimated_effort_hours", server_default="0")
    op.alter_column("assessments", "state", server_default="draft")
    op.add_column("assessments", sa.Column("description", sa.Text(), server_default="", nullable=False))
    op.add_column("assessments", sa.Column("available_until", sa.DateTime(timezone=True), nullable=True))
    op.add_column("assessments", sa.Column("submission_instructions", sa.Text(), server_default="", nullable=False))
    op.add_column("assessments", sa.Column("max_marks", sa.Float(), server_default="100", nullable=False))
    op.add_column("assessments", sa.Column("created_by", sa.Uuid(), nullable=True))
    op.create_foreign_key(None, "assessments", "users", ["created_by"], ["id"], ondelete="RESTRICT")
    op.drop_constraint("assessments_course_id_external_id_key", "assessments", type_="unique")

    op.add_column("assessments", sa.Column("section_id", sa.Uuid(), nullable=True))
    op.execute("""
        UPDATE assessments a SET section_id = first.section_id
        FROM (SELECT DISTINCT ON (l.assessment_id) l.assessment_id, l.section_id
              FROM assessment_sections l JOIN sections s ON s.id = l.section_id
              ORDER BY l.assessment_id, s.code, s.id) first
        WHERE first.assessment_id = a.id""")
    # One copy for every further section.
    op.execute("""
        INSERT INTO assessments (id, section_id, course_id, external_id, title, kind, due_at, estimated_effort_hours,
                                 release_at, state, created_at, updated_at)
        SELECT gen_random_uuid(), l.section_id, a.course_id, a.external_id, a.title, a.kind, a.due_at,
               a.estimated_effort_hours, a.release_at, a.state, a.created_at, a.updated_at
        FROM assessment_sections l JOIN assessments a ON a.id = l.assessment_id
        WHERE l.section_id <> a.section_id""")
    op.execute("""
        UPDATE assessment_progress p SET assessment_id = copy.id
        FROM assessments a, assessments copy, enrollments e
        WHERE p.assessment_id = a.id AND copy.course_id = a.course_id AND copy.external_id = a.external_id
          AND copy.id <> a.id AND e.section_id = copy.section_id AND e.student_id = p.student_id
          AND NOT EXISTS (SELECT 1 FROM enrollments own
                          WHERE own.section_id = a.section_id AND own.student_id = p.student_id)""")
    # Linked to no section, so nobody could see it: it stays hidden, as a draft in the course's first section.
    op.execute("""
        UPDATE assessments a SET state = 'draft', section_id =
            (SELECT s.id FROM sections s WHERE s.course_id = a.course_id ORDER BY s.code, s.id LIMIT 1)
        WHERE a.section_id IS NULL""")

    op.alter_column("assessments", "section_id", nullable=False)
    op.create_foreign_key(None, "assessments", "sections", ["section_id"], ["id"], ondelete="CASCADE")
    op.create_unique_constraint("assessments_section_id_external_id_key", "assessments", ["section_id", "external_id"])
    op.create_index("ix_assessments_section_id", "assessments", ["section_id"])
    op.create_index("ix_assessments_section_due", "assessments", ["section_id", "due_at"])
    op.drop_column("assessments", "course_id")
    op.drop_table("assessment_sections")


def _create_extension_tables() -> None:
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
        sa.Column("source", sa.String(20), server_default="extension", nullable=False),
        sa.Column("approved_by", sa.Uuid(), nullable=True),
        sa.Column("extension_request_id", sa.Uuid(), nullable=True),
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


def _create_submission_tables() -> None:
    op.create_table(
        "submissions",
        sa.Column("assessment_id", sa.Uuid(), nullable=False),
        sa.Column("student_id", sa.Uuid(), nullable=False),
        sa.Column("body", sa.Text(), server_default="", nullable=False),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("penalty_percent", sa.Float(), server_default="0", nullable=False),
        sa.Column("waived", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("waiver_reason", sa.String(1000), server_default="", nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["assessment_id"], ["assessments.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["student_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("assessment_id", "student_id"),
    )
    op.create_index("ix_submissions_assessment_id", "submissions", ["assessment_id"])
    op.create_index("ix_submissions_student_id", "submissions", ["student_id"])
    op.create_index("ix_submissions_assessment_submitted", "submissions", ["assessment_id", "submitted_at"])

    op.create_table(
        "grades",
        sa.Column("submission_id", sa.Uuid(), nullable=False),
        sa.Column("raw_score", sa.Float(), nullable=False),
        sa.Column("adjusted_score", sa.Float(), nullable=False),
        sa.Column("feedback", sa.Text(), server_default="", nullable=False),
        sa.Column("graded_by", sa.Uuid(), nullable=True),
        sa.Column("graded_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("raw_score >= 0", name="grade_nonnegative_raw"),
        sa.ForeignKeyConstraint(["submission_id"], ["submissions.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["graded_by"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("submission_id"),
    )


def _create_discussion_tables() -> None:
    op.create_table(
        "announcements",
        sa.Column("institution_id", sa.Uuid(), nullable=True),
        sa.Column("scope_type", sa.String(20), nullable=False),
        sa.Column("scope_id", sa.Uuid(), nullable=True),
        sa.Column("author_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("body", sa.String(8000), nullable=False),
        sa.Column("is_pinned", sa.Boolean(), nullable=False),
        sa.Column("publish_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("is_archived", sa.Boolean(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "scope_type IN ('course', 'section', 'program', 'institution')",
            name="ck_announcement_scope_type",
        ),
        sa.ForeignKeyConstraint(["institution_id"], ["institutions.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["author_id"], ["users.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_announcements_institution_id", "announcements", ["institution_id"])
    op.create_index("ix_announcements_scope_id", "announcements", ["scope_id"])
    op.create_index("ix_announcements_author_id", "announcements", ["author_id"])
    op.create_index("ix_announcements_publish_at", "announcements", ["publish_at"])
    op.create_index(
        "ix_announcements_scope_published",
        "announcements",
        ["scope_type", "scope_id", "publish_at"],
    )

    op.create_table(
        "discussion_threads",
        sa.Column("assessment_id", sa.Uuid(), nullable=False),
        sa.Column("author_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("body", sa.String(6000), nullable=False),
        sa.Column("is_locked", sa.Boolean(), nullable=False),
        sa.Column("is_pinned", sa.Boolean(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["assessment_id"], ["assessments.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["author_id"], ["users.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_discussion_threads_assessment_id", "discussion_threads", ["assessment_id"])
    op.create_index("ix_discussion_threads_author_id", "discussion_threads", ["author_id"])
    op.create_index(
        "ix_discussion_threads_assessment_created",
        "discussion_threads",
        ["assessment_id", "created_at"],
    )

    op.create_table(
        "discussion_replies",
        sa.Column("thread_id", sa.Uuid(), nullable=False),
        sa.Column("author_id", sa.Uuid(), nullable=False),
        sa.Column("parent_reply_id", sa.Uuid(), nullable=True),
        sa.Column("body", sa.String(6000), nullable=False),
        sa.Column("is_accepted_answer", sa.Boolean(), nullable=False),
        sa.Column("is_moderated", sa.Boolean(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["thread_id"], ["discussion_threads.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["author_id"], ["users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["parent_reply_id"], ["discussion_replies.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_discussion_replies_thread_id", "discussion_replies", ["thread_id"])
    op.create_index("ix_discussion_replies_author_id", "discussion_replies", ["author_id"])
    op.create_index(
        "ix_discussion_replies_thread_created",
        "discussion_replies",
        ["thread_id", "created_at"],
    )


def downgrade() -> None:
    """Back to one assessment for several sections. The tables that this migration added are dropped."""
    for table in ("discussion_replies", "discussion_threads", "announcements", "grades", "submissions",
                  "late_policies", "due_date_overrides", "extension_requests"):
        op.drop_table(table)

    op.create_table(
        "assessment_sections",
        sa.Column("assessment_id", sa.Uuid(), sa.ForeignKey("assessments.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("section_id", sa.Uuid(), sa.ForeignKey("sections.id", ondelete="CASCADE"), primary_key=True),
    )
    op.create_index("ix_assessment_sections_section_id", "assessment_sections", ["section_id"])
    op.add_column("assessments", sa.Column("course_id", sa.Uuid(), nullable=True))
    op.execute("UPDATE assessments a SET course_id = s.course_id FROM sections s WHERE s.id = a.section_id")
    # The copies of one LMS assessment become one row again; the published ones keep their sections.
    op.execute("""
        CREATE TEMPORARY TABLE kept ON COMMIT DROP AS
        SELECT id, section_id, state,
               CASE WHEN external_id IS NULL THEN id
                    ELSE first_value(id) OVER (PARTITION BY course_id, external_id
                                               ORDER BY state = 'published' DESC, created_at, id) END AS keeper
        FROM assessments""")
    op.execute("""
        INSERT INTO assessment_sections (assessment_id, section_id)
        SELECT keeper, section_id FROM kept WHERE keeper = id OR state = 'published'""")
    op.execute("""
        UPDATE assessment_progress p SET assessment_id = k.keeper FROM kept k
        WHERE k.id = p.assessment_id AND k.keeper <> k.id AND NOT EXISTS (
            SELECT 1 FROM assessment_progress q WHERE q.assessment_id = k.keeper AND q.student_id = p.student_id)""")
    op.execute("DELETE FROM assessments a USING kept k WHERE k.id = a.id AND k.keeper <> k.id")
    op.alter_column("assessments", "course_id", nullable=False)
    op.create_foreign_key(None, "assessments", "courses", ["course_id"], ["id"], ondelete="CASCADE")
    op.create_index("ix_assessments_course_id", "assessments", ["course_id"])
    for column in ("section_id", "created_by", "max_marks", "submission_instructions", "available_until",
                   "description"):
        op.drop_column("assessments", column)  # with its indexes and constraints
    op.create_unique_constraint("assessments_course_id_external_id_key", "assessments", ["course_id", "external_id"])
    op.alter_column("assessments", "state", server_default="published")
    op.alter_column("assessments", "estimated_effort_hours", new_column_name="estimated_hours", server_default="1")
    op.alter_column("assessments", "kind", new_column_name="type")

    op.drop_column("enrollments", "enrolled_by")
    for column in ("is_active", "schedule_info", "instructor_id"):
        op.drop_column("sections", column)
    for column in ("department_id", "created_by", "status", "description"):
        op.drop_column("courses", column)
