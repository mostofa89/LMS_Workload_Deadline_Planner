"""Likes in discussions and messages between people get tables. Threads get tags and a number of views, and longer texts
fit in announcements, threads and replies.

Revision ID: a4b5c6d7e8f0
Revises: f3a4b5c6d7e8
"""

import sqlalchemy as sa
from alembic import op

revision = "a4b5c6d7e8f0"
down_revision = "f3a4b5c6d7e8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table("conversations",
        sa.Column("institution_id", sa.Uuid(), nullable=False),
        sa.Column("subject", sa.String(length=200), server_default="", nullable=False),
        sa.Column("board_id", sa.Uuid()),
        sa.Column("last_message_at", sa.DateTime(timezone=True)),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["board_id"], ["project_boards.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["institution_id"], ["institutions.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id")
    )
    op.create_index("ix_conversations_board_id", "conversations", ["board_id"])
    op.create_index("ix_conversations_institution_id", "conversations", ["institution_id"])
    op.create_table("conversation_members",
        sa.Column("conversation_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("last_read_at", sa.DateTime(timezone=True)),
        sa.ForeignKeyConstraint(["conversation_id"], ["conversations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("conversation_id", "user_id")
    )
    op.create_index("ix_conversation_members_user_id", "conversation_members", ["user_id"])
    op.create_table("messages",
        sa.Column("conversation_id", sa.Uuid(), nullable=False),
        sa.Column("sender_id", sa.Uuid()),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(["conversation_id"], ["conversations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["sender_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id")
    )
    op.create_index("ix_messages_conversation_id", "messages", ["conversation_id"])
    op.create_index("ix_messages_sent_at", "messages", ["sent_at"])
    op.create_table("discussion_likes",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("thread_id", sa.Uuid()),
        sa.Column("reply_id", sa.Uuid()),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.CheckConstraint("(thread_id IS NULL) <> (reply_id IS NULL)", name="like_target"),
        sa.ForeignKeyConstraint(["reply_id"], ["discussion_replies.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["thread_id"], ["discussion_threads.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id")
    )
    op.create_index("ix_discussion_likes_reply_id", "discussion_likes", ["reply_id"])
    op.create_index("ix_discussion_likes_thread_id", "discussion_likes", ["thread_id"])
    op.create_index("ix_discussion_likes_user_id", "discussion_likes", ["user_id"])
    op.create_index("uq_like_reply", "discussion_likes",
        ["user_id", "reply_id"], unique=True, postgresql_where=sa.text("reply_id IS NOT NULL"))
    op.create_index("uq_like_thread", "discussion_likes",
        ["user_id", "thread_id"], unique=True, postgresql_where=sa.text("thread_id IS NOT NULL"))
    op.alter_column("announcements", "body", type_=sa.Text())
    op.alter_column("discussion_replies", "body", type_=sa.Text())
    op.add_column("discussion_threads", sa.Column("tags", sa.JSON(), server_default="[]", nullable=False))
    op.add_column("discussion_threads", sa.Column("view_count", sa.Integer(), server_default="0", nullable=False))
    op.alter_column("discussion_threads", "body", type_=sa.Text())


def downgrade() -> None:
    op.alter_column("discussion_threads", "body", type_=sa.String(6000), postgresql_using="left(body, 6000)")
    op.drop_column("discussion_threads", "view_count")
    op.drop_column("discussion_threads", "tags")
    op.alter_column("discussion_replies", "body", type_=sa.String(6000), postgresql_using="left(body, 6000)")
    op.alter_column("announcements", "body", type_=sa.String(8000), postgresql_using="left(body, 8000)")
    op.drop_index("uq_like_thread", table_name="discussion_likes", postgresql_where=sa.text("thread_id IS NOT NULL"))
    op.drop_index("uq_like_reply", table_name="discussion_likes", postgresql_where=sa.text("reply_id IS NOT NULL"))
    op.drop_index("ix_discussion_likes_user_id", table_name="discussion_likes")
    op.drop_index("ix_discussion_likes_thread_id", table_name="discussion_likes")
    op.drop_index("ix_discussion_likes_reply_id", table_name="discussion_likes")
    op.drop_table("discussion_likes")
    op.drop_index("ix_messages_sent_at", table_name="messages")
    op.drop_index("ix_messages_conversation_id", table_name="messages")
    op.drop_table("messages")
    op.drop_index("ix_conversation_members_user_id", table_name="conversation_members")
    op.drop_table("conversation_members")
    op.drop_index("ix_conversations_institution_id", table_name="conversations")
    op.drop_index("ix_conversations_board_id", table_name="conversations")
    op.drop_table("conversations")
