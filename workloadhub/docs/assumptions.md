# Assumptions register

Each assumption is configurable unless marked otherwise. Owner to confirm = who at the institution should sign it off.

| ID | Assumption | Impact if wrong | Config key | Owner to confirm |
|---|---|---|---|---|
| A-01 | The "Features and Roles" brief and the `.avif` visual reference were **not supplied** with the request; this prompt (which takes precedence) was used as the full baseline. | Features in the brief but not in the prompt are missing. | – | Product owner |
| A-02 | Single institution (multi-tenant ready, isolation not claimed). | Multi-institution needs ADR-0001 follow-up. | – | Architecture |
| A-03 | Workload ratio bands: Light `r < 0.5`, Moderate `0.5 ≤ r < 0.8`, Heavy `0.8 ≤ r ≤ 1.0`, Overloaded `r > 1.0` (the brief's "50–80%" and "80–100%" overlap at 80%; 80% is Heavy, 100% is Heavy). | Labels at exact boundaries. | `workload.thresholds`, `workload.daily_thresholds` | Academic policy |
| A-04 | Effort is spread evenly over the 7 days before the due date (or from release, if later); hours are attributed per local day by time overlap. | Week totals shift between adjacent weeks. | `workload.spread_days` | Academic policy |
| A-05 | Default available hours: 20/week, 4/day, until the student sets them. | Levels for students who never set them. | User preferences | Student services |
| A-06 | Clash: major = weight ≥ 15% or type exam/project; "within 24 hours" is inclusive; "same day" uses the institution time zone. | Clash counts near boundaries. | `clash.*` | Coordinators |
| A-07 | Alternative dates: ±7 days, same time of day, skipping weekend days (default Sat/Sun; Bangladesh institutions may prefer Fri/Sat) and holidays. | Suggestions on locally inappropriate days. | `clash.suggestion_range_days`, `calendar.weekend_days`, holidays | Registrar |
| A-08 | Default late policy: 15-minute grace, 10% per started day after grace, capped at 50%, closed 120 h after the effective due date. "No late work" refuses after grace. Hard cutoff measured from the effective due date. | Penalties. | `late.default_policy`, course/assessment policies | Academic policy |
| A-09 | Extensions longer than 7 days also need a Course Coordinator; maximum 60 days. Decision comments ≥ 5 characters. | Routing. | `extensions.coordinator_threshold_days` (60-day cap is code) | Coordinators |
| A-10 | An approved extension sets `effective_due = max(base due, extension due)`; later class-wide reschedules never shorten an extension. | Edge cases after reschedules. | – (rule) | Academic policy |
| A-11 | Guardian access requires staff verification **and** student consent; fields are limited to deadlines, workload level, submission status (grades off unless policy allows). | Guardian visibility. | `guardian.*` | Registrar / legal |
| A-12 | AI provider retention terms are acceptable to the institution before enabling; default is off. | Privacy. | `LMS_AI_PROVIDER`, `ai.enabled` | DPO / legal |
| A-13 | Reminder offsets 7 d / 3 d / 24 h / 2 h; only the latest applicable offset is sent (no catch-up burst). | Reminder volume. | `reminders.offsets_minutes` | Student services |
| A-14 | Escalations: notify the student on each miss; advisor + instructors at ≥ 3 misses in 30 days; advisor at early-warning level ≥ elevated. | Alert volume. | `escalation.rules`, `risk.rules` | Student services |
| A-15 | Small-cohort suppression at < 10; low-volume flag at < 5 items. | Visibility of small classes. | `analytics.min_cohort_size` (flag threshold is code) | Institutional research |
| A-16 | Instructors see aggregate cohort workload, not an individual student's cross-course workload; that is limited to the student and an assigned advisor with the student's consent. | Instructor expectations. | – (privacy rule) | DPO |
| A-17 | Password policy: ≥ 12 characters, not common, not containing the email name; no composition rules (NIST 800-63B). | Account security. | `LMS_PASSWORD_MIN_LENGTH` | Security |
| A-18 | Login throttling: 3 free failures, then 1, 2, 4… s (max 60 s), lockout 15 min at 10 failures per account / 50 per IP. | Lockout friction. | `LMS_LOGIN_*` | Security |
| A-19 | Load profile target (unverified at scale): 10,000 students, 500 concurrent users at peak, ~300 sections per term, 6 courses per student. Measured only on a 2,000-student slice on 2 vCPU. | Capacity planning. | – | Infrastructure |
| A-20 | Retention: expired sessions/OTP/reset tokens deleted after 30 days; simulated message bodies scrubbed after 7 days; audit retained indefinitely (institution to set). | Storage, privacy. | `retention_cleanup` job (code) | DPO |
| A-21 | Locale: English templates; the template table and `Intl` formatting are localization-ready; time zone shown on every deadline. | Other languages need translations. | `users.locale` | Product |
