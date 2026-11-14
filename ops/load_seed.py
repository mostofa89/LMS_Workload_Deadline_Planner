"""Synthetic NON-PRODUCTION data for load testing.

Profile (scaled-down slice of the stated target; see docs/deployment.md):
  2,000 students, 60 sections (6 per student), 10 assessments per section,
  spread over 10 weeks. Run against an empty database:
    LMS_DATABASE_URL=... python ops/load_seed.py
"""

from __future__ import annotations

import random
import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.models import models  # noqa: E402,F401
from app.utils import utcnow  # noqa: E402
from app.database import session_factory  # noqa: E402
from app.security import hash_password  # noqa: E402
from app.controllers.controllers import ensure_system_roles  # noqa: E402
from app.models.models import (  # noqa: E402
    Assessment,
    Course,
    Department,
    Enrollment,
    Institution,
    Section,
    Term,
    User,
    UserPreferences,
    UserRole,
)

N_STUDENTS, N_SECTIONS, PER_STUDENT, PER_SECTION = 2000, 60, 6, 10


def main() -> None:
    rnd = random.Random(7)
    db = session_factory()()
    roles = ensure_system_roles(db)
    inst = Institution(name="Load University (non-production)", slug="load-u", timezone="Asia/Dhaka")
    db.add(inst)
    db.flush()
    dept = Department(institution_id=inst.id, code="LD", name="Load")
    term = Term(
        institution_id=inst.id,
        code="L1",
        name="Load term",
        start_date=date.today() - timedelta(days=30),
        end_date=date.today() + timedelta(days=90),
    )
    db.add_all([dept, term])
    db.flush()
    sections = []
    for i in range(N_SECTIONS):
        c = Course(
            institution_id=inst.id, department_id=dept.id, term_id=term.id, code=f"LD{i:03d}", title=f"Course {i}"
        )
        db.add(c)
        db.flush()
        s = Section(
            course_id=c.id, code="01", schedule=[{"weekday": i % 5, "start": "10:00", "end": "11:30", "room": ""}]
        )
        db.add(s)
        sections.append(s)
    db.flush()
    now = utcnow()
    for s in sections:
        for k in range(PER_SECTION):
            db.add(
                Assessment(
                    institution_id=inst.id,
                    section_id=s.id,
                    kind=rnd.choice(["assignment", "quiz", "lab", "project", "exam"]),
                    title=f"Item {k}",
                    due_at=now + timedelta(days=rnd.randint(-20, 50), hours=rnd.randint(0, 23)),
                    weight=rnd.choice([5, 10, 15, 20]),
                    estimated_effort_hours=rnd.choice([2, 4, 6, 10]),
                    state="published",
                    published_at=now,
                )
            )
    pw = hash_password("Load-password-2026!")
    for n in range(N_STUDENTS):
        u = User(
            institution_id=inst.id,
            email=f"load{n}@load.example.edu",
            full_name=f"Load {n}",
            password_hash=pw,
            timezone="Asia/Dhaka",
        )
        db.add(u)
        db.flush()
        db.add(UserPreferences(user_id=u.id))
        db.add(UserRole(user_id=u.id, role_id=roles["student"].id, scope_type="self"))
        for s in rnd.sample(sections, PER_STUDENT):
            db.add(Enrollment(section_id=s.id, student_id=u.id))
        if n % 500 == 0:
            db.flush()
    db.commit()
    print(f"seeded {N_STUDENTS} students, {N_SECTIONS} sections, {N_SECTIONS * PER_SECTION} assessments")


if __name__ == "__main__":
    main()
