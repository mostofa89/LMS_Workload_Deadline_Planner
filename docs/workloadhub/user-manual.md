# User manual

The LMS Workload & Deadline Planner turns deadlines into hours, shows when those hours pile up, and gives each
role the view it needs. Screenshots of every role's home page are in the [DeadlineX gallery](../../screenshots/README.md).

## Getting started

### Creating an account (sign-up)

On the sign-in page choose **Create an account**, then pick the account type:

![Sign-up](../../screenshots/public/signup-1440.webp)

| Type | What you need | What you get |
|---|---|---|
| **Student** | A **student signup key** from your institution, your institution (from the list) and, if your institution requires it, your institution email address | A student account; your courses appear once the institution enrols you |
| **Parent / guardian** | A code from the student (Settings → **Family access** → *Invite a parent or guardian*); it works once and expires after 7 days | A read-only view of that student only, limited to what the student shares |
| **Staff** | A **registration key** from your administrator | The role and scope the key was issued for (for example Academic Advisor for the institution) |

Passwords need at least 12 characters (a passphrase works well). Every new account must confirm its email
before the first sign-in: the confirmation email has a **6-digit code**. After signing up choose *Enter the
confirmation code* (or open *Verify your email*), type your email and the code, and select **Verify email**. The
link in the same email works too. *Send a new code* replaces the old one; a code stops working after five wrong tries. If the email already has an account, the page responds the same way and the real
owner receives a notice instead, so nobody can use sign-up to discover who has an account.

### First sign-in

1. **Confirm your email.** New accounts receive a link; opening it confirms your address and lets you set your
   password. If the link expired, sign in and choose **Send a new confirmation link**.
2. **Sign in** with your email and password (or your university account where SSO is set up). If you turned on
   two-step sign-in, enter the code from your authenticator app, an emailed code, or a recovery code.
3. **Forgot your password?** Use **Forgot password?** on the sign-in page; the reset link works once and expires.

### The screen

- **Header**: search (courses, assessments, people you're allowed to see), the current term, the notification
  bell (updates live), help, and your profile menu (settings, sign out).
- **Sidebar**: only the sections your role can use. Collapse it with **Collapse**; on phones it opens from the
  menu button.
- **Dashboard**: your role's overview. People with more than one role can switch dashboards with the role
  switch at the top.
- Every chart has a **Table** button with the same numbers; levels always have a text label, not just colour.

### Settings (everyone)

**Settings** → profile and time zone; **notifications** (in-app/email/SMS channels, quiet hours, daily digest,
per-event opt-out, study window and study days used by the planner); **security** (change password, turn on
two-step sign-in, recovery codes, active sessions, sign out everywhere); for students, whether your advisor sees
detail or a summary.

## Student

![Student dashboard](../../screenshots/student/dashboard-1440.webp)

- **Dashboard**: due in 7 days, overdue, hours this week vs your available hours (with a level: Light,
  Moderate, Heavy, Overloaded), completion, average grade, study time, upcoming deadlines, course progress and
  suggestions such as "start X today".
- **Weekly workload heatmap**: each day shows the estimated hours of work spread over the days before each
  deadline, in your time zone. Use the arrow keys to move between days; Enter shows what's due. **Table**
  shows the same numbers.
- **Calendar**: every deadline and exam in month, week or agenda view; export to your calendar app (ICS) or
  connect Google/Microsoft (shown as *Simulated* until the institution connects them).
- **Planner**: **Plan my week** builds study blocks backwards from each due date, around your classes, quiet
  hours and study window. Accept, move or delete blocks; regenerating keeps accepted and moved ones. Hours that
  don't fit are listed so you can act early. The **timer** (start/pause/resume/stop) and manual entries record
  your study time.
- **Assessments**: details, submit your work (once per assessment), see your grade and feedback, and report how
  long it really took (this improves estimates).
- **Extensions**: request more time with a reason; withdraw, or accept/decline a counter-offer. When approved,
  your due date, reminders, workload and late-penalty calculation all move for you only.
- **Project boards**: your group's Kanban; drag cards or use **Move to**.
- **Notifications**: reminders at 7 days, 3 days, 24 hours and 2 hours before due (respecting quiet hours).
- **Support**: open a ticket (for example about an extension); you only ever see your own tickets.
- **Family access** (Settings): create a code for a parent or guardian, choose what they may see, revoke
  codes or links at any time.
- **Your forecast and personal estimates** (bottom of the dashboard): the coming weeks' predicted hours and
  overload chance, and how long *you* typically take for each kind of work, learnt from the effort you report
  (until you've reported 3 items it shows the general pattern and says so). **Refit** updates it now.


**New on 2026-11-07.** On an assignment, **Your time estimate** records how long you expect it to take; revise
it any time (history is kept). It sits beside your instructor's estimate, your timer hours and the hours you
report after submitting. Projects show their milestones. The calendar has **Export .ics** for Google, Outlook
or Apple Calendar. In the planner, editing a block's time saves it, and after **Generate Plan** any work that
couldn't fit before its deadline is listed.

## Instructor

![Instructor dashboard](../../screenshots/instructor/instructor-1440.webp)

- **Dashboard**: your sections, items to grade, pending extension requests, upcoming deadlines, and the load
  your students carry in the weeks you might schedule into.
- **Create an assessment**: Assessments → New. Give weight, effort estimate (hours) and dates. Before
  publishing, the system checks clashes and overloaded weeks for every enrolled cohort and suggests better
  dates; you can pick one or confirm anyway. You can schedule publication. An **ML suggestion** for effort may
  appear beside your estimate; it is advisory (trained on synthetic data in this build).
- **Grade** submissions with feedback; regrades keep their history.
- **Extensions**: approve, reject or counter-offer. Long extensions go to the course coordinator.
- **Late policy**: none, grace period only, or per-day penalty with cap and hard cut-off; waivers need a reason.
- **Announcements and discussions** for your sections.


**New on 2026-11-07.** *Assessments → Manage* edits an assessment (dates, effort, weight, instructions),
sets its **late policy** (grace period, penalty per day, maximum penalty, cut-off), publishes it now or at a
set time (clash and overload warnings must be confirmed), cancels it with a reason, and shows students'
own time estimates as class totals (hidden below the minimum group size). Projects have **Milestones**
(deadlines, weight, progress, dependencies). In grading, **Waive late penalty** records a reason.
*Course management* lists your sections: enrol or remove students by email, import a roster CSV (you see a
preview first) and add teaching assistants with exactly the permissions you choose.

## Teaching assistant

![TA dashboard](../../screenshots/teaching_assistant/teaching-assistant-1440.webp)
Grading queue and section activity for the sections you're assigned to, limited to the rights your instructor
granted (for example grading but not publishing).

## Course coordinator

![Coordinator dashboard](../../screenshots/coordinator/coordinator-1440.webp)
Program-wide load by week and course, clashes, and the **deadline-swap** and long-extension decisions routed to
you. Use cohort heatmaps to spot weeks where several courses pile up.

## Department head

![Department head dashboard](../../screenshots/department_head/department-head-1440.webp)
Department aggregates only: load concentration, on-time and completion rates (with numerator, denominator and
cohort), estimate accuracy, trends, and how many students are at each early-warning level (no names; hidden when
the group is smaller than the minimum size). Small groups are hidden for privacy. **Analytics** offers PDF and Excel
exports that match the screen (exports are audited).

## Academic advisor

![Advisor dashboard](../../screenshots/advisor/advisor-1440.webp)
Your advisees with risk level and the reasons behind it (missed or late work, grade trend, overload). Open a
student to see detail if they allow it (otherwise a summary), and record **interventions** (meeting, email, call,
referral, study plan) and their outcome. Risk is a prompt for a conversation, never a decision; the source (model or rules) is shown.


**Escalation alerts** at the top of *Notifications* list students the rules flagged for you, with the reasons;
**Acknowledge** records that you've looked at it. Alerts never change grades or access. At-risk tables show
whether a score came from the **Model** or the **Rules**.

## Parent / guardian

![Guardian dashboard](../../screenshots/parent/parent-1440.webp)
A read-only view of what the student consented to share (for example upcoming deadlines and progress). Links
must be verified and consented, and the student can end them. Risk scores are never shown.

## Registrar / exam controller

![Registrar dashboard](../../screenshots/registrar/registrar-1440.webp)

![Exam controller dashboard](../../screenshots/exam_controller/examinations-1440.webp)
**Terms & holidays**: **New term** (code, name, start and end dates), the pencil to edit a term's name or dates,
the archive button to make a term and its courses read-only (asks first; can't be undone from the web UI), and
**Add holiday** / the bin icon to record or remove closures. The study planner and alternative-date suggestions
skip holidays. Every change is audited. Other staff with exam access see the page read-only.
**Examinations**: schedule exam sessions, see overlap and same-day clashes per cohort, and publish the
timetable; publishing is blocked while overlaps remain unless you confirm, and students are notified.

## System administrator

![Admin dashboard](../../screenshots/admin/admin-1440.webp)
**Users** (invite, which sends a confirmation link; disable; reset 2FA with a reason), **Registration keys**
(issue a key for a student or staff role and scope, single or limited use, valid 1–90 days; the key is shown once; revoke
any time; you can't issue keys for administrator access you don't hold yourself), **Roles & permissions**
(built-in and custom roles; you can't grant more than you hold), **Admin → Configuration**: *System thresholds* (workload bands, clash window,
late-policy defaults, escalation, suppression size), *Academic calendar* (links to Terms & holidays),
*Notification templates* (pencil to reword an event notification using only the listed `{placeholders}`;
*Reset to default* restores the release wording; security messages such as sign-in codes and password resets are
locked), and *All settings* (every institution setting, including reminder offsets, weekend days, study-plan
buffer, sign-up switches and email domains, guardian field ceiling and risk rules; switches, number boxes or JSON;
*Reset* restores the default). Every change is validated by the server and audited with before/after values. **ML models** (train a candidate,
review metrics, confusion matrix and feature importance, activate with the synthetic-data acknowledgement,
retire, watch drift), **Audit log**.

![ML models](../../screenshots/admin/ml-models-1440.webp)

![Registration keys](../../screenshots/admin/registration-keys-1440.webp)


*Course management* creates courses (department, term, code, title, credits) and sections (with an optional
cohort), assigns instructors and TAs by email, and manages rosters. The sign-in page lists institutional SSO
providers with their real status; none is configured in this deployment.

## Super administrator

![Super administrator dashboard](../../screenshots/superadmin/super-admin-1440.webp)

Everything a system administrator can do (the **Admin console** is one click away), plus the **Super admin**
page, which is the super administrator's home: how many super and system administrators there are, which
privileged accounts don't use two-step sign-in, privileged changes in the last 7 days, and the
**Administrators** list. Only a super administrator can grant or remove administrator access (by account email);
nobody can change their own access, and the last super administrator can't be removed. Every change is audited.

## Support / helpdesk

![Support dashboard](../../screenshots/support/support-1440.webp)
The ticket queue with priorities and status; reply to the requester or add **internal notes** they can't see;
status changes notify the requester. You can look up users (audited) but can't change academic records.

## ML insight card (every role)

Each dashboard ends with an **ML insight card** built on a model made for that role:

| Role | Card | What it tells you |
|---|---|---|
| Student | Your forecast and personal estimates | Busy weeks ahead and how long *you* typically take |
| Instructor | Estimate calibration and section risk | How your estimates compare with students' real hours |
| Teaching assistant | Your grading queue | Marking time waiting, per assessment |
| Course coordinator | Expected extension requests | Which upcoming deadlines will draw the most extension requests |
| Department head | Estimate accuracy and risk (department) | Where estimates are systematically off; risk distribution |
| Academic advisor | Who to check in with | Advisees to contact, with plain reasons |
| Parent / guardian | Busy weeks ahead | How busy the student's coming weeks look (never grades or risk) |
| Registrar | Exam slot advisor | Exams likely to clash, and a better nearby day |
| System administrator | Unusual sign-in activity | Accounts to review in the audit log (nothing is locked automatically) |
| Support / helpdesk | Ticket triage suggestions | Tickets whose category or priority may be wrong | The badge says where the answer came from: **ML** (a validated model) or **Rules**
(the documented fallback). These are suggestions to support people's judgement; they never decide grades,
deadlines, discipline or eligibility. In this build the models were trained on synthetic data.

## Accessibility

Everything works with a keyboard; focus is always visible; charts have table alternatives; the heatmap supports
arrow keys; colours meet WCAG AA contrast; layouts work down to 390 px wide phones. Motion is reduced if your
system asks for it.

## What "Simulated" means

Where the institution hasn't connected a real provider (email, SMS, SSO, Google/Microsoft calendar), the system
runs the full flow against a local stand-in and labels it **Simulated**. Nothing is sent outside the system.
