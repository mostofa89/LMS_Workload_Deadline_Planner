"""Database tables and relationships, grouped by feature."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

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
    JSON,
    LargeBinary,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    select,
    text,
)
from sqlalchemy.ext.associationproxy import AssociationProxy, association_proxy
from sqlalchemy.orm import Mapped, mapped_column, relationship, synonym

from app.database import Base, Timestamps, UUIDPk, utcnow


# Feature 1 — Authentication, SSO and multi-factor verification
# Store authentication secrets only as digests or ciphertext.


class User(UUIDPk, Timestamps, Base):
    __tablename__ = "users"

    institution_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("institutions.id", ondelete="SET NULL"), index=True, nullable=True
    )
    email: Mapped[str] = mapped_column(String(254), unique=True, index=True)
    full_name: Mapped[str] = mapped_column(String(200))
    password_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="active")
    photo_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(32), nullable=True)
    timezone: Mapped[str] = mapped_column(String(64), default="UTC")
    locale: Mapped[str] = mapped_column(String(16), default="en")
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    password_changed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    email_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    department: Mapped[str] = mapped_column(String(120), default="", server_default="", index=True)
    avatar_initials: Mapped[str] = mapped_column(String(8), default="", server_default="")
    title: Mapped[str] = mapped_column(String(200), default="", server_default="")
    external_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    last_active_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    @property
    def name(self) -> str:
        return self.full_name

    institution: Mapped[Institution | None] = relationship(lazy="joined")
    roles: Mapped[list[UserRole]] = relationship(
        back_populates="user", cascade="all, delete-orphan", foreign_keys="UserRole.user_id"
    )
    preferences: Mapped[UserPreferences | None] = relationship(
        back_populates="user", uselist=False, cascade="all, delete-orphan"
    )


class RegistrationKey(UUIDPk, Timestamps, Base):
    __tablename__ = "registration_keys"

    institution_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("institutions.id", ondelete="CASCADE"), index=True)
    role_key: Mapped[str] = mapped_column(String(60))
    scope_type: Mapped[str] = mapped_column(String(20), default="institution")
    scope_id: Mapped[uuid.UUID | None] = mapped_column(nullable=True)
    label: Mapped[str] = mapped_column(String(200), default="")
    key_hash: Mapped[str] = mapped_column(String(128), unique=True, index=True)
    key_hint: Mapped[str] = mapped_column(String(8))
    max_uses: Mapped[int] = mapped_column(Integer, default=1)
    uses: Mapped[int] = mapped_column(Integer, default=0)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AuthSession(UUIDPk, Timestamps, Base):
    """One sign-in = one session = one family of rotating refresh tokens."""

    __tablename__ = "auth_sessions"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    auth_method: Mapped[str] = mapped_column(String(20), default="password")
    mfa_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    ip: Mapped[str | None] = mapped_column(String(45), nullable=True)
    user_agent: Mapped[str | None] = mapped_column(String(200), nullable=True)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_reason: Mapped[str | None] = mapped_column(String(40), nullable=True)


class RefreshToken(UUIDPk, Timestamps, Base):
    """Single use. Using it issues a successor (`replaced_by_id`); presenting a used token again
    means it was stolen, so the whole session is revoked."""

    __tablename__ = "refresh_tokens"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    session_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("auth_sessions.id", ondelete="CASCADE"), index=True, nullable=True
    )
    token_hash: Mapped[str] = mapped_column(String(128), unique=True, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    replaced_by_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("refresh_tokens.id", ondelete="SET NULL"), nullable=True
    )


class MfaFactor(UUIDPk, Timestamps, Base):
    """A second factor. `kind` is "totp" (authenticator app); the secret is encrypted."""

    __tablename__ = "mfa_factors"
    __table_args__ = (UniqueConstraint("user_id", "kind"),)

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(10))
    secret_encrypted: Mapped[str | None] = mapped_column(String(500), nullable=True)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_used_step: Mapped[int | None] = mapped_column(Integer, nullable=True)


class RecoveryCode(UUIDPk, Timestamps, Base):
    __tablename__ = "recovery_codes"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    code_hash: Mapped[str] = mapped_column(String(64), index=True)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class OtpChallenge(UUIDPk, Timestamps, Base):
    """A one-time sign-in code sent by email. Five wrong tries end it."""

    __tablename__ = "otp_challenges"
    EXPIRY_MINUTES = 10
    MAX_ATTEMPTS = 5

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    channel: Mapped[str] = mapped_column(String(10))
    code_hash: Mapped[str] = mapped_column(String(64))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class PasswordResetToken(UUIDPk, Timestamps, Base):
    __tablename__ = "password_reset_tokens"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class EmailVerificationToken(UUIDPk, Timestamps, Base):
    """Single-use proof that the user controls `email`: a link token plus a 6-digit code."""

    __tablename__ = "email_verification_tokens"
    MAX_CODE_ATTEMPTS = 5

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    email: Mapped[str] = mapped_column(String(254))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    code_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    code_attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class LoginThrottle(Base):
    """Failure counter keyed by a digest of the email, by client IP, or by user (for 2FA), so
    existing and non-existing accounts are throttled the same way."""

    __tablename__ = "login_throttles"

    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    failures: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    last_failure_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    next_allowed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class SsoIdentity(UUIDPk, Timestamps, Base):
    """A Google or Apple account linked to a user. `subject` is the provider's stable user id."""

    __tablename__ = "sso_identities"
    __table_args__ = (UniqueConstraint("provider", "subject"),)

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    provider: Mapped[str] = mapped_column(String(30))
    subject: Mapped[str] = mapped_column(String(255))
    email: Mapped[str] = mapped_column(String(254), default="")


class PasskeyCredential(UUIDPk, Timestamps, Base):
    """A WebAuthn credential (passkey). Only the public key is stored; the private key never leaves the device."""

    __tablename__ = "passkey_credentials"
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    credential_id: Mapped[bytes] = mapped_column(LargeBinary, unique=True)
    public_key: Mapped[bytes] = mapped_column(LargeBinary)  # COSE-encoded
    sign_count: Mapped[int] = mapped_column(Integer, default=0)
    transports: Mapped[list[str]] = mapped_column(JSON, default=list)
    name: Mapped[str] = mapped_column(String(80))
    backed_up: Mapped[bool] = mapped_column(Boolean, default=False)  # synced passkey (e.g. iCloud Keychain)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class WebauthnChallenge(UUIDPk, Timestamps, Base):
    """A single-use WebAuthn challenge (registration or sign-in), valid for a few minutes."""

    __tablename__ = "webauthn_challenges"
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    purpose: Mapped[str] = mapped_column(String(10))  # register | login
    challenge: Mapped[bytes] = mapped_column(LargeBinary)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


# Feature 2 — Roles, permissions and scoped access


class Role(UUIDPk, Timestamps, Base):
    __tablename__ = "roles"

    __table_args__ = (UniqueConstraint("institution_id", "key"),)
    institution_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("institutions.id", ondelete="CASCADE"), nullable=True
    )
    key: Mapped[str] = mapped_column(String(60), index=True)
    name: Mapped[str] = mapped_column(String(100))
    description: Mapped[str] = mapped_column(String(500), default="")
    is_system: Mapped[bool] = mapped_column(Boolean, default=False)
    default_scope: Mapped[str] = mapped_column(String(20), default="institution")

    capabilities: Mapped[list[RoleCapability]] = relationship(
        cascade="all, delete-orphan", lazy="selectin"
    )


class PermissionOverride(Timestamps, Base):
    __tablename__ = "permission_overrides"

    institution_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("institutions.id", ondelete="CASCADE"), primary_key=True
    )
    role_key: Mapped[str] = mapped_column(String(60), primary_key=True)
    overrides: Mapped[dict[str, bool]] = mapped_column(JSON, default=dict)
    updated_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


class RoleCapability(Base):
    __tablename__ = "role_capabilities"

    role_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("roles.id", ondelete="CASCADE"), primary_key=True
    )
    capability: Mapped[str] = mapped_column(String(60), primary_key=True)


class UserRole(UUIDPk, Timestamps, Base):
    __tablename__ = "user_roles"

    __table_args__ = (
        UniqueConstraint("user_id", "role_id", "scope_type", "scope_id"),
        Index("ix_user_roles_scope", "scope_type", "scope_id"),
    )
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    role_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("roles.id", ondelete="CASCADE"))
    scope_type: Mapped[str] = mapped_column(String(20), default="institution")
    scope_id: Mapped[uuid.UUID | None] = mapped_column(nullable=True)
    granted_capabilities: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)

    user: Mapped[User] = relationship(back_populates="roles", foreign_keys=[user_id])
    role: Mapped[Role] = relationship(lazy="joined")


class AdvisorAssignment(UUIDPk, Timestamps, Base):
    __tablename__ = "advisor_assignments"
    __table_args__ = (UniqueConstraint("advisor_id", "student_id"),)
    advisor_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class GuardianLink(UUIDPk, Timestamps, Base):
    __tablename__ = "guardian_links"

    __table_args__ = (UniqueConstraint("guardian_id", "student_id"),)
    guardian_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    status: Mapped[str] = mapped_column(String(20), default="pending")
    student_consented_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    verified_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    permitted_fields: Mapped[list[str]] = mapped_column(JSON, default=list)
    notify: Mapped[bool] = mapped_column(Boolean, default=False)
    invite_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("guardian_invites.id", ondelete="SET NULL"), nullable=True
    )


class GuardianInvite(UUIDPk, Timestamps, Base):
    __tablename__ = "guardian_invites"

    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    code_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    code_hint: Mapped[str] = mapped_column(String(8))
    guardian_email: Mapped[str] = mapped_column(String(320), default="", server_default="")
    relation: Mapped[str] = mapped_column(String(40), default="", server_default="")
    permitted_fields: Mapped[list[str]] = mapped_column(JSON, default=list)
    notify: Mapped[bool] = mapped_column(Boolean, default=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    used_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


# Feature 3 — Profile and notification preferences


class UserPreferences(Timestamps, Base):
    __tablename__ = "user_preferences"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    channels: Mapped[dict[str, bool]] = mapped_column(
        JSON, default=lambda: {"in_app": True, "email": True, "sms": False, "push": False}
    )

    events: Mapped[dict[str, bool]] = mapped_column(JSON, default=dict)
    quiet_hours_start: Mapped[str | None] = mapped_column(String(5), nullable=True)
    quiet_hours_end: Mapped[str | None] = mapped_column(String(5), nullable=True)
    digest: Mapped[str] = mapped_column(String(10), default="none")
    available_hours_per_week: Mapped[float] = mapped_column(Float, default=20.0)
    daily_available_hours: Mapped[float] = mapped_column(Float, default=4.0)
    study_block_minutes: Mapped[int] = mapped_column(Integer, default=60)
    study_days: Mapped[list[int]] = mapped_column(JSON, default=lambda: [0, 1, 2, 3, 4, 5, 6])
    study_window_start: Mapped[str] = mapped_column(String(5), default="08:00")
    study_window_end: Mapped[str] = mapped_column(String(5), default="22:00")
    advisor_visibility: Mapped[str] = mapped_column(String(10), default="aggregate")
    leaderboard_opt_in: Mapped[bool] = mapped_column(Boolean, default=False)
    ai_opt_in: Mapped[bool] = mapped_column(Boolean, default=False)

    user: Mapped[User] = relationship(back_populates="preferences")


# Feature 4 — Courses, sections and enrollment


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


# Feature 5 — Assessments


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


# Feature 6 — Academic calendar


class Holiday(UUIDPk, Timestamps, Base):
    __tablename__ = "holidays"
    __table_args__ = (UniqueConstraint("institution_id", "day"),)
    institution_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("institutions.id", ondelete="CASCADE"), index=True)
    day: Mapped[date] = mapped_column(Date)
    name: Mapped[str] = mapped_column(String(100))


# Feature 7 — Extensions and individual deadlines


class ExtensionRequest(UUIDPk, Timestamps, Base):
    """A student's request to extend one assessment deadline."""

    __tablename__ = "extension_requests"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'pending_coordinator', 'countered', 'approved', 'rejected', 'withdrawn')",
            name="ck_extension_request_status",
        ),
        Index("ix_extension_requests_assessment_status", "assessment_id", "status"),
        Index("ix_extension_requests_student_status", "student_id", "status"),
    )

    assessment_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("assessments.id", ondelete="CASCADE"), index=True
    )
    student_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    original_due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    requested_due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    counter_due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    approved_due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reason: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(24), default="pending")
    requires_coordinator: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    file_ids: Mapped[list[str]] = mapped_column(JSON, default=list, server_default="[]")
    disputed: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")

    reviewed_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    review_note: Mapped[str] = mapped_column(String(2000), default="")

    events: Mapped[list[ExtensionEvent]] = relationship(
        cascade="all, delete-orphan", order_by="ExtensionEvent.at", lazy="selectin"
    )


class ExtensionEvent(UUIDPk, Base):
    """One step of a request: who did what, and when."""

    __tablename__ = "extension_events"
    request_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("extension_requests.id", ondelete="CASCADE"), index=True)
    actor_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    actor_role: Mapped[str] = mapped_column(String(30))
    action: Mapped[str] = mapped_column(String(30))
    comment: Mapped[str] = mapped_column(Text, default="")
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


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


# Feature 8 — Late policy, submissions and grading


class LatePolicy(UUIDPk, Timestamps, Base):
    """Late-submission rules configured for an assessment.

    `no_late` refuses late work, `grace_only` accepts it within the grace period, and `per_day` takes a percentage off
    for each day that has started, up to a maximum."""

    __tablename__ = "late_policies"
    __table_args__ = (
        UniqueConstraint("assessment_id"),
        CheckConstraint("grace_minutes >= 0", name="ck_late_policy_grace"),
        CheckConstraint(
            "penalty_percent_per_day >= 0 AND penalty_percent_per_day <= 100",
            name="ck_late_policy_daily_penalty",
        ),
        CheckConstraint(
            "max_penalty_percent >= 0 AND max_penalty_percent <= 100",
            name="ck_late_policy_max_penalty",
        ),
        CheckConstraint(
            "hard_cutoff_hours IS NULL OR hard_cutoff_hours >= 0",
            name="ck_late_policy_hard_cutoff",
        ),
    )

    assessment_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("assessments.id", ondelete="CASCADE"), index=True
    )
    mode: Mapped[str] = mapped_column(String(20), default="per_day", server_default="per_day")
    grace_minutes: Mapped[int] = mapped_column(Integer, default=0)
    penalty_percent_per_day: Mapped[float] = mapped_column(Float, default=0.0)
    max_penalty_percent: Mapped[float] = mapped_column(Float, default=100.0)
    hard_cutoff_hours: Mapped[float | None] = mapped_column(Float, nullable=True)
    updated_by: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT")
    )
    # The names the API and the institution's default policy use.
    percent_per_day = synonym("penalty_percent_per_day")
    max_deduction_percent = synonym("max_penalty_percent")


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


class StoredFile(UUIDPk, Timestamps, Base):
    __tablename__ = "stored_files"
    owner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    purpose: Mapped[str] = mapped_column(String(30))  # assessment | submission | extension | card | post
    original_name: Mapped[str] = mapped_column(String(255))
    content_type: Mapped[str] = mapped_column(String(100))
    size_bytes: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64))
    storage_key: Mapped[str] = mapped_column(String(300), unique=True)


# Feature 9 — Project milestones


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


# Feature 10 — Effort estimates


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


# Feature 13 — Clashes and overload detection


class DeadlineScan(UUIDPk, Timestamps, Base):
    __tablename__ = "deadline_scans"
    __table_args__ = (UniqueConstraint("term_id", "scan_date"), Index("ix_deadline_scans_scan_date", "scan_date"))

    term_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("terms.id", ondelete="CASCADE"), index=True)
    scan_date: Mapped[date] = mapped_column(Date)
    results: Mapped[list[dict]] = mapped_column(JSON, default=list)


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


# Feature 14 — Study planner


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
    locked: Mapped[bool] = mapped_column(Boolean, default=False)


# Feature 15 — Cross-course balancing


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


# Feature 16 — Time tracking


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


# Feature 17 — Notifications and delivery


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
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(String(300))
    idempotency_key: Mapped[str] = mapped_column(String(160), unique=True)


# Feature 18 — Escalation alerts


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
    status: Mapped[str] = mapped_column(String(12), default="open")


# Feature 19 — Group Kanban boards


class ProjectBoard(UUIDPk, Timestamps, Base):
    __tablename__ = "project_boards"

    section_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("sections.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(160))
    columns: Mapped[list[dict]] = mapped_column(JSON)
    # Boards that teaching staff make for a group project know the assessment; students' own boards don't.
    assessment_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("assessments.id", ondelete="SET NULL"), index=True
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    role_requirements: Mapped[list[str]] = mapped_column(JSON, default=list, server_default="[]")


class BoardMember(Base):
    __tablename__ = "board_members"

    board_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("project_boards.id", ondelete="CASCADE"), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, index=True)
    role: Mapped[str] = mapped_column(String(60), default="Member", server_default="Member")


class ProjectCard(UUIDPk, Timestamps, Base):
    __tablename__ = "project_cards"

    board_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("project_boards.id", ondelete="CASCADE"), index=True)
    column_id: Mapped[str] = mapped_column(String(36))
    title: Mapped[str] = mapped_column(String(200))
    assignee_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    estimated_hours: Mapped[float] = mapped_column(Float)
    labels: Mapped[list[str]] = mapped_column(JSON)
    checklist: Mapped[list[dict]] = mapped_column(JSON)
    description: Mapped[str] = mapped_column(Text, default="", server_default="")
    priority: Mapped[str] = mapped_column(String(10), default="medium", server_default="medium")
    position: Mapped[int] = mapped_column(Integer, default=0, server_default="0")


class BoardActivity(UUIDPk, Base):
    __tablename__ = "board_activity"

    board_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("project_boards.id", ondelete="CASCADE"), index=True)
    actor_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    card_id: Mapped[uuid.UUID | None] = mapped_column()
    action: Mapped[str] = mapped_column(String(40))
    details: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class CardAttachment(UUIDPk, Base):
    __tablename__ = "card_attachments"

    card_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("project_cards.id", ondelete="CASCADE"), index=True)
    filename: Mapped[str] = mapped_column(String(255))
    content: Mapped[bytes] = mapped_column(deferred=True)


# Feature 20 — Announcements, discussions and messages


class Announcement(UUIDPk, Timestamps, Base):
    """Course, section, or program announcement with pinning and scheduled posting."""

    __tablename__ = "announcements"
    __table_args__ = (
        CheckConstraint(
            "scope_type IN ('course', 'section', 'program', 'institution')",
            name="ck_announcement_scope_type",
        ),
        Index("ix_announcements_scope_published", "scope_type", "scope_id", "publish_at"),
    )

    institution_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("institutions.id", ondelete="CASCADE"), index=True, nullable=True
    )
    scope_type: Mapped[str] = mapped_column(String(20), default="course")
    scope_id: Mapped[uuid.UUID | None] = mapped_column(index=True, nullable=True)
    author_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), index=True
    )
    title: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text)
    is_pinned: Mapped[bool] = mapped_column(Boolean, default=False)
    publish_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    is_archived: Mapped[bool] = mapped_column(Boolean, default=False)


class DiscussionThread(UUIDPk, Timestamps, Base):
    """Per-assessment discussion thread."""

    __tablename__ = "discussion_threads"
    __table_args__ = (
        Index("ix_discussion_threads_assessment_created", "assessment_id", "created_at"),
    )

    assessment_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("assessments.id", ondelete="CASCADE"), index=True
    )
    author_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), index=True
    )
    title: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text)
    is_locked: Mapped[bool] = mapped_column(Boolean, default=False)
    is_pinned: Mapped[bool] = mapped_column(Boolean, default=False)
    tags: Mapped[list[str]] = mapped_column(JSON, default=list, server_default="[]")
    view_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")


class DiscussionReply(UUIDPk, Timestamps, Base):
    """Reply inside a discussion thread, supporting accepted-answer marking."""

    __tablename__ = "discussion_replies"
    __table_args__ = (
        Index("ix_discussion_replies_thread_created", "thread_id", "created_at"),
    )

    thread_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("discussion_threads.id", ondelete="CASCADE"), index=True
    )
    author_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), index=True
    )
    parent_reply_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("discussion_replies.id", ondelete="SET NULL"), nullable=True
    )
    body: Mapped[str] = mapped_column(Text)
    is_accepted_answer: Mapped[bool] = mapped_column(Boolean, default=False)
    is_moderated: Mapped[bool] = mapped_column(Boolean, default=False)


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


# Feature 21 — Submission and progress analytics


class AssessmentProgress(Timestamps, Base):
    """Latest LMS observation per enrolled student and assessment."""
    __tablename__ = "assessment_progress"

    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    assessment_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("assessments.id", ondelete="CASCADE"), primary_key=True, index=True
    )
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    submission_status: Mapped[str] = mapped_column(String(20))
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    extended_due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    tracked_hours: Mapped[float | None] = mapped_column(Float)
    grade_percent: Mapped[float | None] = mapped_column(Float)
    extension_requests: Mapped[int | None] = mapped_column(Integer)


# Feature 22 — Early warnings and sharing


class RoleWorkload(Timestamps, Base):
    __tablename__ = "role_workloads"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    role_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("roles.id", ondelete="CASCADE"), primary_key=True)
    institution_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("institutions.id", ondelete="CASCADE"))
    snapshot: Mapped[dict] = mapped_column(JSON)


class WarningShare(Base):
    __tablename__ = "warning_shares"

    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    grant_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("user_roles.id", ondelete="CASCADE"), primary_key=True)
    institution_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("institutions.id", ondelete="CASCADE"))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class StudentRiskScore(UUIDPk, Timestamps, Base):
    __tablename__ = "student_risk_scores"
    __table_args__ = (Index("ix_student_risk_scores_student_computed", "student_id", "computed_at"),)
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    institution_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("institutions.id", ondelete="CASCADE"))
    level: Mapped[str] = mapped_column(String(8))  # low | medium | high
    probability_high: Mapped[float | None] = mapped_column(Float)
    method: Mapped[str] = mapped_column(String(14))
    reasons: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    computed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


# Feature 23 — Report exports


class ReportExport(UUIDPk, Timestamps, Base):
    __tablename__ = "report_exports"
    requested_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(30))
    file_format: Mapped[str] = mapped_column(String(5))  # xlsx | pdf
    filters: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(12), default="queued")  # queued|ready|failed
    row_count: Mapped[int | None] = mapped_column(Integer)
    storage_key: Mapped[str | None] = mapped_column(String(300))
    error: Mapped[str | None] = mapped_column(String(300))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


# Feature 24 — External calendar sync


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


class CalendarSyncRecord(UUIDPk, Timestamps, Base):
    """One row per (connection, source item): prevents duplicate events."""

    __tablename__ = "calendar_sync_records"
    __table_args__ = (UniqueConstraint("connection_id", "source_type", "source_id"),)
    connection_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("calendar_connections.id", ondelete="CASCADE"))
    source_type: Mapped[str] = mapped_column(String(20))  # assessment | study_block | card
    source_id: Mapped[uuid.UUID] = mapped_column()
    external_event_id: Mapped[str] = mapped_column(String(200))
    content_hash: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(12), default="synced")


# Feature 25 — Institution configuration, audit records and jobs


class Institution(UUIDPk, Timestamps, Base):
    __tablename__ = "institutions"

    name: Mapped[str] = mapped_column(String(200))
    domain: Mapped[str | None] = mapped_column(String(100), unique=True, index=True, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="active")
    settings: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)


class Record(UUIDPk, Timestamps, Base):
    __tablename__ = "records"

    category: Mapped[str] = mapped_column(String(60), default="general", index=True)
    action: Mapped[str] = mapped_column(String(100), index=True)
    actor_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    institution_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("institutions.id", ondelete="SET NULL"), nullable=True
    )
    target_type: Mapped[str | None] = mapped_column(String(60), nullable=True)
    target_id: Mapped[uuid.UUID | None] = mapped_column(nullable=True)
    summary: Mapped[str] = mapped_column(String(500), default="")
    ip: Mapped[str | None] = mapped_column(String(45), nullable=True)
    meta: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)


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


# Feature 27 — Exam timetable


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


# Feature 28 — Support tickets


class SupportTicket(UUIDPk, Timestamps, Base):
    __tablename__ = "support_tickets"
    __table_args__ = (
        Index("ix_support_tickets_inst_status", "institution_id", "status", "created_at"),
        Index("ix_support_tickets_requester", "requester_id"),
    )
    institution_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("institutions.id", ondelete="CASCADE"))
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


# Feature 29 — Advising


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


# Feature 32 — Prediction models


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
