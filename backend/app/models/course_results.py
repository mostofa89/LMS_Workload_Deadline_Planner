"""Academic records used by F04 course cards. Institution and course come from the section."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base, Timestamps, UUIDPk

if TYPE_CHECKING:
    from app.models.calendar import Milestone

from app.models.academic import Enrollment, Section
from app.models.model import User


class Assessment(UUIDPk, Timestamps, Base):
    __tablename__ = "assessments"
    __table_args__ = (
        Index("ix_assessments_section_due", "section_id", "due_at"),
        CheckConstraint("estimated_effort_hours >= 0", name="assessment_effort_nonnegative"),
        CheckConstraint("max_marks >= 0", name="assessment_nonnegative_marks"),
    )
    section_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("sections.id"))
    kind: Mapped[str] = mapped_column(String(20), default="assignment", server_default="assignment")
    description: Mapped[str] = mapped_column(Text, default="", server_default="")
    title: Mapped[str] = mapped_column(String(200))
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    estimated_effort_hours: Mapped[float] = mapped_column(Float, default=0, server_default="0")
    max_marks: Mapped[float] = mapped_column(Float, default=100)
    state: Mapped[str] = mapped_column(String(20), default="draft")
    canceled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    section: Mapped[Section] = relationship()
    milestones: Mapped[list[Milestone]] = relationship(
        back_populates="assessment",
        order_by="Milestone.position",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class Submission(UUIDPk, Timestamps, Base):
    __tablename__ = "submissions"
    __table_args__ = (UniqueConstraint("assessment_id", "student_id"),)
    assessment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("assessments.id", ondelete="CASCADE"))
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    submitted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    assessment: Mapped[Assessment] = relationship()
    student: Mapped[User] = relationship()


class Grade(UUIDPk, Timestamps, Base):
    __tablename__ = "grades"
    __table_args__ = (CheckConstraint("raw_score >= 0", name="grade_nonnegative_raw"),)
    submission_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("submissions.id", ondelete="CASCADE"), unique=True)
    raw_score: Mapped[float] = mapped_column(Float)
    adjusted_score: Mapped[float] = mapped_column(Float)
    graded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    submission: Mapped[Submission] = relationship()


class AttendanceRecord(UUIDPk, Base):
    __tablename__ = "attendance_records"
    __table_args__ = (
        UniqueConstraint("section_id", "student_id", "session_date"),
        ForeignKeyConstraint(["section_id", "student_id"], ["enrollments.section_id", "enrollments.student_id"]),
        CheckConstraint("status IN ('present','late','absent','excused')", name="attendance_status"),
    )
    section_id: Mapped[uuid.UUID] = mapped_column()
    student_id: Mapped[uuid.UUID] = mapped_column(index=True)
    session_date: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(10), default="present")
    enrollment: Mapped[Enrollment] = relationship()
