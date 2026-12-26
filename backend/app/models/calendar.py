"""F06 read-side data shared with project milestones and academic scheduling."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base, Timestamps, UUIDPk
from app.models.course_results import Assessment


class Milestone(UUIDPk, Timestamps, Base):
    __tablename__ = "milestones"
    assessment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("assessments.id", ondelete="CASCADE"), index=True)
    assessment: Mapped[Assessment] = relationship(back_populates="milestones")
    title: Mapped[str] = mapped_column(String(200))
    deliverable: Mapped[str] = mapped_column(String(300), default="")
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    weight: Mapped[float] = mapped_column(Float, default=0)
    progress: Mapped[int] = mapped_column(Integer, default=0)
    position: Mapped[int] = mapped_column(Integer, default=0)


class MilestoneDependency(Base):
    """Directed edge from a project milestone to a prerequisite."""

    __tablename__ = "milestone_dependencies"
    __table_args__ = (
        CheckConstraint("milestone_id <> depends_on_id", name="milestone_not_self"),
        Index("ix_milestone_dependencies_depends_on_id", "depends_on_id"),
    )
    milestone_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("milestones.id", ondelete="CASCADE"), primary_key=True
    )
    depends_on_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("milestones.id", ondelete="CASCADE"), primary_key=True
    )


class DueDateOverride(UUIDPk, Timestamps, Base):
    """Student-only deadline adjustment (from an approved extension or a
    staff accommodation). Overrides can only move the effective deadline later."""

    __tablename__ = "due_date_overrides"
    __table_args__ = (UniqueConstraint("assessment_id", "student_id"),)
    assessment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("assessments.id", ondelete="CASCADE"), index=True)
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    source: Mapped[str] = mapped_column(String(20), default="extension", server_default="extension")
    approved_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    extension_request_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("extension_requests.id", ondelete="RESTRICT"), unique=True
    )


class StudyBlock(UUIDPk, Timestamps, Base):
    __tablename__ = "study_blocks"
    __table_args__ = (
        Index("ix_study_blocks_student_start", "student_id", "start_at"),
        CheckConstraint("end_at > start_at", name="positive"),
    )
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    assessment_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("assessments.id", ondelete="CASCADE"))
    start_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    end_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ExamSession(UUIDPk, Timestamps, Base):
    """Registrar-scheduled sitting for an exam-type assessment."""

    __tablename__ = "exam_sessions"
    __table_args__ = (
        CheckConstraint("duration_minutes > 0 AND duration_minutes <= 600", name="duration"),
        Index("ix_exam_sessions_term_start", "term_id", "starts_at"),
    )
    assessment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("assessments.id", ondelete="CASCADE"), unique=True)
    term_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("terms.id", ondelete="CASCADE"))
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    duration_minutes: Mapped[int] = mapped_column(Integer, default=120)
    room: Mapped[str] = mapped_column(String(60), default="")
