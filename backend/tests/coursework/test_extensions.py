"""Features 7 and 8: extension requests, late policies, submissions, grades and waivers."""

from __future__ import annotations

import uuid

import pytest

from tests.coursework.conftest import DASHBOARD, WORK, ahead, moment

REASON = "I was in hospital last week."


def ask(call, who, assessment, expected=201, days=9, reason=REASON):
    return call(who, "POST", f"{WORK}/assessments/{assessment['id']}/extensions", expected,
                json={"requested_due_at": ahead(days), "reason": reason})


def test_ask_for_an_extension(campus, call):
    essay = campus.assessment()
    request = ask(call, campus.sam, essay)
    assert {k: request[k] for k in ("assessment_id", "student_id", "reason", "status", "reviewed_by", "reviewed_at",
                                    "review_note")} == {
        "assessment_id": essay["id"], "student_id": str(campus.sam.id), "reason": REASON, "status": "pending",
        "reviewed_by": None, "reviewed_at": None, "review_note": ""}
    assert call(campus.sam, "GET", f"{WORK}/extensions/me", 200) == [request]
    assert call(campus.zoe, "GET", f"{WORK}/extensions/me", 200) == []
    assert call(campus.ines, "GET", f"{WORK}/assessments/{essay['id']}/extensions", 200) == [request]

    assert "pending" in ask(call, campus.sam, essay, 409)["error"]
    ask(call, campus.zoe, essay, 403)  # not enrolled
    ask(call, campus.sam, {"id": uuid.uuid4()}, 404)
    call(campus.sam, "GET", f"{WORK}/assessments/{essay['id']}/extensions", 403)


@pytest.mark.parametrize("days,reason,expected", [(4, REASON, 400), (9, "Too short", 422)])
def test_a_request_is_checked(campus, call, days, reason, expected):
    ask(call, campus.sam, campus.assessment(), expected, days, reason)


def test_approve_an_extension(campus, call):
    essay = campus.assessment()
    request = ask(call, campus.sam, essay)
    review = f"{WORK}/extensions/{request['id']}/review"
    call(campus.sam, "PATCH", review, 403, json={"decision": "approved"})
    call(campus.ines, "PATCH", review, 422, json={"decision": "maybe"})
    done = call(campus.ines, "PATCH", review, 200, json={"decision": "approved", "review_note": " Get well "})
    assert (done["status"], done["reviewed_by"], done["review_note"]) == ("approved", str(campus.ines.id), "Get well")
    assert "already approved" in call(campus.ines, "PATCH", review, 409, json={"decision": "rejected"})["error"]

    item = call(campus.sam, "GET", DASHBOARD, 200)
    assert item["upcoming_deadlines"] == []  # moved out of the next 7 days
    ask(call, campus.sam, essay, 400, days=8)  # must be after the new deadline
    longer = ask(call, campus.sam, essay, days=12)
    call(campus.ines, "PATCH", f"{WORK}/extensions/{longer['id']}/review", 200, json={"decision": "approved"})
    ask(call, campus.sam, essay, 400, days=11)
    assert [r["status"] for r in call(campus.sam, "GET", f"{WORK}/extensions/me", 200)] == ["approved", "approved"]


def test_reject_an_extension(campus, call):
    essay = campus.assessment()
    request = ask(call, campus.sam, essay)
    done = call(campus.admin, "PATCH", f"{WORK}/extensions/{request['id']}/review", 200, json={"decision": "rejected"})
    assert done["status"] == "rejected"
    assert [d["has_override"] for d in call(campus.sam, "GET", DASHBOARD, 200)["upcoming_deadlines"]] == [False]
    ask(call, campus.sam, essay)  # may ask again
    call(campus.ines, "PATCH", f"{WORK}/extensions/{uuid.uuid4()}/review", 404, json={"decision": "rejected"})


@pytest.mark.parametrize("role,expected", [
    ("coordinator", 200), ("admin", 200), ("advisor", 200), ("instructor", 403),
    ("teaching_assistant", 403), ("department_head", 403), ("registrar", 403), ("support", 403), ("parent", 403),
])
def test_who_manages_extensions(campus, call, account, role, expected):
    path = f"{WORK}/assessments/{campus.assessment()['id']}/extensions"
    call(account("someone", role), "GET", path, expected)


def test_an_assigned_teaching_assistant_manages_extensions(campus, call, account):
    from tests.coursework.conftest import COURSES

    helper = account("tia", "teaching_assistant")
    section = call(campus.admin, "POST", f"{COURSES}/courses/{campus.course['id']}/sections", 201,
                   json={"section_code": "B", "instructor_id": str(helper.id)})
    quiz = call(helper, "POST", f"{COURSES}/sections/{section['id']}/assessments", 201,
                json={"title": "Quiz", "due_at": ahead(5)})
    assert call(helper, "GET", f"{WORK}/assessments/{quiz['id']}/extensions", 200) == []


# ---------------------------------------------------------------- late policy


def test_a_late_policy(campus, call):
    path = f"{WORK}/assessments/{campus.assessment()['id']}/late-policy"
    first = call(campus.ines, "PUT", path, 200, json={})
    rules = ("grace_minutes", "penalty_percent_per_day", "max_penalty_percent", "hard_cutoff_hours")
    assert [first[k] for k in rules] == [0, 0, 100, None]
    values = {"grace_minutes": 30, "penalty_percent_per_day": 10, "max_penalty_percent": 50, "hard_cutoff_hours": 72}
    second = call(campus.admin, "PUT", path, 200, json=values)
    assert {k: second[k] for k in rules} == values
    assert (second["id"], second["updated_by"]) == (first["id"], str(campus.admin.id))
    for wrong in ({"grace_minutes": -1}, {"penalty_percent_per_day": 101}, {"max_penalty_percent": 101}):
        call(campus.ines, "PUT", path, 422, json=wrong)
    call(campus.sam, "PUT", path, 403, json={})


# ---------------------------------------------------------------- submissions and grades


def submit(call, who, assessment, expected=201, text="My work"):
    return call(who, "POST", f"{WORK}/assessments/{assessment['id']}/submissions", expected,
                json={"submission_text": text})


def test_submit_on_time_and_again(campus, call):
    essay = campus.assessment()
    first = submit(call, campus.sam, essay)
    assert {k: first[k] for k in ("submission_text", "raw_score", "penalty_percent", "final_score", "penalty_waived",
                                  "graded_by", "graded_at", "grading_feedback", "penalty_waiver_reason")} == {
        "submission_text": "My work", "raw_score": None, "penalty_percent": 0, "final_score": None,
        "penalty_waived": False, "graded_by": None, "graded_at": None, "grading_feedback": "",
        "penalty_waiver_reason": ""}
    second = submit(call, campus.sam, essay, text="Better work")
    assert (second["id"], second["submission_text"]) == (first["id"], "Better work")
    assert moment(second["submitted_at"]) > moment(first["submitted_at"])
    submit(call, campus.zoe, essay, 403)  # not enrolled
    submit(call, campus.sam, {"id": uuid.uuid4()}, 404)


@pytest.mark.parametrize("days_late,policy,penalty", [
    (2.5, None, 0),  # no policy, no penalty
    (2.5, {"penalty_percent_per_day": 0}, 0),
    (2.5, {"penalty_percent_per_day": 10}, 30),  # a day that has started counts
    (2.5, {"penalty_percent_per_day": 10, "max_penalty_percent": 25}, 25),
    (0.5, {"penalty_percent_per_day": 10, "grace_minutes": 1440}, 0),
    (1.5, {"penalty_percent_per_day": 10, "grace_minutes": 1440}, 10),
    (2.5, {"penalty_percent_per_day": 10, "hard_cutoff_hours": 72}, 30),
    (2.5, {"penalty_percent_per_day": 10, "hard_cutoff_hours": 48}, "closed"),
])
def test_late_work(campus, call, days_late, policy, penalty):
    essay = campus.assessment(due=-days_late)
    if policy is not None:
        call(campus.ines, "PUT", f"{WORK}/assessments/{essay['id']}/late-policy", 200, json=policy)
    if penalty == "closed":
        assert "closed" in submit(call, campus.sam, essay, 400)["error"]
    else:
        assert submit(call, campus.sam, essay)["penalty_percent"] == penalty


def test_an_extension_removes_the_penalty(campus, call):
    essay = campus.assessment(due=-2.5)
    call(campus.ines, "PUT", f"{WORK}/assessments/{essay['id']}/late-policy", 200, json={"penalty_percent_per_day": 10})
    request = ask(call, campus.sam, essay, days=1)
    call(campus.ines, "PATCH", f"{WORK}/extensions/{request['id']}/review", 200, json={"decision": "approved"})
    assert submit(call, campus.sam, essay)["penalty_percent"] == 0


def test_grade_waive_and_grade_again(campus, call):
    essay = campus.assessment(due=-1.5)
    call(campus.ines, "PUT", f"{WORK}/assessments/{essay['id']}/late-policy", 200, json={"penalty_percent_per_day": 10})
    work = f"{WORK}/submissions/{submit(call, campus.sam, essay)['id']}"

    graded = call(campus.ines, "PATCH", f"{work}/grade", 200, json={"raw_score": 85.5, "feedback": " Good "})
    assert (graded["raw_score"], graded["penalty_percent"], graded["final_score"], graded["grading_feedback"],
            graded["graded_by"]) == (85.5, 20, 68.4, "Good", str(campus.ines.id))
    assert graded["graded_at"]
    assert submit(call, campus.sam, essay, text="Again")["final_score"] == 68.4  # keeps its grade

    waived = call(campus.ines, "PATCH", f"{work}/waive-penalty", 200, json={"reason": " Ill that week "})
    assert (waived["penalty_waived"], waived["penalty_percent"], waived["final_score"],
            waived["penalty_waiver_reason"]) == (True, 0, 85.5, "Ill that week")
    assert submit(call, campus.sam, essay)["penalty_percent"] == 0  # stays waived
    assert call(campus.ines, "PATCH", f"{work}/grade", 200, json={"raw_score": 90})["final_score"] == 90

    for path, body in ((f"{work}/grade", {"raw_score": 100}), (f"{work}/waive-penalty", {"reason": "Please?"})):
        call(campus.sam, "PATCH", path, 403, json=body)
    call(campus.ines, "PATCH", f"{work}/grade", 422, json={"raw_score": -1})
    call(campus.ines, "PATCH", f"{work}/waive-penalty", 422, json={"reason": "No"})
    call(campus.ines, "PATCH", f"{WORK}/submissions/{uuid.uuid4()}/grade", 404, json={"raw_score": 1})
    call(campus.ines, "PATCH", f"{WORK}/submissions/{uuid.uuid4()}/waive-penalty", 404, json={"reason": "Please?"})


def test_waive_before_grading(campus, call):
    work = f"{WORK}/submissions/{submit(call, campus.sam, campus.assessment())['id']}"
    assert call(campus.ines, "PATCH", f"{work}/waive-penalty", 200, json={"reason": "Agreed"})["final_score"] is None
