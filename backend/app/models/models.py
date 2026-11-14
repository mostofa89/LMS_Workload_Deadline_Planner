"""MODELS - every SQLAlchemy model (the M in MVC). One section per domain.

Sections are ordered by feature: SHARED first, then F1 … F25, then the extra features (F26–F31, ML).
"""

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
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base, Timestamps, UUIDPk

# ==================================================================================================
# SHARED — used by several features (routers, helpers, settings and base classes)
# ==================================================================================================


class JobRun(UUIDPk, Base):
    """(job_name, run_key) is unique: a job for a given period runs once even
    if the scheduler fires twice or a worker retries after a crash."""

    __tablename__ = "job_runs"
    __table_args__ = (UniqueConstraint("job_name", "run_key"),)
    job_name: Mapped[str] = mapped_column(String(60))
    run_key: Mapped[str] = mapped_column(String(80))
    status: Mapped[str] = mapped_column(String(12), default="running")  # running|succeeded|failed
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    detail: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    error: Mapped[str | None] = mapped_column(String(300))


class GuardianLink(UUIDPk, Timestamps, Base):
    """Guardian access requires: student consent (configurable), staff
    verification, and status=active. Read-only and field-limited."""

    __tablename__ = "guardian_links"
    __table_args__ = (UniqueConstraint("guardian_id", "student_id"),)
    guardian_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    status: Mapped[str] = mapped_column(String(20), default="pending")  # pending|active|revoked
    student_consented_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    verified_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    permitted_fields: Mapped[list[str]] = mapped_column(JSON, default=list)
    notify: Mapped[bool] = mapped_column(Boolean, default=False)
    # Set when the link came from a student-issued invite code (student consent is implied;
    # the link activates once the guardian's email address is confirmed).
    invite_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("guardian_invites.id", ondelete="SET NULL"))


# ==================================================================================================
# F1 / FR-01 — User Authentication
# ==================================================================================================


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
# Models: sessions, rotating refresh tokens, second factors, recovery codes,
# OTP challenges, password reset tokens, login throttling, SSO identities.
#
# Every secret-bearing column stores either an HMAC digest (tokens, codes) or
# Fernet ciphertext (TOTP secrets). Plaintext secrets are never persisted.


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
class AuthSession(UUIDPk, Timestamps, Base):
    """One login = one session = one refresh-token family."""

    __tablename__ = "auth_sessions"
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    auth_method: Mapped[str] = mapped_column(String(20), default="password")
    mfa_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    ip: Mapped[str | None] = mapped_column(String(64))
    user_agent: Mapped[str | None] = mapped_column(String(200))
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_reason: Mapped[str | None] = mapped_column(String(40))

    tokens: Mapped[list[RefreshToken]] = relationship(cascade="all, delete-orphan")


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
class RefreshToken(UUIDPk, Base):
    __tablename__ = "refresh_tokens"
    session_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("auth_sessions.id", ondelete="CASCADE"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    issued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    replaced_by_id: Mapped[uuid.UUID | None] = mapped_column()


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
class MfaFactor(UUIDPk, Timestamps, Base):
    __tablename__ = "mfa_factors"
    __table_args__ = (UniqueConstraint("user_id", "kind"),)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(10))  # totp | email | sms
    secret_encrypted: Mapped[str | None] = mapped_column(String(500))
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_used_step: Mapped[int | None] = mapped_column(Integer)  # TOTP replay protection


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
class RecoveryCode(UUIDPk, Base):
    __tablename__ = "recovery_codes"
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    code_hash: Mapped[str] = mapped_column(String(64))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
class OtpChallenge(UUIDPk, Timestamps, Base):
    __tablename__ = "otp_challenges"
    EXPIRY_MINUTES = 10

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    channel: Mapped[str] = mapped_column(String(10))  # email | sms
    code_hash: Mapped[str] = mapped_column(String(64))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
class PasswordResetToken(UUIDPk, Timestamps, Base):
    __tablename__ = "password_reset_tokens"
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
class EmailVerificationToken(UUIDPk, Timestamps, Base):
    """Single-use, hashed, expiring proof that the user controls `email`."""

    __tablename__ = "email_verification_tokens"
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    email: Mapped[str] = mapped_column(String(254))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # 6-digit code sent with the link (digest only). Five wrong tries end the code; the link still works.
    code_hash: Mapped[str | None] = mapped_column(String(64))
    code_attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
class LoginThrottle(Base):
    """Keyed by digest of normalized email and by client IP, so throttling
    applies identically to existing and non-existing accounts."""

    __tablename__ = "login_throttles"
    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    failures: Mapped[int] = mapped_column(Integer, default=0)
    last_failure_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    next_allowed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
class SsoIdentity(UUIDPk, Timestamps, Base):
    __tablename__ = "sso_identities"
    __table_args__ = (UniqueConstraint("provider", "subject"),)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    provider: Mapped[str] = mapped_column(String(30))
    subject: Mapped[str] = mapped_column(String(255))


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
class CourseLesson(UUIDPk, Timestamps, Base):
    __tablename__ = "course_lessons"
    __table_args__ = (CheckConstraint("kind IN ('video','pdf','reading','quiz')", name="lesson_kind"),)
    module_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("course_modules.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(10), default="reading")
    duration_minutes: Mapped[int] = mapped_column(Integer, default=10)
    position: Mapped[int] = mapped_column(Integer, default=0)
    module: Mapped[CourseModule] = relationship(back_populates="lessons")


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
class LessonProgress(Base):
    __tablename__ = "lesson_progress"
    lesson_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("course_lessons.id", ondelete="CASCADE"), primary_key=True)
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    completed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


# ==================================================================================================
# F2 / FR-02 — Role-Based Access Control
# ==================================================================================================


# Feature F2 / FR-02 — Role-Based Access Control (Owner: Member 1)
# Feature F3 / FR-03 — Profile and Notification Preferences (Owner: Member 1)
# Feature F31 / FR-31 — Self Sign-up (Owner: Member 1)
# Models: users, roles, capabilities, scoped role grants, preferences,
# advisor assignments and guardian links.


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
# Feature F3 / FR-03 — Profile and Notification Preferences (Owner: Member 1)
class User(UUIDPk, Timestamps, Base):
    __tablename__ = "users"
    institution_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("institutions.id"), index=True)
    email: Mapped[str] = mapped_column(String(254), unique=True)  # stored lower-cased
    full_name: Mapped[str] = mapped_column(String(200))
    password_hash: Mapped[str | None] = mapped_column(String(255))  # None => SSO-only
    status: Mapped[str] = mapped_column(String(20), default="active")  # active | disabled
    photo_url: Mapped[str | None] = mapped_column(String(500))
    phone: Mapped[str | None] = mapped_column(String(32))
    timezone: Mapped[str] = mapped_column(String(64), default="UTC")
    locale: Mapped[str] = mapped_column(String(16), default="en")
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    password_changed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    email_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Profile fields shown across the web UI (WorkloadHub user shape).
    department: Mapped[str] = mapped_column(String(120), default="", server_default="", index=True)
    avatar_initials: Mapped[str] = mapped_column(String(8), default="", server_default="")
    title: Mapped[str] = mapped_column(String(200), default="", server_default="")
    external_id: Mapped[str | None] = mapped_column(String(40))  # student / employee number
    last_active_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    @property
    def name(self) -> str:
        return self.full_name

    roles: Mapped[list[UserRole]] = relationship(
        back_populates="user", cascade="all, delete-orphan", foreign_keys="UserRole.user_id"
    )
    preferences: Mapped[UserPreferences | None] = relationship(
        back_populates="user", uselist=False, cascade="all, delete-orphan"
    )


# Feature F2 / FR-02 — Role-Based Access Control (Owner: Member 1)
class Role(UUIDPk, Timestamps, Base):
    __tablename__ = "roles"
    __table_args__ = (UniqueConstraint("institution_id", "key"),)
    institution_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("institutions.id"))
    key: Mapped[str] = mapped_column(String(60))
    name: Mapped[str] = mapped_column(String(100))
    description: Mapped[str] = mapped_column(String(500), default="")
    is_system: Mapped[bool] = mapped_column(Boolean, default=False)
    # Scope type this role is normally granted at (guides the admin UI).
    default_scope: Mapped[str] = mapped_column(String(20), default="institution")

    capabilities: Mapped[list[RoleCapability]] = relationship(cascade="all, delete-orphan", lazy="selectin")


# Feature F2 / FR-02 — Role-Based Access Control (Owner: Member 1)
# Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)
class PermissionOverride(Timestamps, Base):
    """Per-institution changes to a BUILT-IN role's capabilities, made by an administrator from the
    Roles & permissions page: {capability: true (added) | false (removed)}. Custom roles are edited
    directly instead. Applied whenever a principal is loaded, so changes take effect on the next request."""

    __tablename__ = "permission_overrides"
    institution_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("institutions.id", ondelete="CASCADE"), primary_key=True
    )
    role_key: Mapped[str] = mapped_column(String(60), primary_key=True)
    overrides: Mapped[dict[str, bool]] = mapped_column(JSON, default=dict)
    updated_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


# Feature F2 / FR-02 — Role-Based Access Control (Owner: Member 1)
class RoleCapability(Base):
    __tablename__ = "role_capabilities"
    role_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("roles.id", ondelete="CASCADE"), primary_key=True)
    capability: Mapped[str] = mapped_column(String(60), primary_key=True)


# Feature F2 / FR-02 — Role-Based Access Control (Owner: Member 1)
class UserRole(UUIDPk, Timestamps, Base):
    """A role granted to a user over a data scope.

    scope_type: institution | department | program | section | self
    granted_capabilities: optional allowlist that further limits the role's
    capabilities for this grant (used for Teaching Assistants).
    """

    __tablename__ = "user_roles"
    __table_args__ = (
        UniqueConstraint("user_id", "role_id", "scope_type", "scope_id"),
        Index("ix_user_roles_scope", "scope_type", "scope_id"),
    )
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    role_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("roles.id", ondelete="CASCADE"))
    scope_type: Mapped[str] = mapped_column(String(20))
    scope_id: Mapped[uuid.UUID | None] = mapped_column()
    granted_capabilities: Mapped[list[str] | None] = mapped_column(JSON)
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))

    user: Mapped[User] = relationship(back_populates="roles", foreign_keys=[user_id])
    role: Mapped[Role] = relationship(lazy="joined")


# ==================================================================================================
# F3 / FR-03 — Profile and Notification Preferences
# ==================================================================================================


# Feature F3 / FR-03 — Profile and Notification Preferences (Owner: Member 1)
# Feature F17 / FR-17 — Multi-Channel Reminders (Owner: Member 4)
# Feature F18 / FR-18 — Escalation Alerts (Owner: Member 4)
# Models: in-app notifications, channel deliveries (with provider IDs,
# status, retries and idempotency keys) and escalation alerts.


# Feature F17 / FR-17 — Multi-Channel Reminders (Owner: Member 4)
class Notification(UUIDPk, Timestamps, Base):
    __tablename__ = "notifications"
    __table_args__ = (Index("ix_notifications_user_created", "user_id", "created_at"),)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(40))
    title: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text)
    why: Mapped[str] = mapped_column(String(300))  # "Why you're seeing this"
    data: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Unique per logical event so jobs can re-run without duplicates.
    idempotency_key: Mapped[str | None] = mapped_column(String(160), unique=True)


# Feature F3 / FR-03 — Profile and Notification Preferences (Owner: Member 1)
# Feature F17 / FR-17 — Multi-Channel Reminders (Owner: Member 4)
class UserPreferences(Timestamps, Base):
    __tablename__ = "user_preferences"
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    channels: Mapped[dict[str, bool]] = mapped_column(
        JSON, default=lambda: {"in_app": True, "email": True, "sms": False, "push": False}
    )
    # Per-event opt-outs, e.g. {"reminder": true, "grade_posted": false}
    events: Mapped[dict[str, bool]] = mapped_column(JSON, default=dict)
    quiet_hours_start: Mapped[str | None] = mapped_column(String(5))  # "22:00" local
    quiet_hours_end: Mapped[str | None] = mapped_column(String(5))  # "07:00" local
    digest: Mapped[str] = mapped_column(String(10), default="none")  # none | daily | weekly
    available_hours_per_week: Mapped[float] = mapped_column(Float, default=20.0)
    daily_available_hours: Mapped[float] = mapped_column(Float, default=4.0)
    study_block_minutes: Mapped[int] = mapped_column(Integer, default=60)
    study_days: Mapped[list[int]] = mapped_column(JSON, default=lambda: [0, 1, 2, 3, 4, 5, 6])
    study_window_start: Mapped[str] = mapped_column(String(5), default="08:00")
    study_window_end: Mapped[str] = mapped_column(String(5), default="22:00")
    # What an assigned advisor may see: "aggregate" (levels/counts) or "detail".
    advisor_visibility: Mapped[str] = mapped_column(String(10), default="aggregate")
    leaderboard_opt_in: Mapped[bool] = mapped_column(Boolean, default=False)
    ai_opt_in: Mapped[bool] = mapped_column(Boolean, default=False)

    user: Mapped[User] = relationship(back_populates="preferences")


# ==================================================================================================
# F4 / FR-04 — Course and Section Management
# ==================================================================================================


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
# Models: institution structure, terms, courses, sections, enrollment,
# instructor and TA assignments.
#
# Tenancy (ADR-0001): single institution by default; `institution_id` is carried
# on top-level entities so multi-tenancy is not blocked later. Tenant isolation
# is NOT claimed.
class Institution(UUIDPk, Timestamps, Base):
    __tablename__ = "institutions"
    name: Mapped[str] = mapped_column(String(200))
    slug: Mapped[str] = mapped_column(String(60), unique=True)
    timezone: Mapped[str] = mapped_column(String(64), default="UTC")


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
class Department(UUIDPk, Timestamps, Base):
    __tablename__ = "departments"
    __table_args__ = (UniqueConstraint("institution_id", "code"),)
    institution_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("institutions.id"), index=True)
    code: Mapped[str] = mapped_column(String(20))
    name: Mapped[str] = mapped_column(String(200))


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
class Program(UUIDPk, Timestamps, Base):
    __tablename__ = "programs"
    __table_args__ = (UniqueConstraint("department_id", "code"),)
    institution_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("institutions.id"), index=True)
    department_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("departments.id"), index=True)
    code: Mapped[str] = mapped_column(String(20))
    name: Mapped[str] = mapped_column(String(200))


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
class Cohort(UUIDPk, Timestamps, Base):
    __tablename__ = "cohorts"
    __table_args__ = (UniqueConstraint("program_id", "code"),)
    institution_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("institutions.id"), index=True)
    program_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("programs.id"), index=True)
    code: Mapped[str] = mapped_column(String(30))
    name: Mapped[str] = mapped_column(String(200))


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
# Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)
class Term(UUIDPk, Timestamps, Base):
    __tablename__ = "terms"
    __table_args__ = (UniqueConstraint("institution_id", "code"),)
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


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
# Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)
class Holiday(UUIDPk, Timestamps, Base):
    __tablename__ = "holidays"
    __table_args__ = (UniqueConstraint("institution_id", "day"),)
    institution_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("institutions.id"), index=True)
    day: Mapped[date] = mapped_column(Date)
    name: Mapped[str] = mapped_column(String(100))


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
# Feature F15 / FR-15 — Cross-Course Workload Balancing (Owner: Member 3)
class Course(UUIDPk, Timestamps, Base):
    __tablename__ = "courses"
    __table_args__ = (UniqueConstraint("term_id", "code"),)
    institution_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("institutions.id"), index=True)
    department_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("departments.id"), index=True)
    term_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("terms.id"), index=True)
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
    term: Mapped[Term] = relationship()
    department: Mapped[Department] = relationship()


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
class Section(UUIDPk, Timestamps, Base):
    __tablename__ = "sections"
    __table_args__ = (UniqueConstraint("course_id", "code"),)
    course_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("courses.id"), index=True)
    cohort_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("cohorts.id"), index=True)
    code: Mapped[str] = mapped_column(String(20))
    # Weekly meetings in the institution's time zone:
    # [{"weekday": 0-6 (Mon=0), "start": "09:00", "end": "10:30", "room": "..."}]
    schedule: Mapped[list[dict[str, str | int]]] = mapped_column(JSON, default=list)

    course: Mapped[Course] = relationship(back_populates="sections")
    cohort: Mapped[Cohort | None] = relationship()


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
class Enrollment(UUIDPk, Timestamps, Base):
    __tablename__ = "enrollments"
    __table_args__ = (
        UniqueConstraint("section_id", "student_id"),
        Index("ix_enrollments_student_status", "student_id", "status"),
    )
    section_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("sections.id"), index=True)
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    status: Mapped[str] = mapped_column(String(20), default="active")  # active | dropped
    source: Mapped[str] = mapped_column(String(20), default="staff")  # staff | csv | sis

    section: Mapped[Section] = relationship()


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
class InstructorAssignment(UUIDPk, Timestamps, Base):
    """Who teaches a section. Source of truth for teaching staff; creating or
    removing one also creates/removes the matching section-scoped role grant
    in the same transaction, so authorization keeps one evaluation path."""

    __tablename__ = "instructor_assignments"
    __table_args__ = (UniqueConstraint("section_id", "instructor_id"),)
    section_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("sections.id", ondelete="CASCADE"), index=True)
    instructor_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    is_primary: Mapped[bool] = mapped_column(Boolean, default=True)
    assigned_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
class TAAssignment(UUIDPk, Timestamps, Base):
    """A teaching assistant on a section. `can_grade` narrows the TA grant:
    without it the TA may read submissions but not record grades."""

    __tablename__ = "ta_assignments"
    __table_args__ = (UniqueConstraint("section_id", "ta_id"),)
    section_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("sections.id", ondelete="CASCADE"), index=True)
    ta_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    can_grade: Mapped[bool] = mapped_column(Boolean, default=True)
    assigned_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))


# Course content (modules, lessons, per-student progress), attendance, discussion likes and
# direct messages. These back screens of the web UI that previously showed invented data.


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
class CourseModule(UUIDPk, Timestamps, Base):
    __tablename__ = "course_modules"
    course_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(200))
    position: Mapped[int] = mapped_column(Integer, default=0)
    lessons: Mapped[list[CourseLesson]] = relationship(
        back_populates="module", order_by="CourseLesson.position", cascade="all, delete-orphan"
    )


# ==================================================================================================
# F5 / FR-05 — Assessment and Deadline Creation
# ==================================================================================================


# Feature F5 / FR-05 — Assessment and Deadline Creation (Owner: Member 2)
# Feature F8 / FR-08 — Late Submission Policies (Owner: Member 2)
# Feature F9 / FR-09 — Project Milestones (Owner: Member 2)
# Feature F10 / FR-10 — Task Effort Estimation (Owner: Member 3)
# Models: assessments, late policies, milestones, submissions, per-student
# due-date overrides (the mechanism that makes an approved extension shift the
# late-penalty calculation).


# Feature F5 / FR-05 — Assessment and Deadline Creation (Owner: Member 2)
# Feature F8 / FR-08 — Late Submission Policies (Owner: Member 2)
class LatePolicy(UUIDPk, Timestamps, Base):
    """mode:
    - no_late: submissions after the effective due date are refused.
    - grace_only: accepted without penalty within grace; refused after.
    - per_day: grace, then `percent_per_day` per started 24h, capped at
      `max_deduction_percent`; refused after `hard_cutoff_hours` (if set).
    """

    __tablename__ = "late_policies"
    __table_args__ = (
        CheckConstraint("percent_per_day >= 0 AND percent_per_day <= 100", name="pct_range"),
        CheckConstraint("max_deduction_percent >= 0 AND max_deduction_percent <= 100", name="cap"),
    )
    institution_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("institutions.id"))
    course_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("courses.id"), index=True)
    name: Mapped[str] = mapped_column(String(100), default="Course default")
    mode: Mapped[str] = mapped_column(String(20), default="per_day")
    grace_minutes: Mapped[int] = mapped_column(Integer, default=0)
    percent_per_day: Mapped[float] = mapped_column(Float, default=10.0)
    max_deduction_percent: Mapped[float] = mapped_column(Float, default=50.0)
    hard_cutoff_hours: Mapped[int | None] = mapped_column(Integer)


# Feature F5 / FR-05 — Assessment and Deadline Creation (Owner: Member 2)
# Feature F6 / FR-06 — Unified Deadline Calendar (Owner: Member 2)
# Feature F11 / FR-11 — Personal Workload Dashboard (Owner: Member 3)
# Feature F12 / FR-12 — Weekly Workload Heatmap (Owner: Member 3)
# Feature F13 / FR-13 — Deadline Clash and Overload Detection (Owner: Member 3)
# Feature F15 / FR-15 — Cross-Course Workload Balancing (Owner: Member 3)
class Assessment(UUIDPk, Timestamps, Base):
    __tablename__ = "assessments"
    __table_args__ = (
        Index("ix_assessments_section_due", "section_id", "due_at"),
        Index("ix_assessments_state_due", "state", "due_at"),
        CheckConstraint("weight >= 0 AND weight <= 100", name="weight_range"),
        CheckConstraint("difficulty IS NULL OR (difficulty BETWEEN 1 AND 5)", name="difficulty"),
        CheckConstraint("estimated_effort_hours >= 0", name="effort_nonneg"),
    )
    institution_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("institutions.id"))
    section_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("sections.id"))
    kind: Mapped[str] = mapped_column(String(20))
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    release_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    weight: Mapped[float] = mapped_column(Numeric(5, 2), default=0)
    max_marks: Mapped[float] = mapped_column(Float, default=100)
    submission_type: Mapped[str] = mapped_column(String(20), default="file")  # file|text|in_person|none
    estimated_effort_hours: Mapped[float] = mapped_column(Float, default=0)
    difficulty: Mapped[int | None] = mapped_column(Integer)
    audience: Mapped[str] = mapped_column(String(40), default="section")  # section | group
    state: Mapped[str] = mapped_column(String(20), default="draft")
    publish_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    canceled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    late_policy_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("late_policies.id"))
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    version: Mapped[int] = mapped_column(Integer, default=1)  # optimistic concurrency

    late_policy: Mapped[LatePolicy | None] = relationship(lazy="joined")
    milestones: Mapped[list[Milestone]] = relationship(cascade="all, delete-orphan", order_by="Milestone.position")


# ==================================================================================================
# F6 / FR-06 — Unified Deadline Calendar
# ==================================================================================================


# Feature F6 / FR-06 — Unified Deadline Calendar (Owner: Member 2)
# Feature F9 / FR-09 — Project Milestones (Owner: Member 2)
class Milestone(UUIDPk, Timestamps, Base):
    __tablename__ = "milestones"
    assessment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("assessments.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(200))
    deliverable: Mapped[str] = mapped_column(String(300), default="")
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    weight: Mapped[float] = mapped_column(Float, default=0)
    progress: Mapped[int] = mapped_column(Integer, default=0)
    position: Mapped[int] = mapped_column(Integer, default=0)


# Feature F6 / FR-06 — Unified Deadline Calendar (Owner: Member 2)
# Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)
class DueDateOverride(UUIDPk, Timestamps, Base):
    """Student-only deadline adjustment (from an approved extension or a
    staff accommodation). Effective due = override.due_at if present."""

    __tablename__ = "due_date_overrides"
    __table_args__ = (UniqueConstraint("assessment_id", "student_id"),)
    assessment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("assessments.id", ondelete="CASCADE"))
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    source: Mapped[str] = mapped_column(String(20), default="extension")
    extension_id: Mapped[uuid.UUID | None] = mapped_column()
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))


# ==================================================================================================
# F7 / FR-07 — Deadline Extension Workflow
# ==================================================================================================


# Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)
# Models: extension requests and their full decision history.


# Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)
class ExtensionRequest(UUIDPk, Timestamps, Base):
    __tablename__ = "extension_requests"
    __table_args__ = (
        Index("ix_ext_student", "student_id", "status"),
        Index("ix_ext_assessment", "assessment_id", "status"),
    )
    assessment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("assessments.id", ondelete="CASCADE"))
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    reason: Mapped[str] = mapped_column(Text)
    original_due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    requested_due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    counter_due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    approved_due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(24), default="requested")
    requires_coordinator: Mapped[bool] = mapped_column(Boolean, default=False)
    notify_advisor: Mapped[bool] = mapped_column(Boolean, default=False)
    file_ids: Mapped[list[str]] = mapped_column(JSON, default=list)
    disputed: Mapped[bool] = mapped_column(Boolean, default=False)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    events: Mapped[list[ExtensionEvent]] = relationship(
        cascade="all, delete-orphan", order_by="ExtensionEvent.at", lazy="selectin"
    )


# Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)
class ExtensionEvent(UUIDPk, Base):
    __tablename__ = "extension_events"
    request_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("extension_requests.id", ondelete="CASCADE"), index=True)
    actor_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    actor_role: Mapped[str] = mapped_column(String(30))
    action: Mapped[str] = mapped_column(String(30))
    comment: Mapped[str] = mapped_column(Text, default="")
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


# ==================================================================================================
# F8 / FR-08 — Late Submission Policies
# ==================================================================================================


# Feature F8 / FR-08 — Late Submission Policies (Owner: Member 2)
# Feature F11 / FR-11 — Personal Workload Dashboard (Owner: Member 3)
# Feature F21 / FR-21 — Submission and Progress Analytics (Owner: Member 4)
class Submission(UUIDPk, Timestamps, Base):
    __tablename__ = "submissions"
    __table_args__ = (
        UniqueConstraint("assessment_id", "student_id"),
        Index("ix_submissions_student", "student_id"),
    )
    assessment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("assessments.id", ondelete="CASCADE"))
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    submitted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    body: Mapped[str] = mapped_column(Text, default="")
    file_id: Mapped[uuid.UUID | None] = mapped_column()
    effective_due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    is_late: Mapped[bool] = mapped_column(Boolean, default=False)
    late_days: Mapped[int] = mapped_column(Integer, default=0)
    penalty_percent: Mapped[float] = mapped_column(Float, default=0)
    waived: Mapped[bool] = mapped_column(Boolean, default=False)
    waiver_reason: Mapped[str | None] = mapped_column(String(500))
    waived_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))

    grade: Mapped[Grade | None] = relationship(
        back_populates="submission", uselist=False, lazy="joined", cascade="all, delete-orphan"
    )

    # Read-through conveniences so callers need not know grades are a separate table.
    @property
    def raw_score(self) -> float | None:
        return self.grade.raw_score if self.grade else None

    @property
    def adjusted_score(self) -> float | None:
        return self.grade.adjusted_score if self.grade else None

    @property
    def graded_at(self) -> datetime | None:
        return self.grade.graded_at if self.grade else None


# Feature F8 / FR-08 — Late Submission Policies (Owner: Member 2)
# Feature F21 / FR-21 — Submission and Progress Analytics (Owner: Member 4)
class Grade(UUIDPk, Timestamps, Base):
    """One grade per submission (unique). adjusted = raw minus the late penalty
    unless waived. Recorded by an instructor or a TA with grading rights."""

    __tablename__ = "grades"
    __table_args__ = (CheckConstraint("raw_score >= 0", name="nonneg"),)
    submission_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("submissions.id", ondelete="CASCADE"), unique=True)
    raw_score: Mapped[float] = mapped_column(Float)
    adjusted_score: Mapped[float] = mapped_column(Float)
    feedback: Mapped[str] = mapped_column(Text, default="")
    graded_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    graded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    version: Mapped[int] = mapped_column(Integer, default=1)

    submission: Mapped[Submission] = relationship(back_populates="grade")


# ==================================================================================================
# F9 / FR-09 — Project Milestones
# ==================================================================================================


# Feature F9 / FR-09 — Project Milestones (Owner: Member 2)
class MilestoneDependency(Base):
    __tablename__ = "milestone_dependencies"
    milestone_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("milestones.id", ondelete="CASCADE"), primary_key=True)
    depends_on_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("milestones.id", ondelete="CASCADE"), primary_key=True)


# ==================================================================================================
# F10 / FR-10 — Task Effort Estimation
# ==================================================================================================


# Feature F10 / FR-10 — Task Effort Estimation (Owner: Member 3)
# Feature F11 / FR-11 — Personal Workload Dashboard (Owner: Member 3)
# Feature F12 / FR-12 — Weekly Workload Heatmap (Owner: Member 3)
# Feature F13 / FR-13 — Deadline Clash and Overload Detection (Owner: Member 3)
# Feature F15 / FR-15 — Cross-Course Workload Balancing (Owner: Member 3)
# Workload models: effort estimates, actual effort logs, deadline-change
# requests and clash records.


# Feature F15 / FR-15 — Cross-Course Workload Balancing (Owner: Member 3)
class DeadlineChangeRequest(UUIDPk, Timestamps, Base):
    """Tracked deadline-swap requests (cross-course balancing)."""

    __tablename__ = "deadline_change_requests"
    assessment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("assessments.id", ondelete="CASCADE"))
    requested_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    proposed_due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    reason: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(12), default="open")  # open|accepted|declined
    decided_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    decision_comment: Mapped[str | None] = mapped_column(Text)


# Feature F10 / FR-10 — Task Effort Estimation (Owner: Member 3)
# Feature F12 / FR-12 — Weekly Workload Heatmap (Owner: Member 3)
class WorkloadEstimate(UUIDPk, Timestamps, Base):
    """History of effort estimates for an assessment. `assessments.
    estimated_effort_hours` holds the current instructor value used by the
    workload engine; this table records every instructor change plus
    ML/rule predictions shown beside it (never applied automatically)."""

    __tablename__ = "workload_estimates"
    __table_args__ = (
        CheckConstraint("hours >= 0", name="nonneg"),
        Index("ix_workload_estimates_assessment", "assessment_id", "created_at"),
    )
    assessment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("assessments.id", ondelete="CASCADE"))
    source: Mapped[str] = mapped_column(String(12))  # instructor | ml | rule
    hours: Mapped[float] = mapped_column(Float)
    model_version_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("model_versions.id", ondelete="SET NULL"))
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))


# Feature F10 / FR-10 — Task Effort Estimation (Owner: Member 3)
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


# Feature F10 / FR-10 — Task Effort Estimation (Owner: Member 3)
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


# ==================================================================================================
# F11 / FR-11 — Personal Workload Dashboard
# ==================================================================================================


class AIUsageLog(UUIDPk, Base):
    """Metadata only. Prompt and response content are not retained."""

    __tablename__ = "ai_usage_logs"
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    feature: Mapped[str] = mapped_column(String(40))
    provider: Mapped[str] = mapped_column(String(30))
    used_fallback: Mapped[bool] = mapped_column(Boolean)
    fallback_reason: Mapped[str | None] = mapped_column(String(60))
    fields_sent: Mapped[str] = mapped_column(String(300), default="")
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


# Feature F11 / FR-11 — Personal Workload Dashboard (Owner: Member 3)
# Feature F16 / FR-16 — Time Tracking per Task (Owner: Member 3)
class TimeEntry(UUIDPk, Timestamps, Base):
    __tablename__ = "time_entries"
    __table_args__ = (
        Index("ix_time_entries_student_started", "student_id", "started_at"),
        # At most one running/paused timer per student, enforced by the DB.
        Index(
            "uq_time_entries_one_active",
            "student_id",
            unique=True,
            postgresql_where=text("state IN ('running','paused')"),
        ),
        CheckConstraint("accumulated_seconds >= 0", name="nonneg"),
    )
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    assessment_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("assessments.id", ondelete="SET NULL"))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_resumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    accumulated_seconds: Mapped[int] = mapped_column(Integer, default=0)
    state: Mapped[str] = mapped_column(String(10), default="running")  # running|paused|stopped
    source: Mapped[str] = mapped_column(String(10), default="timer")  # timer | manual
    note: Mapped[str] = mapped_column(String(300), default="")


class AttendanceRecord(UUIDPk, Base):
    __tablename__ = "attendance_records"
    __table_args__ = (
        UniqueConstraint("section_id", "student_id", "session_date"),
        CheckConstraint("status IN ('present','late','absent','excused')", name="attendance_status"),
    )
    section_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("sections.id", ondelete="CASCADE"), index=True)
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    session_date: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(10), default="present")
    recorded_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


# ==================================================================================================
# F13 / FR-13 — Deadline Clash and Overload Detection
# ==================================================================================================


# Feature F13 / FR-13 — Deadline Clash and Overload Detection (Owner: Member 3)
class ClashRecord(UUIDPk, Base):
    """Output of the scheduled term-wide clash pass (idempotent per run_key)."""

    __tablename__ = "clash_records"
    __table_args__ = (Index("ix_clash_run", "run_key"),)
    institution_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("institutions.id"))
    run_key: Mapped[str] = mapped_column(String(40))
    assessment_a_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("assessments.id", ondelete="CASCADE"))
    assessment_b_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("assessments.id", ondelete="CASCADE"))
    affected_students: Mapped[int] = mapped_column(Integer)
    detected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    note: Mapped[str] = mapped_column(Text, default="")


# ==================================================================================================
# F14 / FR-14 — Smart Study Planner
# ==================================================================================================


# Feature F14 / FR-14 — Smart Study Planner (Owner: Member 3)
# Feature F16 / FR-16 — Time Tracking per Task (Owner: Member 3)
# Planner models: study plans, their study blocks, and time entries.


# Feature F14 / FR-14 — Smart Study Planner (Owner: Member 3)
class StudyPlan(UUIDPk, Timestamps, Base):
    """One generation run of the smart planner for a student. The newest plan
    is `active`; earlier ones are kept as `superseded` for history."""

    __tablename__ = "study_plans"
    __table_args__ = (Index("ix_study_plans_student_created", "student_id", "created_at"),)
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    status: Mapped[str] = mapped_column(String(12), default="active")  # active | superseded
    horizon_start: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    horizon_end: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    blocks_created: Mapped[int] = mapped_column(Integer, default=0)
    blocks_kept: Mapped[int] = mapped_column(Integer, default=0)
    unscheduled: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    notes: Mapped[list[str]] = mapped_column(JSON, default=list)


# Feature F14 / FR-14 — Smart Study Planner (Owner: Member 3)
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
    # A block the student moved/accepted is kept on regeneration.
    locked: Mapped[bool] = mapped_column(Boolean, default=False)


# ==================================================================================================
# F17 / FR-17 — Multi-Channel Reminders
# ==================================================================================================


# Feature F17 / FR-17 — Multi-Channel Reminders (Owner: Member 4)
class NotificationDelivery(UUIDPk, Timestamps, Base):
    """status: queued | deferred | sent | delivered | failed | simulated | skipped"""

    __tablename__ = "notification_deliveries"
    __table_args__ = (Index("ix_deliveries_status_next", "status", "next_attempt_at"),)
    notification_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("notifications.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    channel: Mapped[str] = mapped_column(String(10))  # email | sms | push
    provider: Mapped[str] = mapped_column(String(30))
    simulated: Mapped[bool] = mapped_column(Boolean, default=False)
    to_address: Mapped[str] = mapped_column(String(254))
    subject: Mapped[str] = mapped_column(String(200), default="")
    # Body is kept only for simulated deliveries in non-production so the dev
    # outbox can display it; real-provider bodies are not retained.
    body: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(12), default="queued")
    provider_message_id: Mapped[str | None] = mapped_column(String(200))
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(String(300))
    idempotency_key: Mapped[str] = mapped_column(String(160), unique=True)


# ==================================================================================================
# F18 / FR-18 — Escalation Alerts
# ==================================================================================================


# Feature F18 / FR-18 — Escalation Alerts (Owner: Member 4)
class EscalationAlert(UUIDPk, Timestamps, Base):
    """A rule-based alert about a student. Supports human review only."""

    __tablename__ = "escalation_alerts"
    __table_args__ = (Index("ix_alerts_student", "student_id", "created_at"),)
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    rule_key: Mapped[str] = mapped_column(String(40))  # missed | repeated_missed | at_risk
    level: Mapped[str] = mapped_column(String(12))
    reasons: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    recipient_ids: Mapped[list[str]] = mapped_column(JSON, default=list)
    run_key: Mapped[str] = mapped_column(String(160), unique=True)
    status: Mapped[str] = mapped_column(String(12), default="open")  # open | acknowledged


# ==================================================================================================
# F19 / FR-19 — Group Project Task Board
# ==================================================================================================


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
# Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)
# Models: group Kanban boards, announcements, assignment discussions.


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
class Board(UUIDPk, Timestamps, Base):
    __tablename__ = "boards"
    section_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("sections.id"), index=True)
    assessment_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("assessments.id"))
    name: Mapped[str] = mapped_column(String(120))
    created_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    role_requirements: Mapped[list[str]] = mapped_column(JSON, default=list, server_default="[]")
    columns: Mapped[list[BoardColumn]] = relationship(
        cascade="all, delete-orphan", order_by="BoardColumn.position", lazy="selectin"
    )


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
class BoardMember(Base):
    __tablename__ = "board_members"
    board_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("boards.id", ondelete="CASCADE"), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    role: Mapped[str] = mapped_column(String(60), default="Member", server_default="Member")


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
class BoardColumn(UUIDPk, Base):
    __tablename__ = "board_columns"
    board_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("boards.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(60))
    position: Mapped[int] = mapped_column(Integer)


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
class Card(UUIDPk, Timestamps, Base):
    __tablename__ = "cards"
    __table_args__ = (Index("ix_cards_column_pos", "column_id", "position"),)
    board_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("boards.id", ondelete="CASCADE"), index=True)
    column_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("board_columns.id", ondelete="CASCADE"))
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    effort_hours: Mapped[float] = mapped_column(Float, default=0)
    priority: Mapped[str] = mapped_column(String(10), default="medium", server_default="medium")
    labels: Mapped[list[str]] = mapped_column(JSON, default=list)
    assignee_ids: Mapped[list[str]] = mapped_column(JSON, default=list)
    checklist: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    file_ids: Mapped[list[str]] = mapped_column(JSON, default=list)
    position: Mapped[int] = mapped_column(Integer, default=0)


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
class CardComment(UUIDPk, Timestamps, Base):
    __tablename__ = "card_comments"
    card_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("cards.id", ondelete="CASCADE"), index=True)
    author_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    body: Mapped[str] = mapped_column(Text)


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
class CardActivity(UUIDPk, Base):
    __tablename__ = "card_activity"
    card_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("cards.id", ondelete="CASCADE"), index=True)
    actor_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    action: Mapped[str] = mapped_column(String(40))
    detail: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


# ==================================================================================================
# F20 / FR-20 — Announcements and Discussion Threads
# ==================================================================================================


# Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)
class Announcement(UUIDPk, Timestamps, Base):
    __tablename__ = "announcements"
    __table_args__ = (Index("ix_announcements_scope", "scope_type", "scope_id"),)
    institution_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("institutions.id"))
    scope_type: Mapped[str] = mapped_column(String(10))  # course | section | program
    scope_id: Mapped[uuid.UUID] = mapped_column()
    title: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text)
    pinned: Mapped[bool] = mapped_column(Boolean, default=False)
    publish_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    author_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))


# Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)
class DiscussionThread(UUIDPk, Timestamps, Base):
    __tablename__ = "discussion_threads"
    assessment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("assessments.id", ondelete="CASCADE"), index=True)
    author_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    title: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text)
    accepted_post_id: Mapped[uuid.UUID | None] = mapped_column()
    hidden: Mapped[bool] = mapped_column(Boolean, default=False)
    tags: Mapped[list[str]] = mapped_column(JSON, default=list, server_default="[]")
    view_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    pinned: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")


# Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)
class DiscussionPost(UUIDPk, Timestamps, Base):
    __tablename__ = "discussion_posts"
    thread_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("discussion_threads.id", ondelete="CASCADE"), index=True)
    parent_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("discussion_posts.id"))
    author_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    body: Mapped[str] = mapped_column(Text)
    mention_ids: Mapped[list[str]] = mapped_column(JSON, default=list)
    file_ids: Mapped[list[str]] = mapped_column(JSON, default=list)
    hidden: Mapped[bool] = mapped_column(Boolean, default=False)
    hidden_reason: Mapped[str | None] = mapped_column(String(300))
    hidden_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))


class DiscussionLike(UUIDPk, Base):
    __tablename__ = "discussion_likes"
    __table_args__ = (
        Index("uq_like_thread", "user_id", "thread_id", unique=True, postgresql_where=text("thread_id IS NOT NULL")),
        Index("uq_like_post", "user_id", "post_id", unique=True, postgresql_where=text("post_id IS NOT NULL")),
        CheckConstraint("(thread_id IS NULL) <> (post_id IS NULL)", name="like_target"),
    )
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    thread_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("discussion_threads.id", ondelete="CASCADE"), index=True
    )
    post_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("discussion_posts.id", ondelete="CASCADE"), index=True)


class Conversation(UUIDPk, Timestamps, Base):
    __tablename__ = "conversations"
    institution_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("institutions.id", ondelete="CASCADE"), index=True)
    subject: Mapped[str] = mapped_column(String(200), default="", server_default="")
    board_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("boards.id", ondelete="CASCADE"), index=True)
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
    sent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)


# ==================================================================================================
# F21 / FR-21 — Submission and Progress Analytics
# ==================================================================================================


# Feature F21 / FR-21 — Submission and Progress Analytics (Owner: Member 4)
# Feature F22 / FR-22 — At-Risk Student Early Warning (Owner: Member 4)
# Feature F23 / FR-23 — Report Export (Owner: Member 4)
# Models: report export records (audited) and scheduled report deliveries.


# ==================================================================================================
# F22 / FR-22 — At-Risk Student Early Warning
# ==================================================================================================


# Feature F22 / FR-22 — At-Risk Student Early Warning (Owner: Member 4)
# Feature F29 / FR-29 — Advising and Interventions [extra feature, no owner in the team table]
class AdvisorIntervention(UUIDPk, Timestamps, Base):
    __tablename__ = "advisor_interventions"
    __table_args__ = (Index("ix_interventions_student_created", "student_id", "created_at"),)
    advisor_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(12))
    summary: Mapped[str] = mapped_column(String(300))
    notes: Mapped[str] = mapped_column(Text, default="")
    outcome: Mapped[str] = mapped_column(String(12), default="pending")
    follow_up_on: Mapped[date | None] = mapped_column(Date)
    # The risk level shown to the advisor when they acted (for later review).
    risk_level_at_time: Mapped[str | None] = mapped_column(String(10))


# Feature F22 / FR-22 — At-Risk Student Early Warning (Owner: Member 4)
# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
class MLPrediction(UUIDPk, Timestamps, Base):
    """Every served prediction, with the inputs and explanation used."""

    __tablename__ = "ml_predictions"
    __table_args__ = (Index("ix_ml_predictions_task_subject", "task", "subject_id", "created_at"),)
    task: Mapped[str] = mapped_column(String(30))
    model_version_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("model_versions.id", ondelete="SET NULL"))
    method: Mapped[str] = mapped_column(String(14))  # ml | rule_fallback
    subject_type: Mapped[str] = mapped_column(String(20))  # student | assessment | section | course
    subject_id: Mapped[uuid.UUID] = mapped_column()
    features: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    output: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    explanation: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    requested_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


# Feature F22 / FR-22 — At-Risk Student Early Warning (Owner: Member 4)
class StudentRiskScore(UUIDPk, Timestamps, Base):
    __tablename__ = "student_risk_scores"
    __table_args__ = (Index("ix_student_risk_scores_student_computed", "student_id", "computed_at"),)
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    institution_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("institutions.id"))
    level: Mapped[str] = mapped_column(String(8))  # low | medium | high
    probability_high: Mapped[float | None] = mapped_column(Float)
    method: Mapped[str] = mapped_column(String(14))
    model_version_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("model_versions.id", ondelete="SET NULL"))
    prediction_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("ml_predictions.id", ondelete="SET NULL"))
    reasons: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    computed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


# ==================================================================================================
# F23 / FR-23 — Report Export
# ==================================================================================================


# Feature F23 / FR-23 — Report Export (Owner: Member 4)
class ReportExport(UUIDPk, Timestamps, Base):
    __tablename__ = "report_exports"
    requested_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    kind: Mapped[str] = mapped_column(String(30))
    file_format: Mapped[str] = mapped_column(String(5))  # xlsx | pdf
    filters: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(12), default="queued")  # queued|ready|failed
    row_count: Mapped[int | None] = mapped_column(Integer)
    storage_key: Mapped[str | None] = mapped_column(String(300))
    error: Mapped[str | None] = mapped_column(String(300))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


# Feature F23 / FR-23 — Report Export (Owner: Member 4)
class ReportSchedule(UUIDPk, Timestamps, Base):
    __tablename__ = "report_schedules"
    owner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    kind: Mapped[str] = mapped_column(String(30))
    file_format: Mapped[str] = mapped_column(String(5))
    filters: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    frequency: Mapped[str] = mapped_column(String(10))  # daily | weekly
    last_run_key: Mapped[str | None] = mapped_column(String(40))
    active: Mapped[bool] = mapped_column(default=True)


# ==================================================================================================
# F24 / FR-24 — Calendar Synchronization
# ==================================================================================================


# Feature F24 / FR-24 — Calendar Synchronization [extra feature, no owner in the team table]
# Models: stored files, calendar connections and sync records, AI usage log.
class StoredFile(UUIDPk, Timestamps, Base):
    __tablename__ = "stored_files"
    owner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    purpose: Mapped[str] = mapped_column(String(30))  # assessment|submission|extension|card|post
    original_name: Mapped[str] = mapped_column(String(255))
    content_type: Mapped[str] = mapped_column(String(100))
    size_bytes: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64))
    storage_key: Mapped[str] = mapped_column(String(300), unique=True)


# Feature F24 / FR-24 — Calendar Synchronization [extra feature, no owner in the team table]
class CalendarConnection(UUIDPk, Timestamps, Base):
    __tablename__ = "calendar_connections"
    __table_args__ = (UniqueConstraint("user_id", "provider"),)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    provider: Mapped[str] = mapped_column(String(20))  # google | microsoft (adapters)
    simulated: Mapped[bool] = mapped_column(Boolean, default=True)
    access_token_encrypted: Mapped[str | None] = mapped_column(String(2000))  # simulated adapter only
    # Live providers: only the long-lived refresh token is stored (encrypted); access tokens are
    # fetched per sync and never persisted.
    refresh_token_encrypted: Mapped[str | None] = mapped_column(Text)
    # The dedicated calendar this app created in the user's account (events only ever go there).
    external_calendar_id: Mapped[str | None] = mapped_column(String(300))
    status: Mapped[str] = mapped_column(String(12), default="active")  # active|revoked|error
    last_sync_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(String(300))


# Feature F24 / FR-24 — Calendar Synchronization [extra feature, no owner in the team table]
class CalendarSyncRecord(UUIDPk, Timestamps, Base):
    """One row per (connection, source item): prevents duplicate events."""

    __tablename__ = "calendar_sync_records"
    __table_args__ = (UniqueConstraint("connection_id", "source_type", "source_id"),)
    connection_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("calendar_connections.id", ondelete="CASCADE"))
    source_type: Mapped[str] = mapped_column(String(20))  # assessment | study_block | card
    source_id: Mapped[uuid.UUID] = mapped_column()
    external_event_id: Mapped[str] = mapped_column(String(200))
    content_hash: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(12), default="synced")  # synced | canceled


# ==================================================================================================
# F25 / FR-25 — Audit Logs and System Configuration
# ==================================================================================================


# Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)
# Models: institution settings overrides and job run ledger (idempotency).


# Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)
class InstitutionSetting(UUIDPk, Timestamps, Base):
    __tablename__ = "institution_settings"
    __table_args__ = (UniqueConstraint("institution_id", "key"),)
    institution_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("institutions.id"))
    key: Mapped[str] = mapped_column(String(80))
    value: Mapped[Any] = mapped_column(JSON)
    updated_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))


# Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)
# Model: append-only audit events. Metadata is redacted before insert.


# Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)
class AuditEvent(UUIDPk, Base):
    __tablename__ = "audit_events"
    __table_args__ = (
        Index("ix_audit_events_at", "at"),
        Index("ix_audit_events_action", "action"),
        Index("ix_audit_events_target", "target_type", "target_id"),
    )
    institution_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("institutions.id"))
    actor_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), index=True)
    action: Mapped[str] = mapped_column(String(60))
    category: Mapped[str] = mapped_column(String(20))  # security|access|academic|config|export|read
    target_type: Mapped[str | None] = mapped_column(String(40))
    target_id: Mapped[str | None] = mapped_column(String(64))
    ip: Mapped[str | None] = mapped_column(String(64))
    request_id: Mapped[str | None] = mapped_column(String(64))
    # Support-visible summary (no academic detail). Helpdesk sees only this.
    summary: Mapped[str] = mapped_column(String(300), default="")
    meta: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


# ==================================================================================================
# EXTRA FEATURES — implemented in the code but outside the agreed F1–F25 list
# ==================================================================================================


# ==================================================================================================
# F26 / FR-26 — Role Dashboards   [extra feature, outside F1–F25]
# ==================================================================================================


# Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]
# Feature F11 / FR-11 — Personal Workload Dashboard (Owner: Member 3)
# Dashboards own no tables.
#
# Every dashboard number is computed on request from the models of the modules
# that own the data (assessments, workload, planner, extensions, notifications,
# analytics, ml, support, advising, courses, users, audit), so a dashboard can
# never drift from the records it summarises. This file exists to keep the
# module's MVC shape (models / views / controllers / schemas) uniform.


# Feature F27 / FR-27 — Exam Timetable [extra feature, no owner in the team table]
# Feature F5 / FR-05 — Assessment and Deadline Creation (Owner: Member 2)
# Exam models: registrar-scheduled exam sessions. The term's exam
# timetable is published via `terms.timetable_published_at`.


# Feature F6 / FR-06 — Unified Deadline Calendar (Owner: Member 2)
# Feature F27 / FR-27 — Exam Timetable [extra feature, no owner in the team table]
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
    scheduled_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))


# ==================================================================================================
# F28 / FR-28 — Support Tickets   [extra feature, outside F1–F25]
# ==================================================================================================


# Feature F28 / FR-28 — Support Tickets [extra feature, no owner in the team table]
class SupportTicket(UUIDPk, Timestamps, Base):
    __tablename__ = "support_tickets"
    __table_args__ = (
        Index("ix_support_tickets_inst_status", "institution_id", "status", "created_at"),
        Index("ix_support_tickets_requester", "requester_id"),
    )
    institution_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("institutions.id"))
    requester_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    assignee_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    category: Mapped[str] = mapped_column(String(20), default="other")
    priority: Mapped[str] = mapped_column(String(10), default="normal")
    status: Mapped[str] = mapped_column(String(12), default="open")
    subject: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    # Optional links for extension disputes (the dispute itself stays on the extension).
    extension_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("extension_requests.id", ondelete="SET NULL"))
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    version: Mapped[int] = mapped_column(default=1)

    events: Mapped[list[TicketEvent]] = relationship(
        cascade="all, delete-orphan", order_by="TicketEvent.created_at", lazy="selectin"
    )


# Feature F28 / FR-28 — Support Tickets [extra feature, no owner in the team table]
class TicketEvent(UUIDPk, Timestamps, Base):
    """kind: created | comment | status | assigned | priority. `internal`
    comments are visible to support staff only, never to the requester."""

    __tablename__ = "ticket_events"
    ticket_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("support_tickets.id", ondelete="CASCADE"), index=True)
    actor_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    kind: Mapped[str] = mapped_column(String(12))
    body: Mapped[str] = mapped_column(Text, default="")
    from_value: Mapped[str | None] = mapped_column(String(40))
    to_value: Mapped[str | None] = mapped_column(String(40))
    internal: Mapped[bool] = mapped_column(default=False)


# ==================================================================================================
# F29 / FR-29 — Advising and Interventions   [extra feature, outside F1–F25]
# ==================================================================================================


# Feature F29 / FR-29 — Advising and Interventions [extra feature, no owner in the team table]
# Feature F22 / FR-22 — At-Risk Student Early Warning (Owner: Member 4)
# Advising models: recorded advisor interventions (meetings, outreach,
# referrals). Visible to advisors assigned to the student; never to guardians.


# Feature F29 / FR-29 — Advising and Interventions [extra feature, no owner in the team table]
class AdvisorAssignment(UUIDPk, Timestamps, Base):
    __tablename__ = "advisor_assignments"
    __table_args__ = (UniqueConstraint("advisor_id", "student_id"),)
    advisor_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)


# ==================================================================================================
# F30 / FR-30 — Global Search   [extra feature, outside F1–F25]
# ==================================================================================================


# Feature F30 / FR-30 — Global Search [extra feature, no owner in the team table]
# Search has no tables of its own; it queries other modules' models.


# ==================================================================================================
# F31 / FR-31 — Self Sign-up   [extra feature, outside F1–F25]
# ==================================================================================================


# Feature F31 / FR-31 — Self Sign-up (Owner: Member 1)
class RegistrationKey(UUIDPk, Timestamps, Base):
    """Admin-issued key that lets a person sign up into a staff role.

    Only an HMAC digest of the key is stored (the raw key is shown once). The key
    fixes the institution, role and scope, so self-registration can never grant
    more than an administrator chose to hand out.
    """

    __tablename__ = "registration_keys"
    institution_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("institutions.id", ondelete="CASCADE"), index=True)
    role_key: Mapped[str] = mapped_column(String(60))
    scope_type: Mapped[str] = mapped_column(String(20))
    scope_id: Mapped[uuid.UUID | None] = mapped_column()
    label: Mapped[str] = mapped_column(String(200), default="")
    key_hash: Mapped[str] = mapped_column(String(64), unique=True)
    key_hint: Mapped[str] = mapped_column(String(12))  # last characters, to recognise a key in lists
    max_uses: Mapped[int] = mapped_column(Integer, default=1)
    uses: Mapped[int] = mapped_column(Integer, default=0)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


# Feature F31 / FR-31 — Self Sign-up (Owner: Member 1)
class GuardianInvite(UUIDPk, Timestamps, Base):
    """A short code a student creates and gives to a parent/guardian.

    Redeeming it (at sign-up or later) links the guardian to the student with the
    fields the student chose. Stored as a digest; single use; expires.
    """

    __tablename__ = "guardian_invites"
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    code_hash: Mapped[str] = mapped_column(String(64), unique=True)
    code_hint: Mapped[str] = mapped_column(String(8))
    guardian_email: Mapped[str] = mapped_column(String(320), default="", server_default="")
    relation: Mapped[str] = mapped_column(String(40), default="", server_default="")
    permitted_fields: Mapped[list[str]] = mapped_column(JSON, default=list)
    notify: Mapped[bool] = mapped_column(Boolean, default=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    used_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


# ==================================================================================================
# ML — Machine-Learning Models ML01–ML09   [extra feature, outside F1–F25]
# ==================================================================================================


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
# ML models: registered model versions, prediction history, and the
# student risk scores derived from them (or from the rule-based fallback).
#
# All training data in this build is synthetic (`data_label='synthetic'`). No
# version is used for predictions until a human marks it `active`, and no
# prediction triggers an academic decision automatically.


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
class ModelVersion(UUIDPk, Timestamps, Base):
    __tablename__ = "model_versions"
    __table_args__ = (
        UniqueConstraint("task", "version"),
        # At most one active version per task.
        Index("uq_model_versions_active", "task", unique=True, postgresql_where=text("status = 'active'")),
    )
    task: Mapped[str] = mapped_column(String(30))
    version: Mapped[int] = mapped_column(Integer)
    algorithm: Mapped[str] = mapped_column(String(60))
    params: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    metrics: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    cv: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    feature_names: Mapped[list[str]] = mapped_column(JSON, default=list)
    importances: Mapped[dict[str, float]] = mapped_column(JSON, default=dict)
    baseline: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)  # per-feature bins for drift (PSI)
    training_rows: Mapped[int] = mapped_column(Integer, default=0)
    test_rows: Mapped[int] = mapped_column(Integer, default=0)
    data_label: Mapped[str] = mapped_column(String(20), default="synthetic")
    artifact_path: Mapped[str] = mapped_column(String(300))
    artifact_sha256: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(10), default="candidate")
    trained_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    activated_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    activated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    notes: Mapped[str] = mapped_column(Text, default="")


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
class PersonalModel(UUIDPk, Timestamps, Base):
    """A model fitted to ONE person's own history (one row per user and kind).

    kinds:
      student_effort       how long work of each type really takes this student,
                           relative to the instructor's estimate
      instructor_estimate  how this instructor's estimates compare with the hours
                           their students report, per assessment type
    Parameters are partially pooled towards the population (empirical Bayes), so a
    person with little history gets population-like answers, never wild ones.
    """

    __tablename__ = "personal_models"
    __table_args__ = (UniqueConstraint("user_id", "kind"),)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(30))
    version: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(20))  # personalised | population_only
    n_obs: Mapped[int] = mapped_column(Integer, default=0)
    params: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    metrics: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    trained_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
