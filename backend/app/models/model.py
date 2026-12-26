"""MODELS: every database table (the M in MVC), in the order of the features that use them."""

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
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base, Timestamps, UUIDPk, utcnow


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


#==============================================================================================
# User, roles, permissions, and authentication.                                              ||
#==============================================================================================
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


# ==================================================================================================
# AUTHENTICATION   (Feature F1 / FR-01 — User Authentication)
# ==================================================================================================
# Every secret-bearing column stores either an HMAC digest (tokens, codes) or Fernet ciphertext
# (authenticator secrets). Plaintext secrets are never persisted.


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
    last_used_step: Mapped[int | None] = mapped_column(Integer, nullable=True)  # TOTP replay protection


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


# ==============================================================================================
# Academic workload data (Features F5 / F12 / F13)
# ==============================================================================================


class Term(UUIDPk, Timestamps, Base):
    __tablename__ = "terms"
    __table_args__ = (UniqueConstraint("institution_id", "code"),)

    institution_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("institutions.id", ondelete="CASCADE"), index=True)
    code: Mapped[str] = mapped_column(String(30))
    name: Mapped[str] = mapped_column(String(120))
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(20), default="active", server_default="active")


class Department(UUIDPk, Timestamps, Base):
    __tablename__ = "departments"
    __table_args__ = (UniqueConstraint("institution_id", "code"),)

    institution_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("institutions.id", ondelete="CASCADE"), index=True)
    code: Mapped[str] = mapped_column(String(30))
    name: Mapped[str] = mapped_column(String(200))


class Program(UUIDPk, Timestamps, Base):
    __tablename__ = "programs"
    __table_args__ = (UniqueConstraint("institution_id", "code"),)

    institution_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("institutions.id", ondelete="CASCADE"), index=True)
    department_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("departments.id", ondelete="CASCADE"), index=True)
    code: Mapped[str] = mapped_column(String(30))
    name: Mapped[str] = mapped_column(String(200))


class Course(UUIDPk, Timestamps, Base):
    __tablename__ = "courses"
    __table_args__ = (UniqueConstraint("term_id", "code"),)

    institution_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("institutions.id", ondelete="CASCADE"), index=True)
    term_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("terms.id", ondelete="CASCADE"), index=True)
    department_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("departments.id", ondelete="CASCADE"), index=True)
    program_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("programs.id", ondelete="SET NULL"), index=True, nullable=True
    )
    code: Mapped[str] = mapped_column(String(30))
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="", server_default="")
    color: Mapped[str] = mapped_column(String(9), default="#3b4fd8", server_default="#3b4fd8")
    status: Mapped[str] = mapped_column(String(20), default="active", server_default="active")
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=True)

    term: Mapped[Term] = relationship()
    department: Mapped[Department] = relationship()

    @property
    def is_active(self) -> bool:
        return self.status == "active"


class Section(UUIDPk, Timestamps, Base):
    __tablename__ = "sections"
    __table_args__ = (UniqueConstraint("course_id", "code"),)

    course_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"), index=True)
    code: Mapped[str] = mapped_column(String(30))
    cohort_code: Mapped[str] = mapped_column(String(60), default="", server_default="")
    instructor_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    schedule_info: Mapped[str] = mapped_column(String(500), default="", server_default="")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")


class Enrollment(UUIDPk, Timestamps, Base):
    __tablename__ = "enrollments"
    __table_args__ = (
        UniqueConstraint("section_id", "student_id"),
        Index("ix_enrollments_student_status", "student_id", "status"),
    )

    section_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("sections.id", ondelete="CASCADE"), index=True)
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    status: Mapped[str] = mapped_column(String(20), default="active", server_default="active")
    enrolled_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)


class Assessment(UUIDPk, Timestamps, Base):
    """Work set for one section. `external_id` is the LMS's own ID: work for several sections is imported as one
    assessment for each of them, with the same `external_id`."""

    __tablename__ = "assessments"
    __table_args__ = (
        UniqueConstraint("section_id", "external_id"),
        Index("ix_assessments_section_due", "section_id", "due_at"),
    )

    section_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("sections.id", ondelete="CASCADE"), index=True)
    external_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="", server_default="")
    kind: Mapped[str] = mapped_column(String(30), default="assignment", server_default="assignment")
    release_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    available_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    submission_instructions: Mapped[str] = mapped_column(Text, default="", server_default="")
    max_marks: Mapped[float] = mapped_column(Float, default=100.0, server_default="100")
    estimated_effort_hours: Mapped[float] = mapped_column(Float, default=0.0, server_default="0")
    state: Mapped[str] = mapped_column(String(20), default="draft", server_default="draft")
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=True)

    section: Mapped[Section] = relationship()


class DeadlineScan(UUIDPk, Timestamps, Base):
    __tablename__ = "deadline_scans"
    __table_args__ = (UniqueConstraint("term_id", "scan_date"), Index("ix_deadline_scans_scan_date", "scan_date"))

    term_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("terms.id", ondelete="CASCADE"), index=True)
    scan_date: Mapped[date] = mapped_column(Date)
    results: Mapped[list[dict]] = mapped_column(JSON, default=list)


# Feature 19 — section project teams
class ProjectBoard(UUIDPk, Timestamps, Base):
    __tablename__ = "project_boards"

    section_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("sections.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(160))
    columns: Mapped[list[dict]] = mapped_column(JSON)


class BoardMember(Base):
    __tablename__ = "board_members"

    board_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("project_boards.id", ondelete="CASCADE"), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, index=True)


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


# ==============================================================================================
# Features 7 and 8: deadline extensions, late policies, submissions and grades
# ==============================================================================================


class ExtensionRequest(UUIDPk, Timestamps, Base):
    """A student's request to extend one assessment deadline."""

    __tablename__ = "extension_requests"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'approved', 'rejected', 'withdrawn')",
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
    requested_due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    reason: Mapped[str] = mapped_column(String(2000))
    status: Mapped[str] = mapped_column(String(20), default="pending")

    reviewed_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    review_note: Mapped[str] = mapped_column(String(2000), default="")


class DueDateOverride(UUIDPk, Timestamps, Base):
    """An approved individual deadline; does not alter the class deadline."""

    __tablename__ = "due_date_overrides"
    __table_args__ = (UniqueConstraint("assessment_id", "student_id"),)

    assessment_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("assessments.id", ondelete="CASCADE"), index=True
    )
    student_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    source: Mapped[str] = mapped_column(String(20), default="extension", server_default="extension")
    approved_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=True
    )
    extension_request_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("extension_requests.id", ondelete="RESTRICT"), unique=True, nullable=True
    )


class LatePolicy(UUIDPk, Timestamps, Base):
    """Late-submission rules configured for an assessment."""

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
    grace_minutes: Mapped[int] = mapped_column(Integer, default=0)
    penalty_percent_per_day: Mapped[float] = mapped_column(Float, default=0.0)
    max_penalty_percent: Mapped[float] = mapped_column(Float, default=100.0)
    hard_cutoff_hours: Mapped[float | None] = mapped_column(Float, nullable=True)
    updated_by: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT")
    )


class Submission(UUIDPk, Timestamps, Base):
    """A student's text submission and its late penalty. The mark is in `grades`."""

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
    penalty_percent: Mapped[float] = mapped_column(Float, default=0.0, server_default="0")
    waived: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    waiver_reason: Mapped[str] = mapped_column(String(1000), default="", server_default="")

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

    submission: Mapped[Submission] = relationship(back_populates="grade")


# ==============================================================================================
# Feature 20: announcements and discussion threads
# ==============================================================================================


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
    body: Mapped[str] = mapped_column(String(8000))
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
    body: Mapped[str] = mapped_column(String(6000))
    is_locked: Mapped[bool] = mapped_column(Boolean, default=False)
    is_pinned: Mapped[bool] = mapped_column(Boolean, default=False)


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
    body: Mapped[str] = mapped_column(String(6000))
    is_accepted_answer: Mapped[bool] = mapped_column(Boolean, default=False)
    is_moderated: Mapped[bool] = mapped_column(Boolean, default=False)
