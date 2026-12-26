"""Assessments, submissions, grades and attendance (features 4, 5, 7, 8, 12). Institution and course come from the
section."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.ext.associationproxy import AssociationProxy, association_proxy
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base, Timestamps, UUIDPk

if TYPE_CHECKING:
    from app.models.calendar import Milestone

from app.models.academic import Enrollment, Section
from app.models.model import LatePolicy, User


class Assessment(UUIDPk, Timestamps, Base):
    """Work set for one section. `external_id` is the LMS's own ID: work for several sections is imported as one
    assessment for each of them, with the same `external_id`."""

    __tablename__ = "assessments"
    __table_args__ = (
        UniqueConstraint("section_id", "external_id"),
        Index("ix_assessments_section_due", "section_id", "due_at"),
        CheckConstraint("estimated_effort_hours >= 0", name="assessment_effort_nonnegative"),
        CheckConstraint("max_marks >= 0", name="assessment_nonnegative_marks"),
        CheckConstraint("weight >= 0 AND weight <= 100", name="assessment_weight"),
        CheckConstraint("difficulty IS NULL OR (difficulty BETWEEN 1 AND 5)", name="assessment_difficulty"),
        Index("ix_assessments_state_due", "state", "due_at"),
    )
    section_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("sections.id", ondelete="CASCADE"), index=True)
    external_id: Mapped[str | None] = mapped_column(String(100))
    kind: Mapped[str] = mapped_column(String(30), default="assignment", server_default="assignment")
    description: Mapped[str] = mapped_column(Text, default="", server_default="")
    title: Mapped[str] = mapped_column(String(200))
    release_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    available_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    submission_instructions: Mapped[str] = mapped_column(Text, default="", server_default="")
    estimated_effort_hours: Mapped[float] = mapped_column(Float, default=0, server_default="0")
    max_marks: Mapped[float] = mapped_column(Float, default=100, server_default="100")
    weight: Mapped[float] = mapped_column(Numeric(5, 2), default=0, server_default="0")  # percent of the course
    difficulty: Mapped[int | None] = mapped_column(Integer)  # 1 to 5
    submission_type: Mapped[str] = mapped_column(String(20), default="file", server_default="file")  # file | text |
    # in_person | none
    state: Mapped[str] = mapped_column(String(20), default="draft", server_default="draft")
    publish_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    canceled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    version: Mapped[int] = mapped_column(Integer, default=1, server_default="1")  # stops one edit overwriting another
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    section: Mapped[Section] = relationship()
    institution_id: AssociationProxy[uuid.UUID] = association_proxy("section", "institution_id")
    late_policy: Mapped[LatePolicy | None] = relationship(
        lazy="selectin", cascade="all, delete-orphan", passive_deletes=True
    )
    milestones: Mapped[list[Milestone]] = relationship(
        back_populates="assessment",
        order_by="Milestone.position",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


def _submitted_at(context) -> datetime:
    """When nobody gave the due date that counted, the work counts as on time."""
    return context.get_current_parameters()["submitted_at"]


class Submission(UUIDPk, Timestamps, Base):
    """A student's submission (text, a file or both) and its late penalty. The mark is in `grades`."""

    __tablename__ = "submissions"
    __table_args__ = (
        UniqueConstraint("assessment_id", "student_id"),
        Index("ix_submissions_assessment_submitted", "assessment_id", "submitted_at"),
    )

    assessment_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("assessments.id", ondelete="CASCADE"), index=True
    )
    student_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    body: Mapped[str] = mapped_column(Text, default="", server_default="")
    submitted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    file_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("stored_files.id", ondelete="SET NULL"), index=True)
    effective_due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_submitted_at)
    is_late: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    late_days: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    penalty_percent: Mapped[float] = mapped_column(Float, default=0.0, server_default="0")
    waived: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    waiver_reason: Mapped[str] = mapped_column(String(1000), default="", server_default="")
    waived_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))

    assessment: Mapped[Assessment] = relationship()
    student: Mapped[User] = relationship(foreign_keys=[student_id])
    grade: Mapped[Grade | None] = relationship(
        back_populates="submission", uselist=False, lazy="joined", cascade="all, delete-orphan"
    )

    @property
    def raw_score(self) -> float | None:
        return self.grade.raw_score if self.grade else None

    @property
    def adjusted_score(self) -> float | None:
        return self.grade.adjusted_score if self.grade else None

    @property
    def feedback(self) -> str:
        return self.grade.feedback if self.grade else ""

    @property
    def graded_by(self) -> uuid.UUID | None:
        return self.grade.graded_by if self.grade else None

    @property
    def graded_at(self) -> datetime | None:
        return self.grade.graded_at if self.grade else None


class Grade(UUIDPk, Timestamps, Base):
    """The mark for one submission. `adjusted_score` is the raw score less the late penalty."""

    __tablename__ = "grades"
    __table_args__ = (CheckConstraint("raw_score >= 0", name="grade_nonnegative_raw"),)

    submission_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("submissions.id", ondelete="CASCADE"), unique=True)
    raw_score: Mapped[float] = mapped_column(Float)
    adjusted_score: Mapped[float] = mapped_column(Float)
    feedback: Mapped[str] = mapped_column(Text, default="", server_default="")
    graded_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    graded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    version: Mapped[int] = mapped_column(Integer, default=1, server_default="1")

    submission: Mapped[Submission] = relationship(back_populates="grade")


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
