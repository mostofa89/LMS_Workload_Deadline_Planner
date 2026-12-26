"""Academic hierarchy, enrollments and module progress (features 4, 5, 12, 13)."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    select,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base, Timestamps, UUIDPk


class CourseLesson(UUIDPk, Timestamps, Base):
    __tablename__ = "course_lessons"
    __table_args__ = (CheckConstraint("kind IN ('video','pdf','reading','quiz')", name="lesson_kind"),)
    module_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("course_modules.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(10), default="reading")
    duration_minutes: Mapped[int] = mapped_column(Integer, default=10)
    position: Mapped[int] = mapped_column(Integer, default=0)
    module: Mapped[CourseModule] = relationship(back_populates="lessons")


class LessonProgress(Base):
    __tablename__ = "lesson_progress"
    lesson_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("course_lessons.id", ondelete="CASCADE"), primary_key=True
    )
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    completed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Department(UUIDPk, Timestamps, Base):
    __tablename__ = "departments"
    __table_args__ = (
        UniqueConstraint("institution_id", "id"),
        UniqueConstraint("institution_id", "code"),
    )
    institution_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("institutions.id", ondelete="CASCADE"), index=True)
    code: Mapped[str] = mapped_column(String(30))
    name: Mapped[str] = mapped_column(String(200))


class Program(UUIDPk, Timestamps, Base):
    __tablename__ = "programs"
    __table_args__ = (
        ForeignKeyConstraint(
            ["institution_id", "department_id"], ["departments.institution_id", "departments.id"], ondelete="CASCADE"
        ),
        UniqueConstraint("institution_id", "id"),
        UniqueConstraint("institution_id", "code"),
    )
    institution_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("institutions.id", ondelete="CASCADE"), index=True)
    department_id: Mapped[uuid.UUID] = mapped_column(index=True)
    code: Mapped[str] = mapped_column(String(30))
    name: Mapped[str] = mapped_column(String(200))


class Cohort(UUIDPk, Timestamps, Base):
    __tablename__ = "cohorts"
    __table_args__ = (
        ForeignKeyConstraint(["institution_id", "program_id"], ["programs.institution_id", "programs.id"],
                             ondelete="CASCADE"),
        UniqueConstraint("institution_id", "id"),
        UniqueConstraint("program_id", "code"),
    )
    institution_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("institutions.id", ondelete="CASCADE"), index=True)
    program_id: Mapped[uuid.UUID] = mapped_column(index=True)
    code: Mapped[str] = mapped_column(String(30))
    name: Mapped[str] = mapped_column(String(200))


class Term(UUIDPk, Timestamps, Base):
    __tablename__ = "terms"
    __table_args__ = (
        CheckConstraint("status in ('active','closed','archived')", name="term_status"),
        CheckConstraint("end_date >= start_date", name="term_dates"),
        UniqueConstraint("institution_id", "id"),
        UniqueConstraint("institution_id", "code"),
    )
    institution_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("institutions.id", ondelete="CASCADE"), index=True)
    code: Mapped[str] = mapped_column(String(30))
    name: Mapped[str] = mapped_column(String(120))
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date] = mapped_column(Date)
    # active | closed (over, still editable) | archived (read-only)
    status: Mapped[str] = mapped_column(String(20), default="active", server_default="active")
    # Registrar publishes the exam timetable; before that, exam sessions are
    # visible to staff only.
    timetable_published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    timetable_published_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))


class Holiday(UUIDPk, Timestamps, Base):
    __tablename__ = "holidays"
    __table_args__ = (UniqueConstraint("institution_id", "day"),)
    institution_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("institutions.id", ondelete="CASCADE"), index=True)
    day: Mapped[date] = mapped_column(Date)
    name: Mapped[str] = mapped_column(String(100))


class Course(UUIDPk, Timestamps, Base):
    __tablename__ = "courses"
    __table_args__ = (
        CheckConstraint("status in ('active','archived')", name="course_status"),
        CheckConstraint("credits BETWEEN 0 AND 30", name="course_credits"),
        ForeignKeyConstraint(
            ["institution_id", "term_id"], ["terms.institution_id", "terms.id"], ondelete="CASCADE"
        ),
        ForeignKeyConstraint(
            ["institution_id", "department_id"], ["departments.institution_id", "departments.id"], ondelete="CASCADE"
        ),
        UniqueConstraint("institution_id", "id"),
        UniqueConstraint("term_id", "code"),
    )
    institution_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("institutions.id", ondelete="CASCADE"), index=True)
    department_id: Mapped[uuid.UUID] = mapped_column(index=True)
    term_id: Mapped[uuid.UUID] = mapped_column(index=True)
    program_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("programs.id", ondelete="SET NULL"), index=True)
    code: Mapped[str] = mapped_column(String(30))
    title: Mapped[str] = mapped_column(String(200))
    credits: Mapped[float] = mapped_column(Numeric(4, 1), default=3, server_default="3")
    status: Mapped[str] = mapped_column(String(20), default="active", server_default="active")  # active | archived
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    # Presentation fields used by the web UI (course cards, charts, calendar colour).
    color: Mapped[str] = mapped_column(String(9), default="#6366f1", server_default="#6366f1")
    icon: Mapped[str] = mapped_column(String(40), default="BookOpen", server_default="BookOpen")
    description: Mapped[str] = mapped_column(Text, default="", server_default="")
    objectives: Mapped[list[str]] = mapped_column(JSON, default=list, server_default="[]")

    sections: Mapped[list[Section]] = relationship(back_populates="course")
    term: Mapped[Term] = relationship(foreign_keys=[term_id])
    department: Mapped[Department] = relationship(foreign_keys=[department_id])

    @property
    def is_active(self) -> bool:
        return self.status == "active"


def _institution_of_the_course(context: Any) -> uuid.UUID:
    course_id = context.get_current_parameters()["course_id"]
    return context.connection.scalar(select(Course.institution_id).where(Course.id == course_id))


class Section(UUIDPk, Timestamps, Base):
    __tablename__ = "sections"
    __table_args__ = (
        UniqueConstraint("course_id", "code"),
        ForeignKeyConstraint(["institution_id", "course_id"], ["courses.institution_id", "courses.id"],
                             ondelete="CASCADE"),
        ForeignKeyConstraint(["institution_id", "cohort_id"], ["cohorts.institution_id", "cohorts.id"]),
    )
    institution_id: Mapped[uuid.UUID] = mapped_column(index=True, default=_institution_of_the_course)
    course_id: Mapped[uuid.UUID] = mapped_column(index=True)
    cohort_id: Mapped[uuid.UUID | None] = mapped_column(index=True)
    cohort_code: Mapped[str] = mapped_column(String(60), default="", server_default="")  # the LMS's own cohort name
    instructor_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    code: Mapped[str] = mapped_column(String(30))
    # Weekly meetings in the institution's time zone:
    # [{"weekday": 0-6 (Mon=0), "start": "09:00", "end": "10:30", "room": "..."}]
    schedule: Mapped[list[dict[str, str | int]]] = mapped_column(JSON, default=list, server_default="[]")
    schedule_info: Mapped[str] = mapped_column(String(500), default="", server_default="")  # the same in words
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")

    course: Mapped[Course] = relationship(back_populates="sections")
    cohort: Mapped[Cohort | None] = relationship(foreign_keys=[cohort_id])


class Enrollment(UUIDPk, Timestamps, Base):
    __tablename__ = "enrollments"
    __table_args__ = (
        CheckConstraint("status in ('active','dropped')", name="enrollment_status"),
        UniqueConstraint("section_id", "student_id"),
        Index("ix_enrollments_student_status", "student_id", "status"),
    )
    section_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("sections.id", ondelete="CASCADE"), index=True)
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    status: Mapped[str] = mapped_column(String(20), default="active", server_default="active")  # active | dropped
    source: Mapped[str] = mapped_column(String(20), default="staff", server_default="staff")  # staff | self | csv | sis
    enrolled_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))

    section: Mapped[Section] = relationship()


class CourseModule(UUIDPk, Timestamps, Base):
    __tablename__ = "course_modules"
    course_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(200))
    position: Mapped[int] = mapped_column(Integer, default=0)
    lessons: Mapped[list[CourseLesson]] = relationship(
        back_populates="module", order_by="CourseLesson.position", cascade="all, delete-orphan"
    )
