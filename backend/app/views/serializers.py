"""Response builders: map ORM objects and controller results to the typed API schemas."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.controllers import constants, permissions, queries
from app.controllers.domains import deadline_calendar, ml_models, support, workload
from app.controllers.permissions import Principal
from app.models.models import (
    Announcement,
    Assessment,
    Board,
    BoardMember,
    Card,
    Course,
    DeadlineChangeRequest,
    DiscussionPost,
    DiscussionThread,
    ExtensionRequest,
    GuardianInvite,
    GuardianLink,
    ModelVersion,
    RegistrationKey,
    Role,
    Section,
    StudyBlock,
    Submission,
    SupportTicket,
    Term,
    TimeEntry,
    User,
    UserRole,
)
from app.utils import (
    utcnow,
)
from app.views import schemas


def _grants(user: User) -> list[schemas.GrantOut]:
    return [_grant_out(g) for g in user.roles]


def _user_out(u: User) -> schemas.UserOut:
    return schemas.UserOut(
        id=u.id,
        email=u.email,
        full_name=u.full_name,
        status=u.status,
        timezone=u.timezone,
        last_login_at=u.last_login_at,
        roles=sorted({g.role.key for g in u.roles}),
    )


def _role_out(r: Role) -> schemas.RoleOut:
    return schemas.RoleOut(
        id=r.id,
        key=r.key,
        name=r.name,
        description=r.description,
        is_system=r.is_system,
        default_scope=r.default_scope,
        capabilities=sorted(c.capability for c in r.capabilities),
    )


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
def _section_out(db: Session, s: Section, p: Principal | None = None) -> schemas.SectionOut:
    c = db.get(Course, s.course_id)
    assert c is not None
    term = db.get(Term, c.term_id)
    role = None
    if p is not None:
        for g in p.grants:
            if g.scope_type == "section" and g.scope_id == s.id:
                role = g.role_key
        if role is None and p.has_self("self.read"):
            role = "student"
    return schemas.SectionOut(
        id=s.id,
        course_id=c.id,
        course_code=c.code,
        course_title=c.title,
        code=s.code,
        cohort_id=s.cohort_id,
        schedule=[schemas.Meeting(**m) for m in s.schedule or []],  # type: ignore[arg-type]
        term_status=term.status if term else "active",
        my_role=role,
    )


# Feature F6 / FR-06 — Unified Deadline Calendar (Owner: Member 2)
def _assessments_out(
    db: Session, p: Principal, a: Assessment, prefetch: dict[str, Any] | None = None
) -> schemas.AssessmentOut:
    s = db.get(Section, a.section_id)
    c = db.get(Course, s.course_id) if s else None
    lp = a.late_policy
    out = schemas.AssessmentOut(
        id=a.id,
        section_id=a.section_id,
        course_code=c.code if c else "",
        course_title=c.title if c else "",
        kind=a.kind,
        title=a.title,
        description=a.description,
        release_at=a.release_at,
        due_at=a.due_at,
        weight=float(a.weight),
        max_marks=a.max_marks,
        submission_type=a.submission_type,
        estimated_effort_hours=a.estimated_effort_hours,
        difficulty=a.difficulty,
        state=a.state,
        publish_at=a.publish_at,
        version=a.version,
        major=deadline_calendar.major(db, a),
        late_policy=schemas.LatePolicyIn(
            mode=lp.mode,
            grace_minutes=lp.grace_minutes,
            percent_per_day=lp.percent_per_day,
            max_deduction_percent=lp.max_deduction_percent,
            hard_cutoff_hours=lp.hard_cutoff_hours,
        )
        if lp
        else None,
    )
    if p.has_self("self.read"):
        if prefetch is not None:
            ov = prefetch["overrides"].get(a.id)
            eff = max(a.due_at, ov) if ov else a.due_at
            out.my_status = deadline_calendar.student_status(db, a, p.id, sub=prefetch["subs"].get(a.id), due=eff)
        else:
            eff = queries.effective_due(db, a, p.id)
            out.my_status = deadline_calendar.student_status(db, a, p.id)
        out.effective_due_at, out.has_extension = eff, eff != a.due_at
    return out


# Feature F6 / FR-06 — Unified Deadline Calendar (Owner: Member 2)
def _prefetch(db: Session, p: Principal, rows: list[Assessment]) -> dict[str, Any] | None:
    """Batch-load the caller's own submissions and overrides (avoids N+1)."""
    if not p.has_self("self.read") or not rows:
        return None
    ids = [a.id for a in rows]
    subs = {
        s.assessment_id: s
        for s in db.scalars(select(Submission).where(Submission.student_id == p.id, Submission.assessment_id.in_(ids)))
    }
    return {"subs": subs, "overrides": queries.overrides_for_student(db, p.id, ids)}


REDACTED_REASON = "Hidden. The reason may include personal circumstances."


# Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)
def _extensions_out(db: Session, r: ExtensionRequest, *, redact_reason: bool = False) -> schemas.ExtensionOut:
    a = db.get(Assessment, r.assessment_id)
    s = db.get(Section, a.section_id) if a else None
    c = db.get(Course, s.course_id) if s else None
    st = db.get(User, r.student_id)
    return schemas.ExtensionOut(
        id=r.id,
        assessment_id=r.assessment_id,
        assessment_title=a.title if a else "",
        course_code=c.code if c else "",
        student_id=r.student_id,
        student_name=st.full_name if st else "",
        reason=REDACTED_REASON if redact_reason else r.reason,
        original_due_at=r.original_due_at,
        requested_due_at=r.requested_due_at,
        counter_due_at=r.counter_due_at,
        approved_due_at=r.approved_due_at,
        status=r.status,
        status_label=constants.STATUS_LABEL[r.status],
        requires_coordinator=r.requires_coordinator,
        disputed=r.disputed,
        file_ids=[] if redact_reason else r.file_ids,
        created_at=r.created_at,
        decided_at=r.decided_at,
        events=[
            schemas.EventOut(
                actor_role=e.actor_role,
                action=e.action,
                comment="" if redact_reason and e.actor_role == "student" else e.comment,
                due_at=e.due_at,
                at=e.at,
            )
            for e in r.events
        ],
    )


# Feature F10 / FR-10 — Task Effort Estimation (Owner: Member 3)
def _sub_out(db: Session, s: Submission, with_name: bool = False) -> schemas.SubmissionOut:
    name = None
    if with_name:
        u = db.get(User, s.student_id)
        name = u.full_name if u else None
    return schemas.SubmissionOut(
        id=s.id,
        assessment_id=s.assessment_id,
        student_id=s.student_id,
        student_name=name,
        submitted_at=s.submitted_at,
        effective_due_at=s.effective_due_at,
        is_late=s.is_late,
        late_days=s.late_days,
        penalty_percent=s.penalty_percent,
        raw_score=s.raw_score,
        adjusted_score=s.adjusted_score,
        waived=s.waived,
        waiver_reason=s.waiver_reason,
        actual_effort_hours=queries.reported_effort(db, s.student_id, s.assessment_id),
        graded_at=s.graded_at,
        feedback=s.grade.feedback if s.grade else "",
    )


def _block_out(db: Session, b: StudyBlock) -> schemas.StudyBlockOut:
    a = db.get(Assessment, b.assessment_id) if b.assessment_id else None
    return schemas.StudyBlockOut(
        id=b.id,
        assessment_id=b.assessment_id,
        assessment_title=a.title if a else None,
        start_at=b.start_at,
        end_at=b.end_at,
        status=b.status,
        locked=b.locked,
    )


# Feature F15 / FR-15 — Cross-Course Workload Balancing (Owner: Member 3)
def _swap_out(r: DeadlineChangeRequest) -> schemas.SwapOut:
    return schemas.SwapOut.model_validate(r, from_attributes=True)


def _te(e: TimeEntry) -> schemas.TimeEntryOut:
    return schemas.TimeEntryOut.model_validate(e, from_attributes=True)


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
def _card(c: Card) -> schemas.CardOut:
    return schemas.CardOut.model_validate(c, from_attributes=True)


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
def _board(db: Session, p: Principal, b: Board) -> schemas.BoardOut:
    cards = list(db.scalars(select(Card).where(Card.board_id == b.id).order_by(Card.position)))
    members = db.scalars(
        select(User)
        .join(BoardMember, BoardMember.user_id == User.id)
        .where(BoardMember.board_id == b.id)
        .order_by(User.full_name)
    )
    return schemas.BoardOut(
        id=b.id,
        section_id=b.section_id,
        assessment_id=b.assessment_id,
        name=b.name,
        role_requirements=list(b.role_requirements or []),
        members=[
            schemas.MemberOut(
                id=u.id,
                full_name=u.full_name,
                role=db.scalar(
                    select(BoardMember.role).where(BoardMember.board_id == b.id, BoardMember.user_id == u.id)
                )
                or "Member",
            )
            for u in members
        ],
        columns=[
            schemas.ColumnOut(
                id=c.id, name=c.name, position=c.position, cards=[_card(x) for x in cards if x.column_id == c.id]
            )
            for c in b.columns
        ],
        can_manage=permissions.can_manage(db, p, b),
    )


def _posts(db: Session, t: DiscussionThread, moderator: bool) -> list[schemas.PostOut]:
    rows = db.execute(
        select(DiscussionPost, User.full_name)
        .join(User, User.id == DiscussionPost.author_id)
        .where(DiscussionPost.thread_id == t.id)
        .order_by(DiscussionPost.created_at)
    ).all()
    return [
        schemas.PostOut(
            id=x.id,
            parent_id=x.parent_id,
            author_id=x.author_id,
            author_name=name,
            body=x.body if (not x.hidden or moderator) else "This post was hidden by a moderator.",
            hidden=x.hidden,
            hidden_reason=x.hidden_reason if moderator else None,
            accepted=t.accepted_post_id == x.id,
            created_at=x.created_at,
        )
        for x, name in rows
    ]


# When a user holds several roles, open the most specific dashboard first.
PRIORITY = [
    "admin",
    "registrar",
    "department_head",
    "coordinator",
    "instructor",
    "teaching_assistant",
    "advisor",
    "support",
    "parent",
    "student",
]


def _name(db: Session, uid: uuid.UUID | None) -> str | None:
    if uid is None:
        return None
    u = db.get(User, uid)
    return u.full_name if u else None


def _support_out(db: Session, p: Principal, t: SupportTicket, with_events: bool = True) -> schemas.TicketOut:
    names: dict[uuid.UUID | None, str | None] = {}

    def nm(uid: uuid.UUID | None) -> str | None:
        if uid not in names:
            names[uid] = _name(db, uid)
        return names[uid]

    return schemas.TicketOut(
        id=t.id,
        subject=t.subject,
        description=t.description,
        category=t.category,
        priority=t.priority,
        status=t.status,
        requester_id=t.requester_id,
        requester_name=nm(t.requester_id),
        assignee_id=t.assignee_id,
        assignee_name=nm(t.assignee_id),
        extension_id=t.extension_id,
        created_at=t.created_at,
        updated_at=t.updated_at,
        resolved_at=t.resolved_at,
        version=t.version,
        events=[
            schemas.TicketEventOut(
                id=e.id,
                kind=e.kind,
                body=e.body,
                from_value=e.from_value,
                to_value=e.to_value,
                internal=e.internal,
                actor_id=e.actor_id,
                actor_name=nm(e.actor_id),
                created_at=e.created_at,
            )
            for e in support.visible_events(p, t)
        ]
        if with_events
        else [],
    )


def _link_out(db: Session, link: GuardianLink) -> schemas.GuardianLinkOut:
    g, s = db.get(User, link.guardian_id), db.get(User, link.student_id)
    return schemas.GuardianLinkOut(
        id=link.id,
        guardian_id=link.guardian_id,
        guardian_name=g.full_name if g else "",
        student_id=link.student_id,
        student_name=s.full_name if s else "",
        status=link.status,
        student_consented_at=link.student_consented_at,
        verified_at=link.verified_at,
        permitted_fields=link.permitted_fields,
        notify=link.notify,
    )


def _key_out(k: RegistrationKey) -> schemas.RegistrationKeyOut:
    now = utcnow()
    status = (
        "revoked"
        if k.revoked_at
        else "expired"
        if k.expires_at <= now
        else "used up"
        if k.uses >= k.max_uses
        else "active"
    )
    return schemas.RegistrationKeyOut(
        id=k.id,
        role_key=k.role_key,
        scope_type=k.scope_type,
        scope_id=k.scope_id,
        label=k.label,
        key_hint=k.key_hint,
        max_uses=k.max_uses,
        uses=k.uses,
        expires_at=k.expires_at,
        revoked_at=k.revoked_at,
        created_at=k.created_at,
        status=status,
    )


def _invite_out(i: GuardianInvite) -> schemas.GuardianInviteOut:
    now = utcnow()
    status = "used" if i.used_at else "revoked" if i.revoked_at else "expired" if i.expires_at <= now else "active"
    return schemas.GuardianInviteOut(
        id=i.id,
        code_hint=i.code_hint,
        permitted_fields=i.permitted_fields,
        notify=i.notify,
        expires_at=i.expires_at,
        used_at=i.used_at,
        revoked_at=i.revoked_at,
        status=status,
    )


def _mv(mv: ModelVersion) -> schemas.ModelVersionOut:
    return schemas.ModelVersionOut(**ml_models.version_summary(mv))


def _heatmap_out(
    db: Session, p: Principal, section_ids: list[uuid.UUID], weeks: int, start: date | None
) -> schemas.CohortHeatmap:
    tz = queries.institution_timezone(db, p.institution_id)
    return schemas.CohortHeatmap(
        **workload.cohort_heatmap(db, section_ids, weeks, start or utcnow().date(), tz, p.institution_id)
    )


def _personal_models_out(db: Session, p: Principal, refresh: bool) -> list[schemas.PersonalModelOut]:
    kinds = [k for r, k in constants.PERSONAL_FOR_ROLE.items() if r in p.role_keys]
    out = [
        schemas.PersonalModelOut(**ml_models.personal_out(ml_models.personal_model(db, p.user, k, refresh=refresh)))
        for k in kinds
    ]
    db.commit()
    return out


def _announcement_out(a: Announcement, now: datetime) -> schemas.AnnouncementOut:
    return schemas.AnnouncementOut(
        id=a.id,
        scope_type=a.scope_type,
        scope_id=a.scope_id,
        title=a.title,
        body=a.body,
        pinned=a.pinned,
        publish_at=a.publish_at,
        author_id=a.author_id,
        scheduled=a.publish_at > now,
    )


def _grant_out(g: UserRole) -> schemas.GrantOut:
    return schemas.GrantOut(
        id=g.id,
        role_key=g.role.key,
        role_name=g.role.name,
        scope_type=g.scope_type,
        scope_id=g.scope_id,
        granted_capabilities=g.granted_capabilities,
    )


def _course_out(c: Course, sections: list[schemas.SectionOut]) -> schemas.CourseOut:
    return schemas.CourseOut(
        id=c.id,
        code=c.code,
        title=c.title,
        credits=float(c.credits),
        department_id=c.department_id,
        term_id=c.term_id,
        status=c.status,
        sections=sections,
    )


def _thread_out(t: DiscussionThread) -> schemas.ThreadOut:
    return schemas.ThreadOut(
        id=t.id,
        assessment_id=t.assessment_id,
        author_id=t.author_id,
        title=t.title,
        body=t.body,
        accepted_post_id=t.accepted_post_id,
        created_at=t.created_at,
    )
