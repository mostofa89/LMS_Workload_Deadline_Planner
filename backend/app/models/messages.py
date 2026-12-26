"""Likes in discussions, and messages between people (feature 20)."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base, Timestamps, UUIDPk, utcnow


class DiscussionLike(UUIDPk, Base):
    """One person likes one thread or one reply."""

    __tablename__ = "discussion_likes"
    __table_args__ = (
        Index("uq_like_thread", "user_id", "thread_id", unique=True, postgresql_where=text("thread_id IS NOT NULL")),
        Index("uq_like_reply", "user_id", "reply_id", unique=True, postgresql_where=text("reply_id IS NOT NULL")),
        CheckConstraint("(thread_id IS NULL) <> (reply_id IS NULL)", name="like_target"),
    )
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    thread_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("discussion_threads.id", ondelete="CASCADE"), index=True
    )
    reply_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("discussion_replies.id", ondelete="CASCADE"), index=True
    )


class Conversation(UUIDPk, Timestamps, Base):
    """Messages between a few people, or the chat of a project group."""

    __tablename__ = "conversations"
    institution_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("institutions.id", ondelete="CASCADE"), index=True)
    subject: Mapped[str] = mapped_column(String(200), default="", server_default="")
    board_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("project_boards.id", ondelete="CASCADE"), index=True)
    last_message_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    members: Mapped[list[ConversationMember]] = relationship(cascade="all, delete-orphan")


class ConversationMember(Base):
    __tablename__ = "conversation_members"
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, index=True)
    last_read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Message(UUIDPk, Base):
    __tablename__ = "messages"
    conversation_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("conversations.id", ondelete="CASCADE"), index=True)
    sender_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    body: Mapped[str] = mapped_column(Text)
    sent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
