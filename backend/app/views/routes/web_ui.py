"""Screen routes under /app: each returns the JSON one WorkloadHub screen renders (see
frontend/src/lib/api-remote.ts). Business rules live in the domain modules; these only parse and delegate."""

from __future__ import annotations

import uuid
from typing import Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app import middleware, worker
from app.config import get_settings
from app.controllers import (
    actions,
    formatting,
)
from app.controllers.domains import (
    access_control,
    advising,
    analytics,
    assessments,
    audit_config,
    balancing,
    clashes,
    courses,
    deadline_calendar,
    discussions,
    exams,
    extensions,
    grading,
    identity,
    ml_insights,
    ml_models,
    notifications,
    planner,
    project_boards,
    role_dashboards,
    self_signup,
    support,
    workload,
)
from app.controllers.ml import TRAINERS
from app.controllers.permissions import (
    Principal,
)
from app.security import require
from app.utils import (
    utcnow,
)
from app.views import schemas
from app.views.dependencies import (
    DB,
    J,
    L,
    P,
)

# Thin routes over the `ui_*` controllers. Authentication is the normal Bearer access token; every
# rule (capability, scope, ownership) is enforced in the controller the route calls.
router = APIRouter(prefix="/app", tags=["web-ui"])


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
@router.post("/lessons/{lesson_id}/complete")
def ui_complete_lesson(lesson_id: uuid.UUID, body: schemas.UILessonIn, p: Principal = P, db: Session = DB) -> J:
    out = identity.ui_complete_lesson(db, p, lesson_id, body.done)
    db.commit()
    return out


# Feature F2 / FR-02 — Role-Based Access Control (Owner: Member 1)
@router.get("/users")
def ui_users(p: Principal = P, db: Session = DB) -> L:
    return access_control.ui_users(db, p)


# Feature F2 / FR-02 — Role-Based Access Control (Owner: Member 1)
@router.post("/administrators", status_code=201)
def ui_grant_admin(body: schemas.UIAdminGrantIn, p: Principal = P, db: Session = DB) -> J:
    out = access_control.ui_grant_admin(db, p, str(body.email), body.role)
    db.commit()
    return out


# Feature F2 / FR-02 — Role-Based Access Control (Owner: Member 1)
@router.delete("/administrators/{user_id}")
def ui_revoke_admin(
    user_id: uuid.UUID, role: Literal["admin", "superadmin"] = Query(...), p: Principal = P, db: Session = DB
) -> J:
    out = access_control.ui_revoke_admin(db, p, user_id, role)
    db.commit()
    return out


# Feature F2 / FR-02 — Role-Based Access Control (Owner: Member 1)
@router.get("/role-permissions")
def ui_role_permission_rows(p: Principal = P, db: Session = DB) -> L:
    return access_control.ui_role_permission_rows(db, p)


# Feature F2 / FR-02 — Role-Based Access Control (Owner: Member 1)
@router.get("/permissions/{role_key}")
def ui_role_permissions(role_key: str, p: Principal = P, db: Session = DB) -> J:
    return access_control.ui_role_permissions(db, p, role_key)


# Feature F2 / FR-02 — Role-Based Access Control (Owner: Member 1)
@router.put("/permissions/{role_key}")
def ui_update_role_permissions(role_key: str, body: schemas.UIPermissionsIn, p: Principal = P, db: Session = DB) -> J:
    if body.reset:
        return access_control.ui_reset_role_permissions(db, p, role_key)
    out = access_control.ui_update_role_permissions(db, p, role_key, body.overrides)
    db.commit()
    return out


# Feature F3 / FR-03 — Profile and Notification Preferences (Owner: Member 1)
@router.get("/me")
def ui_me(p: Principal = P, db: Session = DB) -> J:
    actions.touch_last_active(db, p.user)
    return identity.ui_me(db, p)


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
@router.get("/courses")
def ui_courses(p: Principal = P, db: Session = DB) -> L:
    return courses.ui_courses(db, p)


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
@router.get("/course-catalog")
def ui_course_catalog(p: Principal = P, db: Session = DB) -> L:
    return courses.ui_course_catalog(db, p)


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
@router.post("/courses/{course_id}/enroll", status_code=201)
def ui_enroll_course(course_id: uuid.UUID, p: Principal = P, db: Session = DB) -> J:
    out = courses.ui_enroll_in_course(db, p, course_id)
    db.commit()
    return out


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
@router.get("/courses/{course_id}")
def ui_course(course_id: uuid.UUID, p: Principal = P, db: Session = DB) -> J:
    return courses.ui_course(db, p, course_id)


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
@router.get("/courses/{course_id}/modules")
def ui_course_modules(course_id: uuid.UUID, p: Principal = P, db: Session = DB) -> L:
    return courses.ui_course_modules(db, p, course_id)


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
# Feature F11 / FR-11 — Personal Workload Dashboard (Owner: Member 3)
@router.get("/workload/by-course")
def ui_workload_by_course(p: Principal = P, db: Session = DB) -> L:
    return courses.ui_workload_by_course(db, p)


# Feature F5 / FR-05 — Assessment and Deadline Creation (Owner: Member 2)
@router.get("/assignments")
def ui_assignments(p: Principal = P, db: Session = DB) -> L:
    return assessments.ui_assignments(db, p)


# Feature F5 / FR-05 — Assessment and Deadline Creation (Owner: Member 2)
@router.get("/assignments/{assessment_id}")
def ui_assignment(assessment_id: uuid.UUID, p: Principal = P, db: Session = DB) -> J:
    return assessments.ui_assignment(db, p, assessment_id)


# Feature F5 / FR-05 — Assessment and Deadline Creation (Owner: Member 2)
@router.get("/assessments")
def ui_assessments(p: Principal = P, db: Session = DB) -> L:
    return assessments.ui_assessments(db, p)


# Feature F5 / FR-05 — Assessment and Deadline Creation (Owner: Member 2)
@router.post("/assessments", status_code=201)
def ui_create_assessment(body: schemas.UIAssessmentIn, p: Principal = P, db: Session = DB) -> J:
    data = body.model_dump(by_alias=True, mode="json")
    return assessments.ui_create_assessment(db, p, data)


# Feature F6 / FR-06 — Unified Deadline Calendar (Owner: Member 2)
@router.get("/calendar-events")
def ui_calendar(p: Principal = P, db: Session = DB) -> L:
    return deadline_calendar.ui_calendar(db, p)


# Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)
@router.get("/extensions")
def ui_extensions(p: Principal = P, db: Session = DB) -> L:
    return extensions.ui_extensions(db, p)


# Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)
@router.post("/extensions", status_code=201)
def ui_create_extension(body: schemas.UIExtensionIn, p: Principal = P, db: Session = DB) -> J:
    out = extensions.ui_create_extension(db, p, body.assignment_id, body.reason, body.requested_deadline, body.file_ids)
    db.commit()
    return out


# Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)
@router.post("/extensions/{request_id}/review")
def ui_review_extension(
    request_id: uuid.UUID, body: schemas.UIExtensionReviewIn, p: Principal = P, db: Session = DB
) -> J:
    out = extensions.ui_review_extension(db, p, request_id, body.decision, body.comment, body.approved_deadline)
    db.commit()
    return out


# Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)
@router.post("/extensions/{request_id}/withdraw")
def ui_withdraw_extension(request_id: uuid.UUID, p: Principal = P, db: Session = DB) -> J:
    out = extensions.ui_withdraw_extension(db, p, request_id)
    db.commit()
    return out


# Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)
# Feature F29 / FR-29 — Advising and Interventions [extra feature, no owner in the team table]
@router.get("/advisees/extensions")
def ui_advisee_extensions(p: Principal = P, db: Session = DB) -> L:
    return extensions.ui_advisee_extensions(db, p)


# Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)
@router.post("/extensions/{rid}/advise")
def ui_extension_advise(rid: uuid.UUID, body: schemas.ExtensionReviewIn, p: Principal = P, db: Session = DB) -> J:
    """F7 — same as POST /extensions/{rid}/advise, in the web UI's shape."""
    out = extensions.ui_advise_extension(db, p, rid, body.recommendation, body.comment)
    db.commit()
    return out


# Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)
@router.get("/support/disputes")
def ui_support_disputes(p: Principal = P, db: Session = DB) -> L:
    """F7 — disputed extension decisions the Help Desk can review."""
    out = extensions.ui_support_disputes(db, p)
    actions.record_disputes_viewed(db, p, len(out))
    db.commit()
    return out


# Feature F8 / FR-08 — Late Submission Policies (Owner: Member 2)
@router.post("/assignments/{assessment_id}/submit", status_code=201)
def ui_submit(assessment_id: uuid.UUID, body: schemas.UISubmitIn, p: Principal = P, db: Session = DB) -> J:
    out = grading.ui_submit(db, p, assessment_id, body.note, body.file_id)
    db.commit()
    return out


# Feature F8 / FR-08 — Late Submission Policies (Owner: Member 2)
@router.get("/submissions")
def ui_submissions(p: Principal = P, db: Session = DB) -> L:
    return grading.ui_submissions(db, p)


# Feature F8 / FR-08 — Late Submission Policies (Owner: Member 2)
@router.get("/grading-queue")
def ui_grading_queue(p: Principal = P, db: Session = DB) -> L:
    return grading.ui_grading_queue(db, p)


# Feature F8 / FR-08 — Late Submission Policies (Owner: Member 2)
@router.post("/grading-queue/{submission_id}/grade")
def ui_grade(submission_id: uuid.UUID, body: schemas.UIGradeIn, p: Principal = P, db: Session = DB) -> J:
    return grading.ui_grade(db, p, submission_id, body.marks, body.feedback)


# Feature F8 / FR-08 — Late Submission Policies (Owner: Member 2)
@router.get("/assessments/{assessment_id}/late-submissions")
def ui_late_submissions(assessment_id: uuid.UUID, p: Principal = P, db: Session = DB) -> L:
    """F8 — late submissions with their penalty, for staff who may waive."""
    return grading.ui_late_submissions(db, p, assessment_id)


# Feature F11 / FR-11 — Personal Workload Dashboard (Owner: Member 3)
@router.get("/workload/cells")
def ui_workload_cells(p: Principal = P, db: Session = DB) -> L:
    return workload.ui_workload_cells(db, p)


# Feature F11 / FR-11 — Personal Workload Dashboard (Owner: Member 3)
@router.get("/parent/summary")
def ui_parent_summary(p: Principal = P, db: Session = DB) -> J:
    out = workload.ui_parent_summary_audited(db, p)
    db.commit()
    return out


# Feature F12 / FR-12 — Weekly Workload Heatmap (Owner: Member 3)
@router.get("/workload/calendar")
def ui_workload_calendar(
    month: str | None = Query(default=None, max_length=7), p: Principal = P, db: Session = DB
) -> J:
    """Day-by-day workload for one calendar month (`month=YYYY-MM`, the current month by default)."""
    return workload.ui_workload_calendar(db, p, month)


# Feature F12 / FR-12 — Weekly Workload Heatmap (Owner: Member 3)
@router.get("/workload/week")
def ui_workload_week(week: str | None = Query(default=None, max_length=10), p: Principal = P, db: Session = DB) -> J:
    """Course x weekday study hours and deadlines for one week (`week=YYYY-MM-DD`, this week by default)."""
    return workload.ui_workload_week(db, p, week)


# Feature F12 / FR-12 — Weekly Workload Heatmap (Owner: Member 3)
@router.get("/workload/monthly")
def ui_workload_monthly(p: Principal = P, db: Session = DB) -> J:
    return workload.ui_workload_monthly(db, p)


# Feature F12 / FR-12 — Weekly Workload Heatmap (Owner: Member 3)
@router.get("/coordinator/calendar")
def ui_coordinator_calendar(
    month: str | None = Query(default=None, max_length=7), p: Principal = P, db: Session = DB
) -> J:
    """Day-by-day deadlines of the coordinated courses for one calendar month (`month=YYYY-MM`)."""
    return workload.ui_coordinator_calendar(db, p, month)


# Feature F12 / FR-12 — Weekly Workload Heatmap (Owner: Member 3)
@router.get("/coordinator/heatmap")
def ui_coordinator_heatmap(
    week: str | None = Query(default=None, max_length=10), p: Principal = P, db: Session = DB
) -> L:
    """Course x weekday deadlines for one week (`week=YYYY-MM-DD`, this week by default) plus per-month counts."""
    return workload.ui_coordinator_heatmap(db, p, week)


# Feature F13 / FR-13 — Deadline Clash and Overload Detection (Owner: Member 3)
@router.get("/workload/clashes")
def ui_clashes(p: Principal = P, db: Session = DB) -> L:
    return clashes.ui_clashes(db, p)


# Feature F14 / FR-14 — Smart Study Planner (Owner: Member 3)
@router.get("/study-blocks")
def ui_study_blocks(p: Principal = P, db: Session = DB) -> L:
    return planner.ui_study_blocks(db, p)


# Feature F14 / FR-14 — Smart Study Planner (Owner: Member 3)
@router.post("/study-blocks/generate")
def ui_generate_plan(p: Principal = P, db: Session = DB) -> L:
    out = planner.ui_generate_plan(db, p)
    db.commit()
    return out


# Feature F14 / FR-14 — Smart Study Planner (Owner: Member 3)
@router.post("/study-blocks/{block_id}/accept")
def ui_accept_block(block_id: uuid.UUID, p: Principal = P, db: Session = DB) -> J:
    out = planner.ui_accept_block(db, p, block_id)
    db.commit()
    return out


# Feature F14 / FR-14 — Smart Study Planner (Owner: Member 3)
@router.patch("/study-blocks/{block_id}")
def ui_move_block(block_id: uuid.UUID, body: schemas.UIBlockMoveIn, p: Principal = P, db: Session = DB) -> J:
    out = planner.ui_move_block(db, p, block_id, body.date, body.start_time, body.end_time)
    db.commit()
    return out


# Feature F14 / FR-14 — Smart Study Planner (Owner: Member 3)
@router.delete("/study-blocks/{block_id}")
def ui_delete_block(block_id: uuid.UUID, p: Principal = P, db: Session = DB) -> J:
    out = planner.ui_delete_block(db, p, block_id)
    db.commit()
    return out


# Feature F15 / FR-15 — Cross-Course Workload Balancing (Owner: Member 3)
@router.get("/instructor-workload")
def ui_instructor_workload(p: Principal = P, db: Session = DB) -> L:
    return balancing.ui_instructor_workload(db, p)


# Feature F15 / FR-15 — Cross-Course Workload Balancing (Owner: Member 3)
@router.get("/deadline-swaps")
def ui_swaps(p: Principal = P, db: Session = DB) -> L:
    return balancing.ui_swaps(db, p)


# Feature F15 / FR-15 — Cross-Course Workload Balancing (Owner: Member 3)
@router.post("/deadline-swaps/{swap_id}/review")
def ui_review_swap(swap_id: uuid.UUID, body: schemas.UISwapReviewIn, p: Principal = P, db: Session = DB) -> J:
    comment = body.comment.strip() or ("Approved." if body.decision == "approved" else "Not approved.")
    out = balancing.ui_review_swap(db, p, swap_id, body.decision, comment)
    db.commit()
    return out


# Feature F15 / FR-15 — Cross-Course Workload Balancing (Owner: Member 3)
@router.get("/coordinator/deadline-distribution")
def ui_deadline_distribution(p: Principal = P, db: Session = DB) -> L:
    return balancing.ui_deadline_distribution(db, p)


# Feature F16 / FR-16 — Time Tracking per Task (Owner: Member 3)
@router.get("/timer-sessions")
def ui_timer_sessions(p: Principal = P, db: Session = DB) -> L:
    return planner.ui_timer_sessions(db, p)


# Feature F16 / FR-16 — Time Tracking per Task (Owner: Member 3)
@router.post("/timer-sessions", status_code=201)
def ui_log_timer(body: schemas.UITimerIn, p: Principal = P, db: Session = DB) -> J:
    out = planner.ui_log_timer(db, p, body.task_id, body.minutes, body.mode, body.task_title, body.date)
    db.commit()
    return out


# Feature F16 / FR-16 — Time Tracking per Task (Owner: Member 3)
@router.get("/analytics/study-hours")
def ui_study_hours(p: Principal = P, db: Session = DB) -> L:
    return planner.ui_study_hours(db, p)


# Feature F16 / FR-16 — Time Tracking per Task (Owner: Member 3)
@router.get("/advisees/{student_id}/time-tracking")
def ui_advisee_time_tracking(
    student_id: uuid.UUID, days: int = Query(28, ge=7, le=120), p: Principal = P, db: Session = DB
) -> J:
    """F16 — an advisee's logged time vs estimates (advisor; student consent "detail"; audited)."""
    out = planner.advisee_time_tracking(db, p, student_id, days)
    db.commit()
    return out


# Feature F17 / FR-17 — Multi-Channel Reminders (Owner: Member 4)
@router.get("/notifications")
def ui_notifications(p: Principal = P, db: Session = DB) -> L:
    return notifications.ui_notifications(db, p)


# Feature F17 / FR-17 — Multi-Channel Reminders (Owner: Member 4)
@router.post("/notifications/read-all")
def ui_notifications_read_all(p: Principal = P, db: Session = DB) -> J:
    out = notifications.ui_notifications_read_all(db, p)
    db.commit()
    return out


# Feature F17 / FR-17 — Multi-Channel Reminders (Owner: Member 4)
@router.post("/notifications/{nid}/read")
def ui_notification_read(nid: uuid.UUID, p: Principal = P, db: Session = DB) -> J:
    out = notifications.ui_notification_read(db, p, nid)
    db.commit()
    return out


# Feature F17 / FR-17 — Multi-Channel Reminders (Owner: Member 4)
@router.delete("/notifications/{nid}")
def ui_notification_delete(nid: uuid.UUID, p: Principal = P, db: Session = DB) -> J:
    out = notifications.ui_notification_delete(db, p, nid)
    db.commit()
    return out


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
@router.get("/kanban/projects")
def ui_kanban_projects(p: Principal = P, db: Session = DB) -> L:
    return project_boards.ui_kanban_projects(db, p)


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
@router.get("/kanban/projects/{board_id}/chat")
def ui_project_chat(board_id: uuid.UUID, p: Principal = P, db: Session = DB) -> J:
    return project_boards.ui_project_chat(db, p, board_id)


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
@router.patch("/kanban/projects/{board_id}/roles")
def ui_project_roles(board_id: uuid.UUID, body: schemas.UIProjectRolesIn, p: Principal = P, db: Session = DB) -> J:
    out = project_boards.ui_kanban_update_roles(db, p, board_id, body.model_dump(mode="json"))
    db.commit()
    return out


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
@router.get("/project-groups")
def ui_project_groups(p: Principal = P, db: Session = DB) -> L:
    """Group projects the caller staffs, with their groups and unplaced students (empty for students)."""
    return project_boards.ui_project_groups(db, p)


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
@router.post("/project-groups/{assessment_id}/assign")
def ui_assign_project_groups(
    assessment_id: uuid.UUID, body: schemas.UIGroupAssignIn, p: Principal = P, db: Session = DB
) -> J:
    """Places every enrolled student without a group into one, at random and evenly."""
    out = project_boards.ui_assign_project_groups(db, p, assessment_id, body.group_size)
    db.commit()
    return out


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
@router.post("/project-groups/{assessment_id}/move")
def ui_move_group_member(
    assessment_id: uuid.UUID, body: schemas.UIGroupMoveIn, p: Principal = P, db: Session = DB
) -> J:
    out = project_boards.ui_move_group_member(db, p, assessment_id, body.student_id, body.board_id)
    db.commit()
    return out


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
@router.get("/kanban/tasks")
def ui_kanban_tasks(p: Principal = P, db: Session = DB) -> L:
    return project_boards.ui_kanban_tasks(db, p)


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
@router.get("/kanban/activity")
def ui_kanban_activity(p: Principal = P, db: Session = DB) -> L:
    return project_boards.ui_kanban_activity(db, p)


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
@router.post("/kanban/tasks", status_code=201)
def ui_kanban_create(body: schemas.UIKanbanIn, p: Principal = P, db: Session = DB) -> J:
    data = body.model_dump(by_alias=True, mode="json")
    out = project_boards.ui_kanban_create(db, p, data)
    db.commit()
    return out


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
@router.post("/kanban/tasks/{card_id}/move")
def ui_kanban_move(card_id: uuid.UUID, body: schemas.UIColumnIn, p: Principal = P, db: Session = DB) -> J:
    out = project_boards.ui_kanban_move(db, p, card_id, body.column)
    db.commit()
    return out


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
@router.patch("/kanban/tasks/{card_id}")
def ui_kanban_update(card_id: uuid.UUID, body: schemas.UIKanbanPatch, p: Principal = P, db: Session = DB) -> J:
    data = body.model_dump(by_alias=True, mode="json", exclude_unset=True)
    out = project_boards.ui_kanban_update(db, p, card_id, data)
    db.commit()
    return out


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
@router.delete("/kanban/tasks/{card_id}")
def ui_kanban_delete(card_id: uuid.UUID, p: Principal = P, db: Session = DB) -> J:
    out = project_boards.ui_kanban_delete(db, p, card_id)
    db.commit()
    return out


# Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)
@router.get("/directory")
def ui_directory(q: str = Query("", max_length=80), p: Principal = P, db: Session = DB) -> L:
    return discussions.ui_directory(db, p, q)


# Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)
@router.get("/discussions")
def ui_discussions(p: Principal = P, db: Session = DB) -> L:
    return discussions.ui_discussions(db, p)


# Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)
@router.post("/discussions", status_code=201)
def ui_create_discussion(body: schemas.UIDiscussionIn, p: Principal = P, db: Session = DB) -> J:
    out = discussions.ui_create_discussion(db, p, body.assignment_id, body.title, body.body, body.tags)
    db.commit()
    return out


# Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)
@router.post("/discussions/{thread_id}/reply")
def ui_reply_discussion(thread_id: uuid.UUID, body: schemas.UITextIn, p: Principal = P, db: Session = DB) -> J:
    out = discussions.ui_reply_discussion(db, p, thread_id, body.text)
    db.commit()
    return out


# Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)
@router.post("/discussions/{thread_id}/like")
def ui_like_discussion(thread_id: uuid.UUID, p: Principal = P, db: Session = DB) -> J:
    out = discussions.ui_like_discussion(db, p, thread_id)
    db.commit()
    return out


# Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)
@router.post("/discussions/{thread_id}/view")
def ui_view_discussion(thread_id: uuid.UUID, p: Principal = P, db: Session = DB) -> J:
    out = discussions.ui_view_discussion(db, p, thread_id)
    db.commit()
    return out


# Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)
@router.post("/discussions/{thread_id}/accept-reply")
def ui_accept_reply(thread_id: uuid.UUID, body: schemas.UIAcceptIn, p: Principal = P, db: Session = DB) -> J:
    out = discussions.ui_accept_reply(db, p, thread_id, body.reply_id)
    db.commit()
    return out


# Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)
@router.get("/announcements")
def ui_announcements(p: Principal = P, db: Session = DB) -> L:
    return discussions.ui_announcements(db, p)


# Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)
@router.post("/announcements", status_code=201)
def ui_create_announcement(body: schemas.UIAnnouncementIn, p: Principal = P, db: Session = DB) -> J:
    out = discussions.ui_create_announcement(db, p, body.course_id, body.title, body.body, body.pinned, body.publish_at)
    db.commit()
    return out


# Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)
@router.get("/conversations")
def ui_conversations(p: Principal = P, db: Session = DB) -> L:
    return discussions.ui_conversations(db, p)


# Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)
@router.post("/conversations", status_code=201)
def ui_start_conversation(body: schemas.UIConversationIn, p: Principal = P, db: Session = DB) -> J:
    out = discussions.ui_start_conversation(db, p, body.recipient_ids, body.subject, body.body)
    db.commit()
    return out


# Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)
@router.get("/conversations/{conversation_id}/messages")
def ui_messages(conversation_id: uuid.UUID, p: Principal = P, db: Session = DB) -> L:
    out = discussions.ui_messages(db, p, conversation_id)
    db.commit()
    return out


# Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)
@router.post("/conversations/{conversation_id}/messages", status_code=201)
def ui_send_message(conversation_id: uuid.UUID, body: schemas.UIMessageIn, p: Principal = P, db: Session = DB) -> J:
    out = discussions.ui_send_message(db, p, conversation_id, body.body)
    db.commit()
    return out


# Feature F21 / FR-21 — Submission and Progress Analytics (Owner: Member 4)
@router.get("/analytics/submissions")
def ui_submission_analytics(p: Principal = P, db: Session = DB) -> J:
    return analytics.ui_submission_analytics(db, p)


# Feature F21 / FR-21 — Submission and Progress Analytics (Owner: Member 4)
@router.get("/analytics/monthly-activity")
def ui_monthly_activity(p: Principal = P, db: Session = DB) -> L:
    return analytics.ui_monthly_activity(db, p)


# Feature F21 / FR-21 — Submission and Progress Analytics (Owner: Member 4)
@router.get("/analytics/department")
def ui_department_performance(p: Principal = P, db: Session = DB) -> L:
    return analytics.ui_department_performance(db, p)


# Feature F22 / FR-22 — At-Risk Student Early Warning (Owner: Member 4)
@router.get("/students-at-risk")
def ui_students_at_risk(p: Principal = P, db: Session = DB) -> L:
    return analytics.ui_students_at_risk(db, p)


# Feature F22 / FR-22 — At-Risk Student Early Warning (Owner: Member 4)
@router.get("/analytics/risk-distribution")
def ui_risk_distribution(p: Principal = P, db: Session = DB) -> L:
    return analytics.ui_risk_distribution(db, p)


# Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)
@router.get("/audit-logs")
def ui_audit_logs(p: Principal = P, db: Session = DB) -> L:
    return audit_config.ui_audit_logs(db, p)


# Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)
@router.get("/system-thresholds")
def ui_thresholds(p: Principal = P, db: Session = DB) -> L:
    return audit_config.ui_thresholds(db, p)


# Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)
@router.post("/system-thresholds/{threshold_id}")
def ui_update_threshold(threshold_id: str, body: schemas.UIValueIn, p: Principal = P, db: Session = DB) -> J:
    out = audit_config.ui_update_threshold(db, p, threshold_id, body.value)
    db.commit()
    return out


# Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)
@router.get("/notification-templates")
def ui_notification_templates(p: Principal = P, db: Session = DB) -> L:
    return audit_config.ui_notification_templates(db, p)


# Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)
@router.put("/notification-templates/{kind}")
def ui_update_notification_template(kind: str, body: schemas.UITemplateIn, p: Principal = P, db: Session = DB) -> J:
    return audit_config.ui_update_notification_template(db, p, kind, body.model_dump(exclude_none=True))


# Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)
@router.delete("/notification-templates/{kind}")
def ui_reset_notification_template(kind: str, p: Principal = P, db: Session = DB) -> J:
    return audit_config.ui_reset_notification_template(db, p, kind)


# Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)
@router.get("/super-admin")
def ui_super_overview(p: Principal = P, db: Session = DB) -> J:
    return access_control.ui_super_overview(db, p)


# Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)
@router.get("/semester")
def ui_semester(p: Principal = P, db: Session = DB) -> J:
    return audit_config.ui_semester(db, p)


# Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)
@router.get("/terms")
def ui_terms(p: Principal = P, db: Session = DB) -> J:
    return audit_config.ui_terms(db, p)


# Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]
@router.get("/activity/recent")
def ui_recent_activity(p: Principal = P, db: Session = DB) -> L:
    return role_dashboards.ui_recent_activity(db, p)


# Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]
@router.get("/admin/overview")
def ui_admin_overview(p: Principal = P, db: Session = DB) -> J:
    return role_dashboards.ui_admin_overview(db, p)


# Feature F27 / FR-27 — Exam Timetable [extra feature, no owner in the team table]
@router.get("/exams")
def ui_exams(p: Principal = P, db: Session = DB) -> L:
    return exams.ui_exams(db, p)


# Feature F27 / FR-27 — Exam Timetable [extra feature, no owner in the team table]
@router.post("/exams", status_code=201)
def ui_schedule_exam(body: schemas.UIExamIn, p: Principal = P, db: Session = DB) -> J:
    out = exams.ui_schedule_exam(db, p, body.model_dump(by_alias=True, mode="json"))
    db.commit()
    return out


# Feature F27 / FR-27 — Exam Timetable [extra feature, no owner in the team table]
@router.post("/exams/publish")
def ui_publish_exams(body: schemas.UIConfirmIn, p: Principal = P, db: Session = DB) -> J:
    out = exams.ui_publish_exams(db, p, body.confirm)
    db.commit()
    return out


# Feature F28 / FR-28 — Support Tickets [extra feature, no owner in the team table]
@router.get("/tickets")
def ui_tickets(p: Principal = P, db: Session = DB) -> L:
    return support.ui_tickets(db, p)


# Feature F28 / FR-28 — Support Tickets [extra feature, no owner in the team table]
@router.post("/tickets", status_code=201)
def ui_create_ticket(body: schemas.UITicketIn, p: Principal = P, db: Session = DB) -> J:
    out = support.ui_create_ticket(db, p, body.subject, body.description, body.category, body.priority)
    db.commit()
    return out


# Feature F28 / FR-28 — Support Tickets [extra feature, no owner in the team table]
@router.post("/tickets/{ticket_id}/reply")
def ui_reply_ticket(ticket_id: uuid.UUID, body: schemas.UITicketReplyIn, p: Principal = P, db: Session = DB) -> J:
    out = support.ui_reply_ticket(db, p, ticket_id, body.text, body.internal)
    db.commit()
    return out


# Feature F28 / FR-28 — Support Tickets [extra feature, no owner in the team table]
@router.post("/tickets/{ticket_id}/status")
def ui_ticket_status(ticket_id: uuid.UUID, body: schemas.UITicketStatusIn, p: Principal = P, db: Session = DB) -> J:
    out = support.ui_ticket_status(db, p, ticket_id, body.status)
    db.commit()
    return out


# Feature F28 / FR-28 — Support Tickets [extra feature, no owner in the team table]
@router.get("/support/users")
def ui_support_lookup(q: str = Query("", max_length=80), p: Principal = P, db: Session = DB) -> L:
    return support.ui_support_lookup(db, p, q)


# Feature F29 / FR-29 — Advising and Interventions [extra feature, no owner in the team table]
@router.post("/advisees/{student_id}/interventions", status_code=201)
def ui_add_intervention(student_id: uuid.UUID, body: schemas.UIInterventionIn, p: Principal = P, db: Session = DB) -> J:
    out = advising.ui_add_intervention(db, p, student_id, body.model_dump())
    db.commit()
    return out


# Feature F29 / FR-29 — Advising and Interventions [extra feature, no owner in the team table]
@router.get("/advisees")
def ui_advisees(p: Principal = P, db: Session = DB) -> L:
    return advising.ui_advisees(db, p)


# Feature F31 / FR-31 — Self Sign-up (Owner: Member 1)
@router.get("/registration-keys")
def ui_registration_keys(p: Principal = P, db: Session = DB) -> L:
    return self_signup.ui_registration_keys(db, p)


# Feature F31 / FR-31 — Self Sign-up (Owner: Member 1)
@router.post("/registration-keys", status_code=201)
def ui_create_registration_key(body: schemas.UIRegKeyIn, p: Principal = P, db: Session = DB) -> J:
    out = self_signup.ui_create_registration_key(db, p, body.role, body.note, body.max_uses, body.expires_in_days)
    db.commit()
    return out


# Feature F31 / FR-31 — Self Sign-up (Owner: Member 1)
@router.post("/registration-keys/{key_id}/revoke")
def ui_revoke_registration_key(key_id: uuid.UUID, p: Principal = P, db: Session = DB) -> J:
    out = self_signup.ui_revoke_registration_key(db, p, key_id)
    db.commit()
    return out


# Feature F31 / FR-31 — Self Sign-up (Owner: Member 1)
@router.delete("/registration-keys/{key_id}")
def ui_delete_registration_key(key_id: uuid.UUID, p: Principal = P, db: Session = DB) -> J:
    out = self_signup.ui_delete_registration_key(db, p, key_id)
    db.commit()
    return out


# Feature F31 / FR-31 — Self Sign-up (Owner: Member 1)
@router.get("/family-invites")
def ui_family_invites(p: Principal = P, db: Session = DB) -> L:
    return self_signup.ui_family_invites(db, p)


# Feature F31 / FR-31 — Self Sign-up (Owner: Member 1)
@router.post("/family-invites", status_code=201)
def ui_create_family_invite(body: schemas.UIFamilyInviteIn, p: Principal = P, db: Session = DB) -> J:
    out = self_signup.ui_create_family_invite(db, p, body.guardian_email, body.relation, body.permitted_fields)
    db.commit()
    return out


# Feature F31 / FR-31 — Self Sign-up (Owner: Member 1)
@router.post("/family-invites/{invite_id}/revoke")
def ui_revoke_family_invite(invite_id: uuid.UUID, p: Principal = P, db: Session = DB) -> J:
    out = self_signup.ui_revoke_family_invite(db, p, invite_id)
    db.commit()
    return out


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
@router.get("/ml/models")
def ui_ml_models(p: Principal = P, db: Session = DB) -> L:
    return ml_models.ui_ml_models(db, p)


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
@router.post("/ml/retrain", status_code=202)
def ui_ml_retrain(p: Principal = Depends(require("ml.manage")), db: Session = DB) -> J:
    """Queues a training run per model (synthetic data). New versions are candidates: an administrator
    reviews the held-out metrics and activates them; nothing is switched on automatically."""

    actions.record_training_requested(
        db, p, "Retraining of all models requested (synthetic data)", {"tasks": list(TRAINERS)}
    )
    db.commit()
    jobs = []
    for task in TRAINERS:
        res = worker.train_model.delay(task, str(p.id), 3000, 7, False)
        jobs.append({"task": task, "jobId": res.id, "status": "completed" if res.ready() else "queued"})
    return {"ok": True, "requestedAt": formatting._iso(utcnow()), "jobs": jobs}


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
@router.get("/ml/{role}")
def ui_ml_predictions(role: str, p: Principal = P, db: Session = DB) -> J:
    return ml_insights.ui_ml_predictions(db, p, role)


# Per-role model chat: ask questions about your role's prediction model. Answers come from a local
# open-source model (Ollama) or, when it isn't running, from rules over the same prediction data.
# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
@router.get("/ml/{role}/chat")
def ui_model_chat_info(role: str, p: Principal = P, db: Session = DB) -> J:
    return ml_insights.model_chat_info(db, p, role)


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
@router.post("/ml/{role}/chat")
def ui_model_chat(role: str, body: schemas.ModelChatIn, p: Principal = P, db: Session = DB) -> J:
    s = get_settings()
    middleware.enforce("model_chat", str(p.id), s.chat_per_minute, 60)
    return ml_insights.ask_model(db, p, role, [m.model_dump() for m in body.messages])
