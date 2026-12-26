"""F06 read-side data shared with project milestones and academic scheduling."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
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


class StudyPlan(UUIDPk, Timestamps, Base):
    """One run of the study planner for a student. The newest is `active`; earlier ones stay as `superseded`."""

    __tablename__ = "study_plans"
    __table_args__ = (Index("ix_study_plans_student_created", "student_id", "created_at"),)
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    status: Mapped[str] = mapped_column(String(12), default="active")
    horizon_start: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    horizon_end: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    blocks_created: Mapped[int] = mapped_column(Integer, default=0)
    blocks_kept: Mapped[int] = mapped_column(Integer, default=0)
    unscheduled: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    notes: Mapped[list[str]] = mapped_column(JSON, default=list)


class StudyBlock(UUIDPk, Timestamps, Base):
    __tablename__ = "study_blocks"
    __table_args__ = (
        Index("ix_study_blocks_student_start", "student_id", "start_at"),
        CheckConstraint("end_at > start_at", name="positive"),
    )
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    plan_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("study_plans.id", ondelete="SET NULL"), index=True)
    assessment_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("assessments.id", ondelete="CASCADE"))
    start_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    end_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(12), default="suggested")  # suggested | accepted
    locked: Mapped[bool] = mapped_column(Boolean, default=False)  # moved or accepted: a new plan keeps it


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
    seats: Mapped[int | None] = mapped_column(Integer)
    invigilator_ids: Mapped[list[str]] = mapped_column(JSON, default=list, server_default="[]")
    scheduled_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class ClashRecord(UUIDPk, Base):
    """Two major assessments that clash, found by the regular check of the whole term (`run_key` names one check)."""

    __tablename__ = "clash_records"
    __table_args__ = (Index("ix_clash_run", "run_key"),)
    institution_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("institutions.id", ondelete="CASCADE"), index=True)
    run_key: Mapped[str] = mapped_column(String(40))
    assessment_a_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("assessments.id", ondelete="CASCADE"))
    assessment_b_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("assessments.id", ondelete="CASCADE"))
    affected_students: Mapped[int] = mapped_column(Integer)
    detected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    note: Mapped[str] = mapped_column(Text, default="")


class DeadlineChangeRequest(UUIDPk, Timestamps, Base):
    """An instructor asks for another due date, to balance the work of several courses."""

    __tablename__ = "deadline_change_requests"
    assessment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("assessments.id", ondelete="CASCADE"), index=True)
    requested_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    proposed_due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    reason: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(12), default="open")  # open | accepted | declined
    decided_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    decision_comment: Mapped[str | None] = mapped_column(Text)
