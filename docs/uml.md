# UML diagrams

Mermaid sources (render on GitHub, or see the pre-rendered SVGs in `diagrams/`). All diagrams describe the
code as built; names match modules, tables and endpoints.

## 1. Use case diagram

Every actor also uses **Sign up** (students directly, parents with a student's code, staff with a
registration key), **Sign in (password, optional 2FA, email verification)**, **notifications**, **profile &
preferences** and their role's **ML insight card**; those shared use cases are left out of the drawing to keep
it readable.

```mermaid
flowchart LR
  Student([Student])
  Instructor([Instructor])
  TA([Teaching Assistant])
  Coord([Course Coordinator])
  Head([Department Head])
  Advisor([Academic Advisor])
  Guardian([Parent / Guardian])
  Registrar([Registrar])
  Admin([System Administrator])
  Helpdesk([Support / Helpdesk])

  subgraph System["LMS Workload & Deadline Planner"]
    UC2((Workload dashboard<br/>& heatmap))
    UC3((Plan study time,<br/>track time))
    UC4((Submit work))
    UC5((Request extension))
    UC16((Boards, announcements,<br/>threads))
    UC15((Support tickets))
    UC6((Create & publish<br/>assessment))
    UC7((Grade submissions))
    UC8((Decide extension))
    UC9((Balance load,<br/>deadline swaps))
    UC10((Department analytics<br/>& exports))
    UC11((At-risk review,<br/>interventions))
    UC12((Read-only<br/>student view))
    UC13((Terms, holidays,<br/>exam timetable))
    UC14((Users, roles, settings,<br/>audit, ML models))
  end

  Student --- UC2 & UC3 & UC4 & UC5 & UC16 & UC15
  Instructor --- UC6 & UC7 & UC8 & UC16
  TA --- UC7 & UC16
  Coord --- UC8 & UC9
  Head --- UC10
  Advisor --- UC11
  Guardian --- UC12
  Registrar --- UC13
  Admin --- UC14
  Helpdesk --- UC15
```

## 2. Class diagram (core domain)

```mermaid
classDiagram
  direction LR
  class User { uuid id; email; full_name; timezone; email_verified_at; disabled_at }
  class UserRole { role_id; scope_type; scope_id; granted_capabilities }
  class Role { key; name; is_system }
  class Section { code; course_id; cohort_id }
  class Course { code; title; term_id; department_id }
  class Term { code; starts_on; ends_on; timetable_published_at }
  class Enrollment { section_id; student_id; status }
  class InstructorAssignment { section_id; instructor_id }
  class TAAssignment { section_id; ta_id }
  class Assessment { kind; title; due_at; weight; estimated_effort_hours; status; version }
  class Submission { assessment_id; student_id; submitted_at; is_late }
  class Grade { submission_id; raw_score; adjusted_score; feedback; version }
  class ExtensionRequest { assessment_id; student_id; requested_due_at; state }
  class DueDateOverride { assessment_id; student_id; due_at }
  class WorkloadEstimate { assessment_id; hours; source }
  class EffortLog { student_id; assessment_id; hours }
  class StudyPlan { student_id; horizon_start; horizon_end; superseded_at }
  class StudyBlock { plan_id; start_at; end_at; status }
  class Notification { user_id; kind; title; read_at }
  class NotificationDelivery { channel; status; attempts; next_attempt_at }
  class ModelVersion { task; version; algorithm; status; artifact_sha256; metrics }
  class MLPrediction { task; model_version_id; output; source }
  class StudentRiskScore { student_id; level; probability; source; explanation }

  User "1" --> "*" UserRole
  Role "1" --> "*" UserRole
  Term "1" --> "*" Course
  Course "1" --> "*" Section
  Section "1" --> "*" Enrollment
  User "1" --> "*" Enrollment : student
  Section "1" --> "*" InstructorAssignment
  Section "1" --> "*" TAAssignment
  Section "1" --> "*" Assessment
  Assessment "1" --> "*" Submission
  Submission "1" --> "0..1" Grade
  Assessment "1" --> "*" ExtensionRequest
  ExtensionRequest ..> DueDateOverride : approval writes
  Assessment "1" --> "*" WorkloadEstimate
  Assessment "1" --> "*" EffortLog
  StudyPlan "1" --> "*" StudyBlock
  User "1" --> "*" Notification
  Notification "1" --> "*" NotificationDelivery
  ModelVersion "1" --> "*" MLPrediction
  User "1" --> "*" StudentRiskScore
```

Controllers (one per module) operate on these models; see `mvc-architecture.md`.

## 3. Sequence diagrams

### 3.1 Sign-in with optional 2FA, then refresh rotation

```mermaid
sequenceDiagram
  autonumber
  participant B as Browser (SPA)
  participant N as Nginx
  participant A as API (identity)
  participant D as PostgreSQL
  B->>N: POST /api/v1/auth/login {email, password}
  N->>A: proxied (X-Forwarded-For = client IP)
  A->>A: rate limit + failure throttle check
  A->>D: load user, Argon2id verify (dummy hash if unknown)
  alt wrong password or unknown email
    A-->>B: 401 INVALID_CREDENTIALS (identical for both)
  else email not verified
    A-->>B: 403 EMAIL_NOT_VERIFIED (only after a correct password)
  else 2FA enrolled or required for role
    A-->>B: 200 {status: mfa_required, mfa_token (5 min)}
    B->>A: POST /auth/mfa/verify {mfa_token, totp | email | recovery}
  end
  A->>D: create session + refresh token digest, audit auth.login
  A-->>B: access token (body, memory only) + HttpOnly refresh cookie + CSRF cookie
  B->>A: POST /auth/refresh (cookie + X-CSRF-Token, Origin allow-listed)
  A->>D: token unused? rotate : revoke whole family + audit reuse
```

### 3.2 Asynchronous notification delivery (publish → student)

```mermaid
sequenceDiagram
  autonumber
  participant I as Instructor (SPA)
  participant A as API
  participant D as PostgreSQL
  participant R as Redis
  participant W as Celery worker (default)
  participant S as Student (SPA, WebSocket)
  I->>A: POST /assessments/{id}/publish {confirm_warnings}
  A->>D: clash check, set published, audit
  A->>D: notify(): Notification + NotificationDelivery(email, queued)
  A->>A: queue_event(user) + enqueue_after_commit("lms.deliver_now")
  A->>D: COMMIT
  A->>R: PUBLISH lms:user:<student> {type: notification}
  A->>R: send_task lms.deliver_now
  A-->>I: 200 published
  R-->>S: WebSocket push → bell count + toast (queries invalidated)
  W->>R: consume lms.deliver_now
  W->>D: SELECT due deliveries FOR UPDATE SKIP LOCKED
  W->>W: provider.send (Simulated email unless SMTP configured)
  W->>D: status = simulated / sent (or retry with backoff)
  Note over W,D: Beat runs lms.process_deliveries every minute as the safety net
```

### 3.3 Extension request and decision

```mermaid
sequenceDiagram
  autonumber
  participant St as Student
  participant A as API (extensions)
  participant D as PostgreSQL
  participant In as Instructor
  participant Co as Coordinator
  St->>A: POST /extensions {assessment, requested_due_at, reason}
  A->>D: one open request per (student, assessment), event "requested"
  A-->>In: notification
  In->>A: POST /extensions/{id}/decide {approve}
  A->>D: SELECT … FOR UPDATE (second decision → 409)
  alt days > coordinator threshold
    A->>D: state = pending_coordinator
    A-->>Co: notification
    Co->>A: POST /extensions/{id}/decide {approve}
  end
  A->>D: state = approved, DueDateOverride for this student
  A-->>St: notification, reminders, workload, calendar and late policy use the new date
```

### 3.4 ML risk scoring with fallback

```mermaid
sequenceDiagram
  autonumber
  participant B as Beat
  participant M as Celery worker (ml)
  participant D as PostgreSQL
  participant F as Model volume
  B->>M: lms.score_risk (nightly)
  M->>D: active ModelVersion for task "risk"?
  alt active version
    M->>F: load artifact, verify SHA-256 and path
    M->>M: predict + local explanation (top contributions)
    M->>D: StudentRiskScore(source=ml) + MLPrediction
  else none, or artifact refused
    M->>M: documented rule-based levels
    M->>D: StudentRiskScore(source=rule) + MLPrediction(model_version=null)
  end
  Note over D: Advisors see level + reasons, nothing is decided automatically
```

## 4. Activity diagrams

### 4.1 Publishing an assessment

```mermaid
flowchart TD
  S([Instructor saves draft]) --> V{Valid?<br/>weight, dates, effort}
  V -- no --> E[Show field errors] --> S
  V -- yes --> C[Compute clashes & overload<br/>for every enrolled cohort]
  C --> W{Warnings?}
  W -- no --> P[Publish now or at release_at]
  W -- yes --> A[Show warnings +<br/>ranked alternative dates]
  A --> Q{Instructor choice}
  Q -- pick another date --> S
  Q -- confirm anyway --> P
  P --> N[Notify students<br/>in-app now, email via worker]
  N --> R[Reminders scheduled<br/>7d / 3d / 24h / 2h]
  R --> X([Done])
```

### 4.2 Smart study planner

```mermaid
flowchart TD
  S([Student: Plan my week]) --> L[Load open assessments with<br/>effective due dates and remaining effort]
  L --> O[Order by due date, then weight]
  O --> K[For each task, walk backwards from<br/>due - buffer through free slots]
  K --> F{Slot allowed?<br/>study day, window, not class,<br/>not quiet hours, not holiday}
  F -- no --> K
  F -- yes --> B[Place block, reduce remaining hours]
  B --> D{Task fully placed?}
  D -- no --> K
  D -- yes --> M{More tasks?}
  M -- yes --> K
  M -- no --> U[Report unscheduled hours<br/>and missing buffers]
  U --> P[Save StudyPlan; supersede previous;<br/>keep accepted and moved blocks]
  P --> X([Student accepts / moves / deletes blocks])
```

### 4.3 ML model lifecycle

```mermaid
flowchart TD
  T([Admin: Train candidate]) --> Q[Task queued on ml queue]
  Q --> G[Generate labelled synthetic data<br/>80/20 split, grid search on train]
  G --> E[Evaluate once on held-out split]
  E --> S[Save artifact + SHA-256;<br/>ModelVersion status = candidate]
  S --> R{Gate passed?}
  R -- no --> K[Stays candidate; cannot activate]
  R -- yes --> H{Admin activates and<br/>acknowledges synthetic data?}
  H -- no --> K
  H -- yes --> A[Previous active retired;<br/>new version active]
  A --> M[Monitoring: volume, fallback share,<br/>drift PSI per feature]
  M --> D{Drift or problems?}
  D -- yes --> X[Admin retires → rule-based fallback]
  D -- no --> M
```
