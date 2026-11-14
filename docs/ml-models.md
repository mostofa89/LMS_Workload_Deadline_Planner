# ML model documentation

> **Read this first.** No real student data exists in this build. Every model version is trained on
> **synthetic data** generated from the documented assumptions below, and every version, prediction and
> screen says so. The metrics show that the pipelines recover the assumed relationships; they are **not**
> evidence of accuracy for any real institution and must not be cited as such. All outputs are advisory: no
> grade, extension, enrolment or disciplinary decision is ever made automatically.

Code: `backend/app/controllers/ml.py` (framework: features, synthetic data, pipelines, registry, explanations, drift) and the ML sections of `models.py`, `views.py`, `controllers.py` and `schemas.py`.
Evidence: `evidence/ml-offline-evaluation.txt`. Tests: ML-TEST-001…024.

## In plain words

WorkloadHub uses machine learning to **suggest**, never to decide. Each role gets a prediction card on its
dashboard, and risk analysis helps staff notice students who may need a conversation.

- **What the models predict.** How likely a student is to miss work or to be at academic risk (low, medium or
  high, with reasons); how many hours an assessment will really take; how heavy a student's coming weeks
  will be; how far instructors' estimates usually are from reality; how long grading will take; how many
  extension requests a deadline will attract; which weeks are busy for a guardian's student; which exam days
  cause clashes; unusual sign-in activity; and which category and priority a support ticket belongs to.
- **How risk is worked out.** Rules and the risk model look at the last six weeks: missed and late
  submissions, completion rate, grade level and trend, planned workload against available time, extensions
  and effort overruns. The result is a level plus the reasons behind it ("2 missed assessments", "overloaded
  next week"), shown only to the student's instructors, coordinators and assigned advisor. Advisors see detail
  only if the student allows it; department heads see counts only; guardians never see risk.
- **Rules or model.** Every card says where its answer came from. With no activated model, a documented rule
  answers and the card says **"rule fallback"**. A model is used only after an administrator trains it,
  checks its held-out results (it must beat a simple baseline) and activates it, acknowledging that it was
  trained on synthetic data.
- **What it never does.** No prediction changes grades, eligibility, access or discipline. Predictions are
  recorded and monitored for drift, and the models are trained on **synthetic** data: the numbers below show
  the pipeline works, not how accurate it would be for real students.

## Common protocol

1. **Data**: the synthetic-data section of `app/controllers/ml.py` generates a labelled frame (`data_label = "synthetic"`), seeded and
   reproducible. Missing values are injected where real data would be missing (grades for new students,
   difficulty ratings, effort history).
2. **Split**: 80/20, stratified for classification, fixed seed. The test split is never used for tuning.
3. **Pipeline** (`pipelines.preprocessor`): numeric → median imputation + missing indicator → standard
   scaling; categorical → one-hot (unknown categories ignored). Preprocessing lives inside the pipeline, so
   training and serving cannot diverge.
4. **Model selection**: several candidate algorithms, each tuned with `GridSearchCV` (5-fold, 3 in fast
   mode) on the training split; the best mean CV score wins (leaderboard stored with the version).
5. **Evaluation**: once, on the held-out split; metrics stored on the `model_versions` row.
6. **Gate** (`pipelines.GATES`): thresholds a candidate must meet before it may be activated (below).
7. **Registry** (`registry.py`): artifact written with joblib into `LMS_MODEL_DIR`, SHA-256 stored on the
   version; every load re-hashes and checks the path is inside the model directory (tampered or moved
   artifacts are refused, ML-TEST-007, and the service falls back to rules).
8. **Activation**: a human (`ml.manage`, administrators) activates a candidate. The API refuses unless the gate
   passed **and** the request acknowledges synthetic training data. One active version per task is enforced by
   a partial unique index; activating retires the previous one. All lifecycle actions are audited.
9. **Serving**: predictions are recorded in `ml_predictions` (task, version or null for fallback, features,
   output, latency, source). Explanations: global permutation importance (stored at training) and local
   contributions by baseline substitution (each feature replaced by its training median/mode; the change in
   the predicted score is that feature's contribution).
10. **Monitoring**: prediction volume, fallback share, and drift per feature as the Population Stability
    Index between the training baseline and recent production inputs of **that version** (bands: < 0.1 stable,
    0.1–0.25 moderate, > 0.25 drift; fewer than 30 rows → "insufficient data").
11. **Fallback**: with no active version (or a refused artifact) the documented rule-based method answers and
    the response is labelled `source: "rule"`.

Training runs on the dedicated `ml` Celery queue (`worker-ml`, concurrency 1), so it never delays
notifications.

## Model 1: Academic risk classification (REQ-ML01)

| Item | Value |
|---|---|
| Output | `low` / `medium` / `high` + class probabilities + top reasons |
| Users | Advisors (assigned students), coordinators, early-warning list; never guardians |
| Features (window: last 42 days) | `missed_rate`, `late_rate`, `completion_rate`, `grade_mean`, `grade_trend`, `workload_ratio` (next 2 weeks planned/available), `extension_rate`, `effort_ratio` |
| Synthetic assumption | A latent score rises with missed and late work, extensions, sustained overload and effort overrun, and falls with grades and an improving trend; classes cut at the 60th/85th percentiles (~60/25/15%) |
| Candidates | Logistic regression (balanced), random forest (balanced), histogram gradient boosting |
| Selection metric | Macro F1 (5-fold CV) |
| Gate | macro F1 ≥ 0.60 and macro ROC-AUC (OvR) ≥ 0.75 |
| Held-out result (synthetic, 3 000 rows) | **Logistic regression (C = 0.1)**: macro F1 **0.7225**, ROC-AUC **0.9112**, PR-AUC macro 0.7942, PR-AUC(high) 0.8796; recall high 0.79, medium 0.67, low 0.78 → **gate PASS** |
| Fallback | Rule-based early-warning levels from the analytics module (none→low, watch→medium, elevated→high, high→high) with the triggered rules as reasons |
| Schedule | Nightly `lms.score_risk` → `student_risk_scores`; weekly `advisor_risk_review` digest |

The medium class is the hardest (precision 0.50): by construction it sits between two thresholds of a noisy
score. Advisors see it as "worth a conversation", not as a label.

## Model 2: Assignment effort prediction (REQ-ML02)

| Item | Value |
|---|---|
| Output | Predicted hours for an assessment, shown to the instructor beside their own estimate |
| Features | numeric: `weight`, `max_marks`, `difficulty` (may be missing), `instructor_estimate`, `days_open`, `milestones`, `description_len` (log1p); categorical: `kind`, `submission_type` |
| Synthetic assumption | True hours depend on type, weight, difficulty and time open; instructor estimates are noisy and biased low for labs (×0.70) and projects (×0.65) |
| Candidates | Linear regression, random forest regressor, gradient boosting regressor |
| Selection metric | MAE (5-fold CV) |
| Gate | R² ≥ 0.30 and MAE better than the instructor-estimate baseline |
| Held-out result | **Random forest (200 trees, min leaf 5)**: MAE **1.93 h** vs baseline 2.93 h, RMSE 3.25, R² **0.904** → **gate PASS** |
| Use | Advisory only: the instructor estimate remains the planning input unless the instructor changes it; both are kept in `workload_estimates` history (source `instructor` / `ml`) |

## Model 3: Workload forecasting (REQ-ML03)

| Item | Value |
|---|---|
| Output | Expected actual hours per student-week + probability of overload (actual > available) + high-pressure weeks |
| Features | `scheduled_hours`, `major_count`, `course_count`, `available_hours`, `prior_week_actual`, `effort_ratio` |
| Synthetic assumption | Actual = scheduled × personal effort ratio + crunch effect from several majors + carry-over from last week |
| Candidates | Regressor: linear regression, gradient boosting regressor; classifier: logistic regression |
| Gate | weekly-hours R² ≥ 0.30 and overload ROC-AUC ≥ 0.75 |
| Held-out result | **Gradient boosting (300 trees, depth 3, lr 0.05) + logistic regression (C = 10)**: hours MAE **2.20** vs scheduled-hours baseline 3.81, R² **0.907**; overload ROC-AUC **0.975**, F1 0.870, Brier 0.055 → **gate PASS** |
| Fallback | Scheduled hours from the workload engine and the rule level (Light…Overloaded) |

## Model 4: Effort estimation analysis (REQ-ML04)

| Item | Value |
|---|---|
| Output | Calibration of instructor estimates: expected actual/estimate ratio by assessment kind, flagged when systematically under- or over-estimated |
| Features | `instructor_estimate`, `kind` |
| Method | Huber regression (robust to outliers) calibrating actual from estimate × kind |
| Gate | MAE better than the raw-estimate baseline |
| Held-out result | **Huber (ε = 1.2)**: MAE **1.93** vs baseline 2.69, R² 0.857. Median actual/estimate by kind recovers the planted bias: project 1.55, lab 1.37, presentation 1.22, assignment 1.03, quiz 0.98, exam 0.99 → **gate PASS** |
| Privacy | Groups with fewer than the suppression threshold of effort reports are not shown |

## Model 5: Support-ticket triage (REQ-ML08)

| Item | Value |
|---|---|
| Output | Suggested category (account, access, extension dispute, deadline, technical, other) and priority (low … urgent) for each open ticket; shown to helpdesk only when it differs from the ticket's current values |
| Features | Ticket subject + description text (TF-IDF word 1–2-grams) |
| Synthetic assumption | Requests use vocabulary typical of their category; urgency shows in phrases about imminent deadlines or being locked out; overlapping vocabularies and filler words keep it non-trivial |
| Model | TF-IDF + logistic regression (balanced), one classifier per target |
| Gate | category macro F1 ≥ 0.70 and priority macro F1 ≥ 0.55 |
| Held-out result | category macro F1 **0.957**, priority macro F1 **0.928** → **gate PASS** (`evidence/ml-offline-evaluation.txt`) |
| Fallback | Keyword rules; the card says "Rules" |

## Models 6–10: one dedicated model for each remaining role (REQ-ML09)

Models 1–5 already served students, instructors, department heads, advisors and helpdesk. Models 6–10 give
the other five roles a model built for their job instead of a shared forecast. Same protocol as above
(labelled synthetic data, 80/20 split, grid search on the training split, one held-out evaluation, gate,
SHA-256 artifact, rule fallback). Every gate also requires **beating a documented baseline**, so a model that is
no better than a simple rule can't be activated. Results below: full grids, 3,000 synthetic rows, seed 7
(`evidence/ml-offline-evaluation.txt`).

| # | Role | Task | Predicts | Features | Model selected | Held-out result | Baseline (rule) | Gate |
|---|---|---|---|---|---|---|---|---|
| 6 | Teaching assistant | `grading` | Minutes to mark one submission | max marks, weight, answer length, file attached, late, effort estimate; type, submission type | Gradient boosting | MAE **3.35 min**, R² **0.83** | type median: MAE 5.56, R² 0.56 | R² ≥ 0.40 and beat baseline: **PASS** |
| 7 | Course coordinator | `extension_demand` | Extension requests per 100 students for an assessment | weight, effort, days open, other majors due that week, students' load ratio that week, weekend due; type | Histogram GB (Poisson loss) | MAE **2.09** per 100, R² **0.60** | type median: MAE 2.88, R² 0.05 | R² ≥ 0.25 and beat baseline: **PASS** |
| 8 | Parent / guardian | `week_pressure` | Probability the coming week is high-pressure for the student | **only guardian-visible fields**: deadlines, majors, exams, scheduled hours, courses with work, busy days | Logistic regression | ROC-AUC **0.90**, F1 0.78 | "> 20 scheduled hours": AUC 0.80 | AUC ≥ 0.75 and beat baseline: **PASS** |
| 9 | Registrar | `exam_slot` | Probability an exam on a given day causes clashes or an overloaded exam week | same-day overlap, adjacent-day overlap, exams per student that week, scheduled hours, days to term end; weekday | Logistic regression | ROC-AUC **0.81**, F1 0.69 | weighted overlap: AUC 0.80 | AUC ≥ 0.75 and beat baseline: **PASS** (modest gain; see note) |
| 10 | System administrator | `login_anomaly` | Unusual sign-in activity per account-day | failed / successful sign-ins, distinct IPs, new IPs, night share, failed 2FA codes, reset requests | Isolation Forest (unsupervised) | ROC-AUC **0.99**, PR-AUC 0.83, recall 0.92 | fixed thresholds: AUC 0.83, PR-AUC 0.32 | AUC ≥ 0.85 and beat baseline: **PASS** |

Design notes, including what went wrong first and was fixed:

- **Guardian privacy by construction.** Model 8 never sees grades, risk scores, study logs or personal pace;
  its feature list is fixed and checked by a test (ML-TEST-021). Hidden factors (the student's pace and
  available time) are part of the synthetic truth, which is why it is good but not perfect.
- **Exam slot (model 9) only beats its rule modestly** (0.81 vs 0.80). The rule is already sensible; the model
  adds the interaction between overlap and an already-crowded week. On small samples it may not beat the rule,
  and then the gate refuses activation and the rule keeps answering, which is the intended behaviour. The first
  synthetic design made overlap rare and noisy (AUC 0.71, gate failed); it was redesigned so overlap occurs as
  often as in real timetables.
- **Sign-in anomaly (model 10) is unsupervised.** It learns ordinary behaviour without labels; the injected
  labels are used only to pick the alert threshold (contamination, by flagged-F1 on a validation slice) and to
  evaluate. The first synthetic design injected only anomalies that the fixed-threshold rule catches by
  construction (rule AUC 1.0, a circular test); it was redesigned with benign days that trip rules (a forgotten
  password, a new network) and attacks that stay under the thresholds (slow credential stuffing, a quiet
  night-time takeover, token replay). The card lists accounts to **review** in the audit log; nothing is
  locked or changed automatically.
- **Real data later.** Models 6 and 7 would be retrained from logged marking times (not recorded today) and
  real extension counts; model 10 from the institution's own audit log, which it already reads.

## ML for every role (REQ-ML06)

Every dashboard ends with an **ML insight card** (`GET /api/v1/ml/insights/{role}`, only for roles the caller
holds), built on that role's **own** model. Each card is computed from the caller's own data scope, labelled
with its source (ML model, personal model, or rules) and carries the advisory disclaimer.

| Role | Card | Dedicated model |
|---|---|---|
| Student | Your forecast and personal estimates | Model 3 (workload forecast) + the student's **personal** effort model |
| Instructor | Estimate calibration and section risk | The instructor's **personal** calibration model + Model 2 (effort) on the assessment page |
| Teaching assistant | Your grading queue | **Model 6** (grading time) over ungraded submissions in the TA's sections |
| Course coordinator | Expected extension requests | **Model 7** (extension demand) for upcoming deadlines in the program |
| Department head | Estimate accuracy and risk (department) | Model 4 (estimation analysis) + Model 1 distribution, aggregates only, small groups suppressed |
| Academic advisor | Who to check in with | Model 1 (risk) for assigned advisees with **plain-language reasons** |
| Parent / guardian | Busy weeks ahead | **Model 8** (week pressure), guardian-visible fields only; **never risk** |
| Registrar | Exam slot advisor | **Model 9** (exam slot) for upcoming exams, with a better nearby day when one exists |
| System administrator | Unusual sign-in activity | **Model 10** (sign-in anomaly) over the last 7 days of the audit log (+ a model-health line) |
| Support / helpdesk | Ticket triage suggestions | Model 5 (triage) over open tickets |

Card predictions are recorded (at most once per subject every 6 hours) so that drift and fallback share are
monitored for every model on the ML models page.

## Personal models (REQ-ML07)

Two kinds of model are fitted **per person** (`personal_models` table, one row per user and kind):

- `student_effort`: how long each type of work really takes this student relative to the instructor's
  estimate (from their own effort reports).
- `instructor_estimate`: how this instructor's estimates compare with the hours their students report, per
  assessment type.

Method: each observation is the log ratio actual/estimate. The person's overall effect and each type's
effect are **partially pooled** (empirical Bayes) towards the population with τ = 3 pseudo-observations, so
someone with little history gets population-like answers, never extreme ones. Below 3 observations the card
shows the population pattern and says so. Quality is reported as leave-one-out MAE in hours against the plain
estimate. Refit nightly (`lms.train_personal_models` on the `ml` queue) and on demand from the card's
**Refit** button (rate-limited to 5 per hour per user).

## Reproducing the results

```bash
cd backend && LMS_ENV=test python - <<'PY'
from app.controllers.ml import synthetic as S, pipelines as P
r = P.train_risk(S.risk_frame(3000), seed=7)
print(r.algorithm, r.metrics["macro_f1"], P.gate_failures("risk", r.metrics))
PY
```

Or in the app: Administration → ML models → *Train candidate* (queued to `worker-ml`), review the metrics,
confusion matrix and feature importance, then *Activate* with the synthetic-data acknowledgement.

## Governance and limits

- Synthetic data only; before any real use, retrain on institutional data under the institution's data
  governance, re-evaluate per subgroup for fairness, and run a pilot with advisors.
- No automated consequential decisions; every ML output is shown with its source and reasons.
- Guardians never see risk; department heads see aggregates only; small groups are suppressed.
- Features exclude protected attributes; they are behavioural/academic signals only.
- Retiring the active version immediately restores the rule-based method.
