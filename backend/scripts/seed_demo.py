"""Dev helper: add 100 linked sample rows to every table.

Run from the repo root:
    PYTHONPATH=backend python backend/scripts/seed_demo.py

Rows are only added, in one transaction, so a failure leaves the database as it was. A second run
does nothing. All sample accounts share one random password, which is printed once.
"""
from __future__ import annotations

import secrets
import uuid
from datetime import timedelta

import pyotp
from sqlalchemy import func, select, update

from app import models as m
from app.config import get_settings
from app.controllers.analytics import run_escalations
from app.controllers.balancing import term_clash_pass
from app.controllers.controls import guardian_code_digest, registration_key_digest, scan_institution_deadlines
from app.controllers.security import (
    CAPABILITY_CATALOG,
    SIGNUP_KEY_ROLES,
    encrypt,
    get_role,
    hash_password,
    human_code,
    new_token,
    role_prefix,
    token_digest,
)
from app.database import Base, SessionLocal, utcnow

N = 100
ACTIVE = 20  # courses that have a teacher, students, assessments and team boards

# (role, how many people, scope of their role)
PEOPLE = [
    ("student", 50, "self"), ("instructor", 20, "section"), ("parent", 10, "self"), ("advisor", 5, "institution"),
    ("teaching_assistant", 5, "section"), ("coordinator", 2, "program"), ("department_head", 2, "department"),
    ("exam_controller", 2, "institution"), ("registrar", 1, "institution"), ("support", 1, "institution"),
    ("admin", 1, "institution"), ("superadmin", 1, "institution"),
]
FIRST = ["Amina", "Rafi", "Nadia", "Tanvir", "Sara", "Imran", "Lina", "Omar", "Maya", "Zayan"]
LAST = ["Rahman", "Hossain", "Karim", "Chowdhury", "Islam", "Ahmed", "Sultana", "Haque", "Mia", "Sarkar"]
FOCUS = ["Applied", "Modern", "Computational", "Theoretical", "Experimental",
         "Industrial", "Digital", "Global", "Advanced", "Human"]
SUBJECT = ["Computing", "Mathematics", "Physics", "Economics", "Biology",
           "Chemistry", "Design", "Linguistics", "Psychology", "Statistics"]
SUBJECTS = [f"{focus} {subject}" for focus in FOCUS for subject in SUBJECT]
PLACES = ["Northfield", "Riverton", "Lakeside", "Hillcrest", "Eastvale",
          "Westbrook", "Stonebridge", "Maplewood", "Clearwater", "Silverton"]
KINDS = ["University", "College", "Institute", "Academy", "Polytechnic",
         "School of Science", "School of Arts", "Business School", "Medical College", "Technical College"]
# (type, title, days until due, hours) of the five assessments of an active course
TASKS = [("quiz", "Quiz 1", -12, 3.0), ("assignment", "Assignment 1", -4, 6.0), ("exam", "Midterm exam", 3, 10.0),
         ("project", "Group project", 9, 14.0), ("presentation", "Final presentation", 16, 5.0)]


def handed_in_at(task, t: int, s: int):
    """When student s of a course handed in task t (0 or 1). The fourth and fifth student need support:
    neither did the second task, and the fifth was also late with the first."""
    if t == 1 and s >= 3:
        return None
    return task.due_at + timedelta(hours=20 if s == 4 else -6)


def seed(db, password: str) -> None:
    now = utcnow()
    today = now.date()

    def add(rows: list) -> list:
        db.add_all(rows)
        db.flush()
        return rows

    # ---- institutions and people: everyone belongs to the first institution
    # Anyone may join the second one as a student; the others give out keys.
    institutions = add([m.Institution(name=f"{PLACES[i % 10]} {KINDS[i // 10]}", domain=f"campus{i + 1}.example.com",
                                      settings={"signup.student_key_required": False} if i == 1 else {})
                        for i in range(N)])
    home = institutions[0]
    password_hash = hash_password(password)
    jobs = [(role, n + 1, scope) for role, count, scope in PEOPLE for n in range(count)]
    users = add([m.User(
        institution_id=home.id, email=f"{role}{n}@example.com", full_name=f"{FIRST[i % 10]} {LAST[i // 10]}",
        avatar_initials=FIRST[i % 10][0] + LAST[i // 10][0], title=role.replace("_", " ").title(),
        department=SUBJECTS[i % 10], external_id=f"ID-{i + 1:04}", timezone="Asia/Dhaka", password_hash=password_hash,
        password_changed_at=now, email_verified_at=now, last_login_at=now, last_active_at=now,
    ) for i, (role, n, _) in enumerate(jobs)])
    by_role: dict[str, list] = {}
    for user, (role, _, _) in zip(users, jobs):
        by_role.setdefault(role, []).append(user)
    students, parents, advisors = by_role["student"], by_role["parent"], by_role["advisor"]
    admin = by_role["admin"][0]
    add([m.UserPreferences(user_id=user.id, daily_available_hours=3 + i % 4) for i, user in enumerate(users)])

    # ---- courses: one term per institution, everything else in the first institution
    terms = add([m.Term(
        institution_id=institution.id, code="CURRENT" if i == 0 else "PREVIOUS",
        name="Current term" if i == 0 else "Previous term", status="active" if i == 0 else "closed",
        start_date=today - timedelta(days=N if i == 0 else 300),
        end_date=today + timedelta(days=60 if i == 0 else -150),
    ) for i, institution in enumerate(institutions)])
    departments = add([m.Department(institution_id=home.id, code=f"D{i + 1:03}", name=f"Department of {name}")
                       for i, name in enumerate(SUBJECTS)])
    programs = add([m.Program(institution_id=home.id, department_id=departments[i % 10].id, code=f"P{i + 1:03}",
                              name=f"BSc in {name}") for i, name in enumerate(SUBJECTS)])
    courses = add([m.Course(institution_id=home.id, term_id=terms[0].id, program_id=programs[i % 10].id,
                            department_id=programs[i % 10].department_id, code=f"C{i + 101}",
                            title=f"Introduction to {name}") for i, name in enumerate(SUBJECTS)])
    cohorts = add([m.Cohort(institution_id=home.id, program_id=programs[i].id, code=f"BATCH-{i + 1}",
                            name=f"Batch {i + 1}") for i in range(10)])
    sections = add([m.Section(
        course_id=course.id, code="A", cohort_code=f"BATCH-{i % 10 + 1}", cohort_id=cohorts[i % 10].id,
        schedule=[{"weekday": (i + k) % 5, "start": f"{9 + i // 10 % 3 * 2:02}:00", "end": f"{10 + i // 10 % 3 * 2:02}:20",
                   "room": f"R-{101 + i}"} for k in (0, 2)] if i < ACTIVE else [],
    ) for i, course in enumerate(courses)])

    # Courses c and c + 10 share the same five students, and their deadlines are four hours apart.
    members = [[students[c % 10 * 5 + s] for s in range(5)] for c in range(ACTIVE)]
    add([m.Enrollment(section_id=sections[c].id, student_id=student.id)
         for c in range(ACTIVE) for student in members[c]])
    assessments = add([m.Assessment(
        section_id=sections[c].id, external_id=f"SEED-{c + 1}-{t + 1}", title=f"{courses[c].code} {title}", kind=kind,
        due_at=now + timedelta(days=days + c % 10 % 3, hours=c // 10 * 4), release_at=now - timedelta(days=30),
        estimated_effort_hours=hours, state="published",
    ) for c in range(ACTIVE) for t, (kind, title, days, hours) in enumerate(TASKS)])

    # One observation per student for each of the two assessments of a course already due.
    add([m.AssessmentProgress(
        student_id=student.id, assessment_id=task.id, observed_at=now,
        submission_status="submitted" if (at := handed_in_at(task, t, s)) else "not_submitted", submitted_at=at,
        tracked_hours=task.estimated_effort_hours * (0.2 if s >= 3 else 1.1),
        grade_percent=float(70 + (c * 7 + s * 9) % 25) if at else None, extension_requests=int(s == 4),
    ) for c in range(ACTIVE) for t, task in enumerate(assessments[c * 5:c * 5 + 2])
        for s, student in enumerate(members[c])])
    scan_institution_deadlines(db, home.id)  # today's scan, as the nightly worker saves it
    latest = db.scalar(select(m.DeadlineScan).where(m.DeadlineScan.term_id == terms[0].id))
    add([m.DeadlineScan(term_id=terms[0].id, scan_date=today - timedelta(days=i), results=latest.results)
         for i in range(1, N)])

    # ---- roles and permissions
    targets = {"section": sections, "program": programs, "department": departments}
    grants = add([m.UserRole(
        user_id=user.id, role_id=get_role(db, None, role).id, scope_type=scope, created_by=admin.id,
        scope_id=targets[scope][n - 1].id if scope in targets else None,
    ) for user, (role, n, scope) in zip(users, jobs)])
    capabilities = sorted(CAPABILITY_CATALOG)
    roles = add([m.Role(institution_id=home.id, key=f"sample_role_{i + 1}", name=f"Sample role {i + 1}",
                        description="Sample custom role") for i in range(N)])
    add([m.RoleCapability(role_id=role.id, capability=capabilities[i % len(capabilities)])
         for i, role in enumerate(roles)])
    add([m.PermissionOverride(institution_id=institution.id, role_key="teaching_assistant",
                              overrides={"users.read": True}, updated_by=admin.id) for institution in institutions])

    # ---- advisors, guardians, registration keys
    add([m.AdvisorAssignment(advisor_id=advisors[(s + k) % 5].id, student_id=student.id)
         for s, student in enumerate(students) for k in range(2)])
    pairs = [(parents[(s + k) % 10], student) for s, student in enumerate(students) for k in range(2)]
    invites = add([m.GuardianInvite(
        student_id=student.id, code_hash=guardian_code_digest(code := human_code(3)), code_hint=code[-4:],
        guardian_email=parent.email, relation="parent", permitted_fields=["early_warning"],
        expires_at=now + timedelta(days=7), used_at=now, used_by=parent.id,
    ) for parent, student in pairs])
    add([m.GuardianLink(guardian_id=parent.id, student_id=student.id, status="active", student_consented_at=now,
                        verified_at=now, permitted_fields=["early_warning"], invite_id=invite.id)
         for (parent, student), invite in zip(pairs, invites)])
    keys = []
    for i in range(N):
        role_key = SIGNUP_KEY_ROLES[i % len(SIGNUP_KEY_ROLES)]
        raw = f"{role_prefix(role_key)}-{human_code(6)}"
        keys.append(m.RegistrationKey(
            institution_id=home.id, role_key=role_key, label=f"Sample key {i + 1}", created_by=admin.id,
            key_hash=registration_key_digest(raw), key_hint=raw[-4:], expires_at=now + timedelta(days=30)))
    add(keys)

    # ---- sign-in data: the raw tokens and codes are thrown away, so none of it can be used
    past = now - timedelta(days=1)
    sessions = add([m.AuthSession(user_id=user.id, ip=f"192.0.2.{i + 1}", user_agent="Sample browser",
                                  last_seen_at=past, expires_at=now + timedelta(days=7))
                    for i, user in enumerate(users)])
    add([m.RefreshToken(user_id=session.user_id, session_id=session.id, token_hash=token_digest(new_token()),
                        expires_at=session.expires_at) for session in sessions])
    # Not confirmed, so nobody is asked for a code at sign-in.
    add([m.MfaFactor(user_id=user.id, kind="totp", secret_encrypted=encrypt(pyotp.random_base32())) for user in users])
    add([m.RecoveryCode(user_id=user.id, code_hash=token_digest(new_token()), used_at=past) for user in users])
    add([m.OtpChallenge(user_id=user.id, channel="email", code_hash=token_digest(new_token()), created_at=past,
                        expires_at=past, consumed_at=past) for user in users])
    add([m.PasswordResetToken(user_id=user.id, token_hash=token_digest(new_token()), expires_at=past, used_at=past)
         for user in users])
    add([m.EmailVerificationToken(user_id=user.id, email=user.email, token_hash=token_digest(new_token()),
                                  expires_at=past, used_at=past) for user in users])
    add([m.LoginThrottle(key=f"ip:192.0.2.{i + 1}", failures=1 + i % 3, last_failure_at=past) for i in range(N)])
    add([m.SsoIdentity(user_id=user.id, provider="google", subject=f"sample-{i + 1}", email=user.email)
         for i, user in enumerate(users)])

    # ---- team boards: five per active section, each with two of its students
    owners = [(sections[c], student) for c in range(ACTIVE) for student in members[c]]
    mates = [members[c][(s + 1) % 5] for c in range(ACTIVE) for s in range(5)]
    boards = add([m.ProjectBoard(
        section_id=section.id, title=f"Project team {i + 1}",
        columns=[{"id": str(uuid.uuid4()), "name": name, "done": name == "Done"}
                 for name in ("To Do", "In Progress", "Review", "Done")],
    ) for i, (section, _) in enumerate(owners)])
    add([m.BoardMember(board_id=board.id, user_id=user.id)
         for board, (_, student), mate in zip(boards, owners, mates) for user in (student, mate)])
    cards = add([m.ProjectCard(
        board_id=board.id, column_id=board.columns[column]["id"], title=title, labels=["report"],
        assignee_id=(student, mate)[k % 2].id, due_at=now + timedelta(days=1 + k * 2 + i % 7),
        estimated_hours=float(1 + (i + k) % 6),
        checklist=[{"text": "Collect sources", "done": True}, {"text": "Write draft", "done": column == 3}],
    ) for i, (board, (_, student), mate) in enumerate(zip(boards, owners, mates))
        for k, (column, title) in enumerate(((3, "Choose the topic"), (1, "Write the first draft"),
                                             (0, "Prepare the slides")))])
    add([m.CardAttachment(card_id=card.id, filename=f"notes-{i + 1}.txt", content=b"Sample notes\n")
         for i, card in enumerate(cards)])
    add([m.BoardActivity(board_id=card.board_id, actor_id=card.assignee_id, card_id=card.id, action="comment_added",
                         details={"text": "I will finish this part first.", "card_title": card.title}) for card in cards])

    # ---- early warnings and the audit log
    add([m.RoleWorkload(user_id=user.id, role_id=grant.role_id, institution_id=home.id, snapshot={
        "overdue": i % 4, "completed": 6 + i % 5, "completed_late": i % 3, "planned_hours": 10.0 + i % 20,
        "available_hours": 20.0, "blocked": i % 2, "due_in_48h": i % 3,
    }) for i, (user, grant) in enumerate(zip(users, grants))])
    viewers = grants[-6:]  # exam controllers, registrar, support, admin, superadmin
    add([m.WarningShare(student_id=student.id, grant_id=viewers[(s + k) % 6].id, institution_id=home.id,
                        expires_at=now + timedelta(days=60)) for s, student in enumerate(students) for k in range(2)])
    add([m.Record(category="security", action="auth.login_succeeded", actor_id=user.id, institution_id=home.id,
                  ip=f"192.0.2.{i + 1}", summary="Signed in (password)", meta={"sample": True})
         for i, user in enumerate(users)])
    add_course_life(add, now, home, by_role, courses, sections, members, assessments)
    term_clash_pass(db, home.id, f"{now:%Y%m%d}", now)
    run_escalations(db, now)
    db.execute(update(m.NotificationDelivery).values(status="skipped"))  # the addresses aren't real: send nothing


def add_course_life(add, now, home, by_role, courses, sections, members, assessments) -> None:
    """What the pages of the active courses show: submissions, marks, attendance, lessons, talk and requests."""
    today, hour = now.date(), timedelta(hours=1)
    teachers, students = by_role["instructor"], by_role["student"]
    for c in range(ACTIVE):
        quiz, essay, exam, project, _ = assessments[c * 5:c * 5 + 5]
        teacher, section, code = teachers[c], sections[c], courses[c].code
        handed_in = add([m.Submission(
            assessment_id=task.id, student_id=student.id, body="My answer", submitted_at=at,
            effective_due_at=task.due_at, is_late=at > task.due_at, late_days=int(at > task.due_at),
        ) for t, task in enumerate((quiz, essay)) for s, student in enumerate(members[c])
            if (at := handed_in_at(task, t, s))])
        add([m.Grade(submission_id=sub.id, raw_score=(mark := 62.0 + (c * 7 + i * 11) % 36), adjusted_score=mark,
                     feedback="Good work. Explain your steps in more detail.", graded_by=teacher.id,
                     graded_at=now - timedelta(days=2)) for i, sub in enumerate(handed_in[:-1])])  # one waits
        add([m.LatePolicy(assessment_id=task.id, penalty_percent_per_day=10, max_penalty_percent=50,
                          updated_by=teacher.id) for task in (essay, project)])
        add([m.AttendanceRecord(section_id=section.id, student_id=student.id, session_date=today - timedelta(days=d),
                                status="absent" if (s + d) % 7 == 0 else "present")
             for s, student in enumerate(members[c]) for d in range(2, 30, 3)])
        modules = add([m.CourseModule(course_id=courses[c].id, title=title, position=i)
                       for i, title in enumerate(("Foundations", "Methods", "Applications"))])
        lessons = add([m.CourseLesson(module_id=module.id, title=f"{module.title} {i + 1}", kind=kind, position=i,
                                      duration_minutes=15 + 10 * i)
                       for module in modules for i, kind in enumerate(("video", "reading", "quiz"))])
        add([m.LessonProgress(lesson_id=lesson.id, student_id=student.id)
             for s, student in enumerate(members[c]) for lesson in lessons[:4 + s]])
        add([m.TimeEntry(student_id=student.id, assessment_id=task.id, started_at=(at := now - timedelta(days=d, hours=3)),
                         ended_at=at + 1.5 * hour, accumulated_seconds=5400)
             for student in members[c] for d, task in ((0, exam), (1, exam), (2, project), (5, essay))])
        add([m.Milestone(assessment_id=project.id, title=title, due_at=project.due_at - timedelta(days=days),
                         weight=weight, progress=progress, position=i)
             for i, (title, days, weight, progress) in enumerate((("Proposal", 5, 30, 100), ("Draft report", 2, 70, 40)))])
        add([m.ExamSession(assessment_id=exam.id, term_id=courses[c].term_id, starts_at=exam.due_at,
                           duration_minutes=90, room=f"Hall {c % 6 + 1}", seats=60,
                           invigilator_ids=[str(teacher.id)])])
        add([m.Announcement(institution_id=home.id, scope_type="course", scope_id=courses[c].id, author_id=teacher.id,
                            title=f"{code}: midterm exam format", publish_at=now - timedelta(days=1),
                            body="The midterm covers weeks 1 to 8. Bring your student card.", is_pinned=c < 10)])
        thread, = add([m.DiscussionThread(assessment_id=project.id, author_id=members[c][1].id, tags=["project"],
                                          title="Can we choose our own topic?", view_count=7,
                                          body="Is it possible to propose a topic for the group project?")])
        add([m.DiscussionReply(thread_id=thread.id, author_id=teacher.id, is_accepted_answer=True,
                               body="Yes. Send me one paragraph before the proposal milestone.")])
        request, = add([m.ExtensionRequest(
            assessment_id=project.id, student_id=members[c][0].id, original_due_at=project.due_at,
            requested_due_at=project.due_at + timedelta(days=3), reason="I have two midterm exams in the same week.")])
        add([m.ExtensionEvent(request_id=request.id, actor_id=members[c][0].id, actor_role="student",
                              action="requested", at=now, comment=request.reason)])
        if c in (0, 1):
            add([m.DeadlineChangeRequest(assessment_id=project.id, requested_by=teacher.id,
                                         proposed_due_at=project.due_at + timedelta(days=4),
                                         reason="Most students have another project due on the same day.")])
        chat, = add([m.Conversation(institution_id=home.id, subject=f"{code} project", last_message_at=now)])
        add([m.ConversationMember(conversation_id=chat.id, user_id=user.id) for user in (teacher, members[c][0])])
        add([m.Message(conversation_id=chat.id, sender_id=members[c][0].id, sent_at=now - 2 * hour,
                       body="Hello, may our group use Python for the project?"),
             m.Message(conversation_id=chat.id, sender_id=teacher.id, sent_at=now - hour, body="Yes, that is fine.")])
    add([m.Notification(user_id=student.id, kind="deadline_reminder", title="Midterm exam in 3 days",
                        body="Check your study plan for this week.", why="You are enrolled in this course.")
         for student in students])
    add([m.SupportTicket(institution_id=home.id, requester_id=students[i].id, category=category, priority=priority,
                         subject=subject, description="Please help me with this.")
         for i, (category, priority, subject) in enumerate((("account", "high", "I can't confirm my email address"),
                                                            ("deadline", "normal", "My deadline shows the wrong time"),
                                                            ("other", "low", "How do I change my photo?")))])


def main() -> None:
    if get_settings().env == "production":
        raise SystemExit("Sample data is not for production.")
    with SessionLocal() as db:
        if db.scalar(select(m.User.id).where(m.User.email == "student1@example.com")):
            raise SystemExit("The sample data is already there. Nothing was added.")
        password = secrets.token_urlsafe(12)
        tables = sorted(Base.metadata.tables.values(), key=lambda table: table.name)
        before = {table.name: db.scalar(select(func.count()).select_from(table)) for table in tables}
        seed(db, password)
        for table in tables:
            total = db.scalar(select(func.count()).select_from(table))
            print(f"{table.name:28} +{total - before[table.name]:<4} total {total}")
        db.commit()
    print(f"\nPassword of every sample account (student1@example.com, admin1@example.com, ...): {password}")


if __name__ == "__main__":
    main()
