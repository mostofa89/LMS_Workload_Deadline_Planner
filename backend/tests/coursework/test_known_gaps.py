"""What these features do today although it looks wrong. Reported, not fixed: change a test here only together
with an approved fix."""

from __future__ import annotations

from app.models import GuardianLink
from tests.coursework.conftest import COMMUNITY, COURSES, DASHBOARD, REPORTS, WORK, ahead


def test_work_for_a_draft(campus, call):
    """A student can hand in, discuss and ask for more time for an assessment that isn't published."""
    from tests.coursework.test_extensions import ask, submit

    draft = campus.assessment(status="draft")
    submit(call, campus.sam, draft), ask(call, campus.sam, draft)
    call(campus.sam, "POST", f"{COMMUNITY}/assessments/{draft['id']}/threads", 201, json={"title": "When?", "body": "?"})
    call(campus.ines, "PUT", f"{WORK}/assessments/{draft['id']}/late-policy", 200, json={})
    assert ahead(0)
