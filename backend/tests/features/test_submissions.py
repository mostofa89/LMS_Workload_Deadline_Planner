"""Handing in work, late penalties, marks and files on the web pages (feature 8)."""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import select

from app.config import get_settings
from app.database import utcnow
from app.models import Notification, Submission
from tests.features.conftest import API, make_assessment


@pytest.fixture(autouse=True)
def uploads(tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "upload_dir", str(tmp_path))


def test_on_time_submission_and_grading(client, world, db):
    a = make_assessment(db, world.s1, title="Graded")
    sub = client.post(f"{API}/app/assignments/{a.id}/submit", headers=world.h(world.student), json={"note": "done"})
    assert sub.status_code == 201 and sub.json()["onTime"] is True
    queue = client.get(f"{API}/app/grading-queue", headers=world.h(world.instructor)).json()
    assert queue[0]["status"] == "ungraded" and queue[0]["canGrade"] is True
    over = client.post(
        f"{API}/app/grading-queue/{sub.json()['id']}/grade",
        headers=world.h(world.instructor),
        json={"marks": 1000, "feedback": ""},
    )
    assert over.status_code == 400
    graded = client.post(
        f"{API}/app/grading-queue/{sub.json()['id']}/grade",
        headers=world.h(world.instructor),
        json={"marks": 80, "feedback": "Good"},
    ).json()
    assert graded["marks"] == 80 and graded["adjustedMarks"] == 80
    card = client.get(f"{API}/app/assignments/{a.id}", headers=world.h(world.student)).json()
    assert card["status"] == "graded" and card["feedback"] == "Good"
    assert db.scalar(select(Notification).where(Notification.kind == "grade_posted")) is not None


def test_late_penalty_and_waiver(client, world, db):
    a = make_assessment(db, world.s1, due=utcnow() - timedelta(hours=30))
    h = world.h(world.student)
    sub = client.post(f"{API}/app/assignments/{a.id}/submit", headers=h, json={"note": "late"}).json()
    assert sub["onTime"] is False and sub["status"] == "late"
    row = db.get(Submission, sub["id"])
    assert row.late_days == 2 and row.penalty_percent == 20  # institution default: 10%/day after 15 min grace
    graded = client.post(
        f"{API}/app/grading-queue/{sub['id']}/grade",
        headers=world.h(world.instructor),
        json={"marks": 100, "feedback": ""},
    ).json()
    assert graded["adjustedMarks"] == 80
    assert (
        client.get(f"{API}/app/assessments/{a.id}/late-submissions", headers=world.h(world.instructor)).json()[0][
            "penaltyPercent"
        ]
        == 20
    )
    assert (
        client.post(
            f"{API}/submissions/{sub['id']}/waive", headers=world.h(world.ta), json={"reason": "TA tries"}
        ).status_code
        == 403
    )
    assert client.post(
        f"{API}/submissions/{sub['id']}/waive",
        headers=world.h(world.instructor),
        json={"reason": "Documented illness"},
    ).json() == {"id": sub["id"], "waived": True}
    db.refresh(row)
    assert row.grade.adjusted_score == 100


def test_no_late_policy_refuses_and_policy_is_editable(client, world, db):
    a = make_assessment(db, world.s1, due=utcnow() - timedelta(hours=1))
    r = client.put(
        f"{API}/assessments/{a.id}/late-policy",
        headers=world.h(world.coordinator),
        json={"mode": "no_late", "grace_minutes": 0},
    )
    assert r.status_code == 200 and r.json()["late_policy"]["mode"] == "no_late"
    refused = client.post(f"{API}/app/assignments/{a.id}/submit", headers=world.h(world.student), json={"note": ""})
    assert refused.status_code == 409 and refused.json()["code"] == "LATE_NOT_ACCEPTED"


def test_file_upload_and_download_permissions(client, world, db):
    h = world.h(world.student)
    up = client.post(
        f"{API}/files",
        headers=h,
        data={"purpose": "submission"},
        files={"file": ("work.pdf", b"%PDF-1.4 hello", "application/pdf")},
    )
    assert up.status_code == 201
    fid = up.json()["id"]
    bad = client.post(
        f"{API}/files",
        headers=h,
        data={"purpose": "submission"},
        files={"file": ("evil.pdf", b"MZ not a pdf", "application/pdf")},
    )
    assert bad.json()["code"] == "FILE_CONTENT_MISMATCH"
    exe = client.post(f"{API}/files", headers=h, data={"purpose": "submission"}, files={"file": ("x.exe", b"MZ", "x")})
    assert exe.json()["code"] == "FILE_TYPE_NOT_ALLOWED"
    assert client.get(f"{API}/files/{fid}", headers=world.h(world.instructor)).status_code == 404
    a = make_assessment(db, world.s1)
    client.post(f"{API}/app/assignments/{a.id}/submit", headers=h, json={"note": "", "fileId": fid})
    download = client.get(f"{API}/files/{fid}", headers=world.h(world.instructor))
    assert download.status_code == 200 and download.content == b"%PDF-1.4 hello"
    assert download.headers["content-disposition"] == 'attachment; filename="work.pdf"'
    assert download.headers["content-type"] == "application/pdf"
    assert client.get(f"{API}/files/{fid}", headers=world.h(world.instructor2)).status_code == 404


def test_upload_limits_keep_their_endpoint_specific_errors(client, world, monkeypatch):
    monkeypatch.setattr(get_settings(), "max_upload_mb", 1)
    limit = 1024 * 1024
    roster = f"{API}/sections/{world.s1.id}/enrollments/import"
    instructor = world.h(world.instructor)
    student = world.h(world.student)
    pdf = b"%PDF-1.4".ljust(limit)
    csv = b"email\nstudent.00@campus-test.edu\n".ljust(limit, b"\n")
    for url, headers, data, name, content, mime, status, message in (
        (roster, instructor, {}, "roster.csv", csv, "text/csv", 200, "Keep roster files under 1 MB."),
        (f"{API}/files", student, {"purpose": "submission"}, "work.pdf", pdf, "application/pdf", 201,
         "Files must be under 1 MB."),
    ):
        allowed = client.post(url, headers=headers, data=data, files={"file": (name, content, mime)})
        assert allowed.status_code == status
        refused = client.post(url, headers=headers, data=data, files={"file": (name, content + b"x", mime)})
        assert refused.status_code == 400
        assert refused.json() == {"code": "FILE_TOO_LARGE", "error": message}


def test_both_addresses_follow_the_policy(client, world, db):
    a = make_assessment(db, world.s1, due=utcnow() - timedelta(hours=1))
    client.put(f"{API}/assessments/{a.id}/late-policy", headers=world.h(world.instructor), json={"mode": "no_late"})
    old = f"{API}/academics/assessments/{a.id}"
    work = {"submission_text": "Late"}
    assert client.post(f"{old}/submissions", headers=world.h(world.student), json=work).status_code == 400
    client.put(f"{old}/late-policy", headers=world.h(world.instructor),
               json={"penalty_percent_per_day": 5, "grace_minutes": 5000, "hard_cutoff_hours": 200.5})
    shown = client.get(f"{API}/assessments/{a.id}", headers=world.h(world.instructor)).json()["late_policy"]
    assert (shown["mode"], shown["percent_per_day"], shown["grace_minutes"]) == ("per_day", 5, 5000)
    assert client.post(f"{old}/submissions", headers=world.h(world.student), json=work).status_code == 201
    (row,) = client.get(f"{API}/app/grading-queue", headers=world.h(world.instructor)).json()
    assert (row["late"], row["note"]) == (False, "Late")


def test_another_institution_reaches_no_work(client, world, db):
    a = make_assessment(db, world.s1)
    path = f"{API}/app/assignments/{a.id}/submit"
    sub = client.post(path, headers=world.h(world.student), json={"note": "done"}).json()
    h = world.h(world.foreign)
    for method, path, body in (
        ("POST", path, {"note": ""}), ("POST", f"{API}/app/grading-queue/{sub['id']}/grade", {"marks": 1}),
        ("POST", f"{API}/submissions/{sub['id']}/waive", {"reason": "Not mine"}),
        ("PUT", f"{API}/assessments/{a.id}/late-policy", {}),
        ("GET", f"{API}/app/assessments/{a.id}/late-submissions", None),
    ):
        assert client.request(method, path, headers=h, json=body).status_code == 404, path
