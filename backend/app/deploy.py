"""Render startup, run from backend/. No HTTP endpoint can invoke this setup."""
import json
import os
import uuid
from collections.abc import Mapping
from datetime import timedelta

from alembic import command
from alembic.config import Config
from email_validator import validate_email
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app import models as m
from app.config import settings
from app.controllers import controls, security
from app.database import engine, utcnow

FACULTY = ("student", "parent", "advisor", "instructor", "teaching_assistant", "coordinator",
           "department_head", "exam_controller", "registrar", "support", "superadmin")


class SetupError(ValueError):
    """A setting is wrong. The message holds no private input, so the log may show it."""


def _initial_invitations(db: Session, institution_id: uuid.UUID, raw_json: str, *, initial: bool = True) -> None:
    """Provision one-use invitations during bootstrap or an explicit operator import.

    This has no public endpoint. It is called under the same lock and transaction
    as bootstrap. A restart must never reissue, replace or extend invitations.
    """
    if not raw_json:
        return
    try:
        invites = json.loads(raw_json)
    except ValueError:
        raise SetupError("BOOTSTRAP_INVITATIONS must be a JSON object.") from None
    if not isinstance(invites, dict) or not invites or set(invites) - set(security.SIGNUP_KEY_ROLES):
        raise SetupError("Expected a nonempty mapping of supported signup roles to keys.")
    now = utcnow()
    for role, raw in invites.items():
        prefix = security.role_prefix(role) + "-"
        groups = raw.removeprefix(prefix).split("-") if isinstance(raw, str) else []
        if (len(groups) != 6 or not raw.startswith(prefix)
                or any(len(g) != 4 or not set(g) <= set(security.KEY_ALPHABET) for g in groups)):
            raise SetupError("Invalid initial invitation. Generate fresh role-prefixed codes.")
        days = 2 if role in ("admin", "superadmin") else 14
        row = m.RegistrationKey(
            institution_id=institution_id, role_key=role, scope_type="institution",
            label="Initial private invitation" if initial else "Private registration invitation", key_hash=controls.registration_key_digest(raw),
            key_hint=raw[-4:], max_uses=1, expires_at=now + timedelta(days=days),
        )
        db.add(row)
        db.flush()
        security.record_audit(
            db, "access.registration_key_issued", category="access", institution_id=institution_id,
            target_type="registration_key", target_id=row.id,
            summary=f"Issued a one-use {role} invitation",
            meta={"role": role, "scope_type": "institution", "max_uses": 1, "days": days},
        )


def import_signup_batch(db: Session, raw: str) -> None:
    """Operator-only one-shot import under the deployment lock. Never refresh existing keys."""
    if not raw:
        return
    batch = json.loads(raw)
    org = uuid.UUID(batch["institution_id"])
    if db.scalar(select(m.Institution.id).where(m.Institution.id == org, m.Institution.status == "active")) is None:
        raise SetupError("Invitation institution missing or inactive.")
    keys = batch["keys"]
    if not isinstance(keys, dict) or set(keys) != set(security.SIGNUP_KEY_ROLES):
        raise SetupError("Expected one invitation for every signup role.")
    pending = {}
    for role, value in keys.items():
        digest = controls.registration_key_digest(value)
        existing = db.scalar(select(m.RegistrationKey).where(m.RegistrationKey.key_hash == digest))
        if existing is None:
            pending[role] = value
        elif existing.role_key != role or existing.institution_id != org:
            raise SetupError("An invitation belongs to another role or institution.")
    if pending:
        _initial_invitations(db, org, json.dumps(pending), initial=False)


def bootstrap(db: Session, env: Mapping[str, str]) -> None:
    """Create accounts only in a new installation. Never update or promote a user."""
    if db.scalar(select(m.User.id).limit(1)) or db.scalar(select(m.Institution.id).limit(1)):
        return
    if not env.get("BOOTSTRAP_ADMIN_EMAIL"):
        print("The database is empty, so nobody can sign in or sign up. Set BOOTSTRAP_ADMIN_EMAIL and "
              "BOOTSTRAP_ADMIN_PASSWORD, then deploy again.", flush=True)
        return
    email = validate_email(env["BOOTSTRAP_ADMIN_EMAIL"], check_deliverability=False).normalized
    samples = json.loads(env.get("FACULTY_PASSWORDS") or "{}")
    if not isinstance(samples, dict) or (samples and set(samples) != set(FACULTY)):
        raise SetupError("FACULTY_PASSWORDS must be {} or name each of the eleven roles once.")
    passwords = {"admin": env.get("BOOTSTRAP_ADMIN_PASSWORD", ""), **samples}
    addresses = {"admin": security.normalize_email(email), **{r: f"{r}1@example.com" for r in samples}}
    if len(set(passwords.values())) != len(passwords) or len(set(addresses.values())) != len(addresses):
        raise SetupError("Each first account needs its own email address and password.")
    for key, password in passwords.items():
        if (not isinstance(password, str) or len(password) < 20 or len(set(password)) < 10
                or security.password_problems(password, addresses[key])):
            raise SetupError(("BOOTSTRAP_ADMIN_PASSWORD" if key == "admin" else "FACULTY_PASSWORDS")
                             + ": use at least 20 characters, 10 of them different, without the email address.")

    def add(row):
        db.add(row)
        db.flush()
        return row.id

    now = utcnow()
    # Anyone may join as a student. Staff need a key from an administrator.
    org = add(m.Institution(name="DeadlineX", settings={"signup.student_key_required": False}))
    roles = controls.ensure_system_roles(db)
    users = {}
    for key, password in passwords.items():
        users[key] = add(m.User(institution_id=org, email=addresses[key],
                                full_name=roles[key].name, password_hash=security.hash_password(password),
                                email_verified_at=now, password_changed_at=now))
    scopes = {}
    if samples:
        dept = add(m.Department(institution_id=org, code="CS", name="Computer Science"))
        program = add(m.Program(institution_id=org, department_id=dept, code="BSC", name="BSc Computing"))
        term = add(m.Term(institution_id=org, code="T1", name="Faculty presentation", status="active",
                          start_date=now.date()-timedelta(days=30), end_date=now.date()+timedelta(days=90)))
        course = add(m.Course(institution_id=org, department_id=dept, program_id=program, term_id=term,
                              code="CS301", title="Software Engineering"))
        section = add(m.Section(course_id=course, code="A", instructor_id=users["instructor"]))
        scopes = {"department": dept, "program": program, "section": section}
        student = users["student"]
        db.add(m.Enrollment(section_id=section, student_id=student, status="active"))
        db.add(m.AdvisorAssignment(advisor_id=users["advisor"], student_id=student))
        db.add(m.GuardianLink(guardian_id=users["parent"], student_id=student, status="active",
                              student_consented_at=now, verified_at=now, permitted_fields=["early_warning"]))
        for title, hours in [("Requirements", -120), ("Design", -48), ("Midterm", 72), ("Prototype", 76)]:
            item = add(m.Assessment(section_id=section, title=title, state="published", weight=25,
                                    kind="exam" if title == "Midterm" else "project", estimated_effort_hours=8,
                                    release_at=now-timedelta(days=14), due_at=now+timedelta(hours=hours)))
            if hours < 0:
                db.add(m.AssessmentProgress(student_id=student, assessment_id=item, observed_at=now,
                                            submission_status="not_submitted", extension_requests=2, tracked_hours=0))
        columns = [{"id": str(uuid.uuid4()), "name": name, "done": name == "Done"}
                   for name in ("To Do", "In Progress", "Review", "Done")]
        board = add(m.ProjectBoard(section_id=section, title="Prototype", columns=columns, created_by=student))
        db.add(m.BoardMember(board_id=board, user_id=student))
        db.add(m.ProjectCard(board_id=board, column_id=columns[0]["id"], title="Sketch the login flow",
                             assignee_id=student, estimated_hours=2, labels=[], checklist=[], due_at=now+timedelta(days=1)))
    for key, user in users.items():
        scope = roles[key].default_scope
        db.add(m.UserRole(user_id=user, role_id=roles[key].id, scope_type=scope, scope_id=scopes.get(scope)))

    _initial_invitations(db, org, env.get("BOOTSTRAP_INVITATIONS", ""))


def deploy() -> None:
    if (settings.env != "production" or settings.demo_mode or not os.environ.get("DATABASE_URL")
            or engine.dialect.name != "postgresql"):
        raise SystemExit("Expected production PostgreSQL with demo mode off")
    with engine.begin() as connection:
        # Serialize overlapping starts. The lock releases on commit or rollback.
        connection.execute(text("SELECT pg_advisory_xact_lock(17482316)"))
        config = Config("alembic.ini")
        config.attributes["connection"] = connection
        command.upgrade(config, "head")
        with Session(bind=connection) as db, db.begin():
            bootstrap(db, os.environ)
            import_signup_batch(db, os.environ.get("PRIVATE_SIGNUP_BATCH", ""))


if __name__ == "__main__":
    try:
        deploy()
    except SetupError as exc:
        raise SystemExit(f"Startup failed. {exc}") from None
    except Exception as exc:
        # SQL errors and validation details can include private input.
        raise SystemExit(f"Startup failed ({type(exc).__name__}). Check migrations and bootstrap settings.") from None
