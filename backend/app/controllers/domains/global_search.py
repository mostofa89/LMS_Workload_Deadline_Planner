"""Global search (F30)."""

# Global search across what the caller may already see.
#
# Scope rules mirror the list endpoints: students search their enrolled
# courses and published assessments; staff search sections in scope; people
# search is limited to user managers and support staff (and is audited for
# support). LIKE metacharacters in the query are escaped.

from __future__ import annotations

from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.controllers.constants import (
    PER_TYPE,
)
from app.controllers.controllers import record
from app.controllers.permissions import (
    Principal,
)
from app.controllers.queries import (
    _visible_sections,
    join_section_course,
)
from app.models.models import (
    Assessment,
    Course,
    Section,
    User,
)
from app.utils import (
    escape_like,
)


# Feature F30 / FR-30 — Global Search [extra feature, no owner in the team table]
def search(db: Session, p: Principal, q: str) -> list[dict[str, Any]]:
    term = f"%{escape_like(q.strip())}%"
    secs, is_staff = _visible_sections(db, p)
    hits: list[dict[str, Any]] = []
    if secs:
        for c, s in db.execute(
            select(Course, Section)
            .join(Section, Section.course_id == Course.id)
            .where(
                Section.id.in_(secs),
                or_(Course.code.ilike(term, escape="\\"), Course.title.ilike(term, escape="\\")),
            )
            .limit(PER_TYPE)
        ):
            hits.append({"type": "course", "id": s.id, "title": f"{c.code} {c.title}", "subtitle": f"Section {s.code}"})
        stmt = (
            join_section_course(select(Assessment, Course.code))
            .where(Assessment.section_id.in_(secs), Assessment.title.ilike(term, escape="\\"))
            .order_by(Assessment.due_at.desc())
            .limit(PER_TYPE)
        )
        if not is_staff:
            stmt = stmt.where(Assessment.state == "published")
        for a, code in db.execute(stmt):
            hits.append(
                {"type": "assessment", "id": a.id, "title": a.title, "subtitle": f"{code} · {a.kind}", "at": a.due_at}
            )
    if p.has("user.manage") or p.has("support.read"):
        users = list(
            db.scalars(
                select(User)
                .where(
                    User.institution_id == p.institution_id,
                    or_(User.full_name.ilike(term, escape="\\"), User.email.ilike(term, escape="\\")),
                )
                .limit(PER_TYPE)
            )
        )
        hits += [{"type": "user", "id": u.id, "title": u.full_name, "subtitle": u.email} for u in users]
        if users and not p.has("user.manage"):
            record(
                db,
                "read.user_search",
                category="read",
                actor_id=p.id,
                institution_id=p.institution_id,
                ip=p.ip,
                summary="Support global search matched users",
                meta={"q_len": len(q), "results": len(users)},
            )
    return hits
