"""F10 estimate history and the two independent sources of actual effort."""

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
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base, Timestamps, UUIDPk


class StudentEstimate(UUIDPk, Timestamps, Base):
    """A student's own estimate of the time an assessment will take (F10). Every estimate or revision is a
    new row, so the history is kept; the latest row is the current estimate. Kept apart from the
    instructor's estimate (`assessments.estimated_effort_hours`), from actual effort (`effort_logs`) and
    from timer entries (`time_entries`); it never changes the instructor's value."""

    __tablename__ = "student_estimates"
    __table_args__ = (
        CheckConstraint("hours > 0 AND hours <= 500", name="range"),
        Index("ix_student_estimates_student_assessment", "student_id", "assessment_id", "created_at"),
        Index("ix_student_estimates_assessment", "assessment_id"),
    )
    assessment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("assessments.id", ondelete="CASCADE"))
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    hours: Mapped[float] = mapped_column(Float)
    note: Mapped[str] = mapped_column(String(300), default="", server_default="")


class WorkloadEstimate(UUIDPk, Timestamps, Base):
    """Each effort estimate an instructor has set for an assessment, and the model's or rule's prediction shown beside
    it. `assessments.estimated_effort_hours` holds the current one; a prediction is never applied by itself."""

    __tablename__ = "workload_estimates"
    __table_args__ = (
        CheckConstraint("hours >= 0", name="workload_estimate_nonnegative"),
        Index("ix_workload_estimates_assessment", "assessment_id", "created_at"),
    )
    assessment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("assessments.id", ondelete="CASCADE"))
    source: Mapped[str] = mapped_column(String(12))  # instructor | ml | rule
    hours: Mapped[float] = mapped_column(Float)
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class EffortLog(UUIDPk, Timestamps, Base):
    """A student's reported actual effort for one assessment (one row per
    student and assessment; re-reporting updates it). Timer/manual time
    entries are kept separately in time_entries."""

    __tablename__ = "effort_logs"
    __table_args__ = (
        UniqueConstraint("student_id", "assessment_id"),
        CheckConstraint("hours >= 0 AND hours <= 500", name="range"),
        Index("ix_effort_logs_assessment", "assessment_id"),
    )
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    assessment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("assessments.id", ondelete="CASCADE"))
    hours: Mapped[float] = mapped_column(Float)
    source: Mapped[str] = mapped_column(String(12), default="self_report")


class TimeEntry(UUIDPk, Timestamps, Base):
    """Time a student worked, from the timer or typed in. `state` is `stopped` once it is finished."""

    __tablename__ = "time_entries"
    __table_args__ = (
        Index("ix_time_entries_student_assessment", "student_id", "assessment_id"),
        Index("ix_time_entries_student_started", "student_id", "started_at"),
        CheckConstraint("accumulated_seconds >= 0", name="time_entry_nonnegative"),
    )
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    assessment_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("assessments.id", ondelete="SET NULL"))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    accumulated_seconds: Mapped[int] = mapped_column(Integer, default=0)
    state: Mapped[str] = mapped_column(String(10), default="stopped", server_default="stopped")
    source: Mapped[str] = mapped_column(String(10), default="manual", server_default="manual")  # timer | manual
    note: Mapped[str] = mapped_column(String(300), default="", server_default="")
