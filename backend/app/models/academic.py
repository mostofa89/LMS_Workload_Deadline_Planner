"""F04 academic hierarchy, enrollments and module progress."""

from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import (
    JSON,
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
    institution_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("institutions.id"), index=True)
    code: Mapped[str] = mapped_column(String(20))
    name: Mapped[str] = mapped_column(String(200))


class Program(UUIDPk, Timestamps, Base):
    __tablename__ = "programs"
    __table_args__ = (
        ForeignKeyConstraint(
            ["institution_id", "department_id"], ["departments.institution_id", "departments.id"]
        ),
        UniqueConstraint("institution_id", "id"),
        UniqueConstraint("department_id", "code"),
    )
    institution_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("institutions.id"), index=True)
    department_id: Mapped[uuid.UUID] = mapped_column(index=True)
    code: Mapped[str] = mapped_column(String(20))
    name: Mapped[str] = mapped_column(String(200))


class Cohort(UUIDPk, Timestamps, Base):
    __tablename__ = "cohorts"
    __table_args__ = (
        ForeignKeyConstraint(["institution_id", "program_id"], ["programs.institution_id", "programs.id"]),
        UniqueConstraint("institution_id", "id"),
        UniqueConstraint("program_id", "code"),
    )
    institution_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("institutions.id"), index=True)
    program_id: Mapped[uuid.UUID] = mapped_column(index=True)
    code: Mapped[str] = mapped_column(String(30))
    name: Mapped[str] = mapped_column(String(200))


class Term(UUIDPk, Timestamps, Base):
    __tablename__ = "terms"
    __table_args__ = (
        CheckConstraint("status in ('active','archived')"),
        CheckConstraint("end_date > start_date"),
        UniqueConstraint("institution_id", "id"),
        UniqueConstraint("institution_id", "code"),
    )
    institution_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("institutions.id"), index=True)
    code: Mapped[str] = mapped_column(String(20))
    name: Mapped[str] = mapped_column(String(100))
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(20), default="active")  # active | archived
    # Registrar publishes the exam timetable; before that, exam sessions are
    # visible to staff only.
    timetable_published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    timetable_published_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))


class Holiday(UUIDPk, Timestamps, Base):
    __tablename__ = "holidays"
    __table_args__ = (UniqueConstraint("institution_id", "day"),)
    institution_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("institutions.id"), index=True)
    day: Mapped[date] = mapped_column(Date)
    name: Mapped[str] = mapped_column(String(100))


class Course(UUIDPk, Timestamps, Base):
    __tablename__ = "courses"
    __table_args__ = (
        CheckConstraint("status in ('active','archived')"),
        CheckConstraint("credits BETWEEN 0 AND 30"),
        ForeignKeyConstraint(["institution_id", "term_id"], ["terms.institution_id", "terms.id"]),
        ForeignKeyConstraint(
            ["institution_id", "department_id"], ["departments.institution_id", "departments.id"]
        ),
        UniqueConstraint("institution_id", "id"),
        UniqueConstraint("term_id", "code"),
    )
    institution_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("institutions.id"), index=True)
    department_id: Mapped[uuid.UUID] = mapped_column(index=True)
    term_id: Mapped[uuid.UUID] = mapped_column(index=True)
    code: Mapped[str] = mapped_column(String(20))
    title: Mapped[str] = mapped_column(String(200))
    credits: Mapped[float] = mapped_column(Numeric(4, 1), default=3)
    status: Mapped[str] = mapped_column(String(20), default="active")  # active | archived
    # Presentation fields used by the web UI (course cards, charts, calendar colour).
    color: Mapped[str] = mapped_column(String(9), default="#6366f1", server_default="#6366f1")
    icon: Mapped[str] = mapped_column(String(40), default="BookOpen", server_default="BookOpen")
    description: Mapped[str] = mapped_column(Text, default="", server_default="")
    objectives: Mapped[list[str]] = mapped_column(JSON, default=list, server_default="[]")

    sections: Mapped[list[Section]] = relationship(back_populates="course")
    term: Mapped[Term] = relationship(foreign_keys=[term_id])
    department: Mapped[Department] = relationship(foreign_keys=[department_id])


class Section(UUIDPk, Timestamps, Base):
    __tablename__ = "sections"
    __table_args__ = (
        UniqueConstraint("course_id", "code"),
        ForeignKeyConstraint(["institution_id", "course_id"], ["courses.institution_id", "courses.id"]),
        ForeignKeyConstraint(["institution_id", "cohort_id"], ["cohorts.institution_id", "cohorts.id"]),
    )
    institution_id: Mapped[uuid.UUID] = mapped_column(index=True)
    course_id: Mapped[uuid.UUID] = mapped_column(index=True)
    cohort_id: Mapped[uuid.UUID | None] = mapped_column(index=True)
    code: Mapped[str] = mapped_column(String(20))
    # Weekly meetings in the institution's time zone:
    # [{"weekday": 0-6 (Mon=0), "start": "09:00", "end": "10:30", "room": "..."}]
    schedule: Mapped[list[dict[str, str | int]]] = mapped_column(JSON, default=list)

    course: Mapped[Course] = relationship(back_populates="sections")
    cohort: Mapped[Cohort | None] = relationship(foreign_keys=[cohort_id])


class Enrollment(UUIDPk, Timestamps, Base):
    __tablename__ = "enrollments"
    __table_args__ = (
        CheckConstraint("status in ('active','dropped')"),
        UniqueConstraint("section_id", "student_id"),
        Index("ix_enrollments_student_status", "student_id", "status"),
    )
    section_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("sections.id"), index=True)
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    status: Mapped[str] = mapped_column(String(20), default="active")  # active | dropped
    source: Mapped[str] = mapped_column(String(20), default="staff")  # staff | csv | sis

    section: Mapped[Section] = relationship()


class CourseModule(UUIDPk, Timestamps, Base):
    __tablename__ = "course_modules"
    course_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(200))
    position: Mapped[int] = mapped_column(Integer, default=0)
    lessons: Mapped[list[CourseLesson]] = relationship(
        back_populates="module", order_by="CourseLesson.position", cascade="all, delete-orphan"
    )
