"""Announcements and discussion threads (F20).

Revision ID: e5f6a7b8c9d0
Revises: d4e5f6a7b8c9
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "e5f6a7b8c9d0"
down_revision: Union[str, None] = "d4e5f6a7b8c9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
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
    op.drop_index("ix_discussion_replies_thread_created", table_name="discussion_replies")
    op.drop_index("ix_discussion_replies_author_id", table_name="discussion_replies")
    op.drop_index("ix_discussion_replies_thread_id", table_name="discussion_replies")
    op.drop_table("discussion_replies")
    op.drop_index("ix_discussion_threads_assessment_created", table_name="discussion_threads")
    op.drop_index("ix_discussion_threads_author_id", table_name="discussion_threads")
    op.drop_index("ix_discussion_threads_assessment_id", table_name="discussion_threads")
    op.drop_table("discussion_threads")
    op.drop_index("ix_announcements_scope_published", table_name="announcements")
    op.drop_index("ix_announcements_publish_at", table_name="announcements")
    op.drop_index("ix_announcements_author_id", table_name="announcements")
    op.drop_index("ix_announcements_scope_id", table_name="announcements")
    op.drop_index("ix_announcements_institution_id", table_name="announcements")
    op.drop_table("announcements")