"""CFG-TEST-*, TPL-TEST-*, RISK-SCOPE-TEST-*: system configuration from the web UI (F25), notification
templates, terms and holidays (F4/F25), and the department-head aggregate-only risk scope (F22)."""

from __future__ import annotations

from datetime import date

from sqlalchemy import select

from app.models import AuditEvent, InstitutionSetting, Term
from controllers import controller_support

API = "/api/v1"


def audits(db, action):  # type: ignore[no-untyped-def]
    return list(db.scalars(select(AuditEvent).where(AuditEvent.action == action).order_by(AuditEvent.at)))


# CFG-TEST-002 terms and holidays: registrar/admin manage them, everyone else is refused, changes are audited
def test_terms_and_holidays_are_managed_and_audited(client, world, db):
    h = world.h(world.registrar)
    r = client.post(
        f"{API}/terms",
        headers=h,
        json={"code": "S27", "name": "Spring 2027", "start_date": "2027-02-01", "end_date": "2027-06-10"},
    )
    assert r.status_code == 201, r.text
    tid = r.json()["id"]
    # Duplicate code and inverted dates are refused.
    dup = client.post(
        f"{API}/terms",
        headers=h,
        json={"code": "S27", "name": "Dup", "start_date": "2027-02-01", "end_date": "2027-06-10"},
    )
    assert dup.status_code == 409
    bad = client.post(
        f"{API}/terms",
        headers=h,
        json={"code": "X1", "name": "Bad", "start_date": "2027-06-10", "end_date": "2027-02-01"},
    )
    assert bad.status_code == 422
    # Update records before/after.
    r = client.patch(f"{API}/terms/{tid}", headers=h, json={"name": "Spring term 2027"})
    assert r.status_code == 200 and r.json()["name"] == "Spring term 2027"
    ev = audits(db, "academic.term_updated")[-1]
    assert ev.meta["before"] == {"name": "Spring 2027"} and ev.meta["after"] == {"name": "Spring term 2027"}
    assert client.patch(f"{API}/terms/{tid}", headers=h, json={"end_date": "2027-01-01"}).status_code == 422
    # Students, instructors and other institutions can't change terms.
    body = {"code": "Z9", "name": "Nope", "start_date": "2027-02-01", "end_date": "2027-03-01"}
    assert client.post(f"{API}/terms", headers=world.h(world.student), json=body).status_code == 403
    assert client.post(f"{API}/terms", headers=world.h(world.instructor), json=body).status_code == 403
    assert client.patch(f"{API}/terms/{tid}", headers=world.h(world.foreign), json={"name": "x"}).status_code == 404
    # Holidays: add, duplicate day refused, delete; all audited.
    r = client.post(f"{API}/holidays", headers=h, json={"day": "2027-03-26", "name": "Independence Day"})
    assert r.status_code == 201
    hid = r.json()["id"]
    assert client.post(f"{API}/holidays", headers=h, json={"day": "2027-03-26", "name": "Again"}).status_code == 409
    assert client.delete(f"{API}/holidays/{hid}", headers=world.h(world.student)).status_code == 403
    assert client.delete(f"{API}/holidays/{hid}", headers=world.h(world.foreign)).status_code == 404
    assert client.delete(f"{API}/holidays/{hid}", headers=h).status_code == 204
    assert audits(db, "config.holiday_added") and audits(db, "config.holiday_removed")
    # The screen route reports the computed status and ids the UI needs to edit.
    ui = client.get(f"{API}/app/terms", headers=h).json()
    row = next(t for t in ui["terms"] if t["id"] == tid)
    assert row["status"] in ("upcoming", "current", "past") and row["code"] == "S27"
    # Archive makes the term read-only.
    assert client.post(f"{API}/terms/{tid}/archive", headers=h).json()["status"] == "archived"
    assert client.patch(f"{API}/terms/{tid}", headers=h, json={"name": "late edit"}).status_code == 409
    assert db.get(Term, world.term.id).status == "active"  # other terms untouched


# CFG-TEST-003 a threshold changed on the Configuration screen is validated and audited with before/after
def test_ui_threshold_change_is_audited(client, world, db):
    h = world.h(world.admin)
    r = client.post(f"{API}/app/system-thresholds/clash-window", headers=h, json={"value": "36"})
    assert r.status_code == 200 and r.json()["value"] == "36"
    ev = audits(db, "config.setting_changed")[-1]
    assert ev.target_id == "clash.window_hours" and ev.meta == {"before": 24, "after": 36}
    assert ev.actor_id == world.admin.id
    assert controller_support.get_setting(db, world.inst.id, "clash.window_hours") == 36
    assert client.post(f"{API}/app/system-thresholds/clash-window", headers=h, json={"value": "abc"}).status_code == 422
    assert (
        client.post(
            f"{API}/app/system-thresholds/clash-window", headers=world.h(world.instructor), json={"value": "1"}
        ).status_code
        == 403
    )


# CFG-TEST-004 every setting can be edited and reset to its default; reset is audited; admins only
def test_settings_edit_and_reset(client, world, db):
    h = world.h(world.admin)
    keys = {s["key"] for s in client.get(f"{API}/admin/settings", headers=h).json()}
    assert {"reminders.offsets_minutes", "calendar.weekend_days", "studyplan.buffer_hours"} <= keys
    r = client.put(f"{API}/admin/settings/reminders.offsets_minutes", headers=h, json={"value": [2880, 60]})
    assert r.status_code == 200 and r.json()["overridden"] is True
    assert (
        client.put(f"{API}/admin/settings/reminders.offsets_minutes", headers=h, json={"value": "soon"}).status_code
        == 422
    )
    assert (
        client.delete(f"{API}/admin/settings/reminders.offsets_minutes", headers=world.h(world.registrar)).status_code
        == 403
    )
    r = client.delete(f"{API}/admin/settings/reminders.offsets_minutes", headers=h)
    assert r.status_code == 200 and r.json()["overridden"] is False and r.json()["value"] == [10080, 4320, 1440, 120]
    ev = audits(db, "config.setting_reset")[-1]
    assert ev.meta == {"before": [2880, 60], "after": [10080, 4320, 1440, 120]}
    assert controller_support.get_setting(db, world.inst.id, "reminders.offsets_minutes") == [10080, 4320, 1440, 120]
    assert client.delete(f"{API}/admin/settings/no.such.key", headers=h).status_code == 404
    # Resetting an untouched setting is a no-op (no audit noise).
    n = len(audits(db, "config.setting_reset"))
    assert client.delete(f"{API}/admin/settings/studyplan.buffer_hours", headers=h).status_code == 200
    assert len(audits(db, "config.setting_reset")) == n


# TPL-TEST-001 administrators customise a notification template; it is validated, audited and used
def test_notification_template_override(client, world, db):
    h = world.h(world.admin)
    rows = client.get(f"{API}/app/notification-templates", headers=h).json()
    grade = next(t for t in rows if t["kind"] == "grade_posted")
    assert grade["customized"] is False and not grade["locked"] and {"title", "course"} <= set(grade["placeholders"])
    assert next(t for t in rows if t["kind"] == "password_reset")["locked"] is True
    r = client.put(
        f"{API}/app/notification-templates/grade_posted",
        headers=h,
        json={"title": "Feedback ready: {title}", "body": "Your {course} feedback for {title} is ready."},
    )
    assert r.status_code == 200, r.text
    assert r.json()["customized"] is True and r.json()["title"] == "Feedback ready: {title}"
    # Only the changed fields are stored; "why" keeps the release wording.
    stored = controller_support.get_setting(db, world.inst.id, "notifications.templates")
    assert set(stored["grade_posted"]) == {"title", "body"}
    ev = audits(db, "config.template_updated")[-1]
    assert (
        ev.meta["before"]["title"] == "Grade posted for {title}"
        and ev.meta["after"]["title"] == "Feedback ready: {title}"
    )
    # The override is used for this institution's users only.
    n = controller_support.notify(db, world.student, "grade_posted", {"title": "Lab 1", "course": "CSE470"})
    assert n is not None and n.title == "Feedback ready: Lab 1" and "CSE470 feedback" in n.body
    foreign = controller_support.notify(db, world.foreign, "grade_posted", {"title": "Lab 1", "course": "X"})
    assert foreign is not None and foreign.title == "Grade posted for Lab 1"
    # Reset brings the release wording back and is audited.
    r = client.delete(f"{API}/app/notification-templates/grade_posted", headers=h)
    assert r.status_code == 200 and r.json()["customized"] is False
    assert audits(db, "config.template_reset")
    assert (
        db.scalar(
            select(InstitutionSetting).where(
                InstitutionSetting.institution_id == world.inst.id, InstitutionSetting.key == "notifications.templates"
            )
        )
        is None
    )


# TPL-TEST-002 invalid templates and security templates are refused; non-administrators are refused
def test_notification_template_validation(client, world, db):
    h = world.h(world.admin)
    put = lambda kind, body, hh=h: client.put(f"{API}/app/notification-templates/{kind}", headers=hh, json=body)  # noqa: E731
    r = put("grade_posted", {"title": "Grade for {student_password}"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "INVALID_TEMPLATE"
    assert "student_password" in r.json()["error"]["details"]["unknown"]
    assert put("grade_posted", {"title": "Bad {title!r}"}).status_code == 422
    assert put("grade_posted", {"title": "Unclosed {title"}).status_code == 422
    assert put("grade_posted", {"title": "   "}).status_code == 422
    r = put("password_reset", {"body": "Click here: {link}"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "TEMPLATE_LOCKED"
    assert put("no_such_kind", {"title": "x"}).status_code == 404
    assert put("grade_posted", {"title": "x"}, world.h(world.instructor)).status_code == 403
    assert client.get(f"{API}/app/notification-templates", headers=world.h(world.student)).status_code == 403
    # The generic settings route applies the same validation.
    r = client.put(
        f"{API}/admin/settings/notifications.templates", headers=h, json={"value": {"otp_email": {"body": "hi"}}}
    )
    assert r.status_code == 422
    # Locked kinds are never overridden at render time, even if a value slipped into storage.
    out = controller_support.render("otp_email", "en", {"code": "123456"}, {"otp_email": {"body": "no code"}})
    assert "123456" in out["body"]
    assert not audits(db, "config.template_updated")


# RISK-SCOPE-TEST-001 department heads see early-warning aggregates only, never named students
def test_department_head_risk_is_aggregate_only(client, world, db):
    dh = world.h(world.dept_head)
    assert client.get(f"{API}/analytics/risk", headers=dh).status_code == 403
    r = client.get(f"{API}/app/students-at-risk", headers=dh)
    assert r.status_code == 403 and r.json()["error"]["code"] == "AGGREGATE_ONLY"
    dist = client.get(f"{API}/app/analytics/risk-distribution", headers=dh)
    assert dist.status_code == 200
    assert sum(d["count"] for d in dist.json()) == 12  # CSE sections: 12 students, above the minimum of 10
    assert all(set(d) == {"level", "count", "color"} for d in dist.json())
    # Below the minimum cohort size the aggregate is suppressed.
    db.add(InstitutionSetting(institution_id=world.inst.id, key="analytics.min_cohort_size", value=50))
    db.flush()
    db.info.pop("settings_cache", None)
    assert client.get(f"{API}/app/analytics/risk-distribution", headers=dh).json() == []
    # The department dashboard keeps its per-course counts (no names).
    perf = client.get(f"{API}/app/analytics/department", headers=dh)
    assert perf.status_code == 200
    assert all("student" not in k.lower() for row in perf.json() for k in row)
    # Instructors and advisors keep the named list.
    assert client.get(f"{API}/app/students-at-risk", headers=world.h(world.instructor)).status_code == 200
    assert client.get(f"{API}/app/students-at-risk", headers=world.h(world.advisor)).status_code == 200
    # A named risk export is refused for department heads.
    body = {
        "kind": "risk_list",
        "file_format": "xlsx",
        "date_from": str(date(2026, 9, 1)),
        "date_to": str(date(2026, 12, 1)),
    }
    assert client.post(f"{API}/reports", headers=dh, json=body).status_code == 403
