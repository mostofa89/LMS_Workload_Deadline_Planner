# Machine-learning models (F32)

> **Read this first.** There is no real student data in this build. Every model is trained on **synthetic
> data** generated from documented assumptions, and every card says so. The metrics show that the pipelines
> recover those assumptions. They are **not** evidence of accuracy for a real institution. All outputs are
> advisory: no grade, extension, enrolment or disciplinary decision is made automatically.

Code: `backend/app/controllers/ml.py` (synthetic data, training, gates, artifacts), the FEATURE 32 sections
of `controllers.py` (cards, training job, activation) and `controller_helpers.py` (scoring, rule fallbacks,
chat), and `ModelVersion` in `models.py`.

## The 10 models: one prediction card per role

Each role's dashboard calls `GET /api/v1/app/ml/{role}`. The card uses that role's model on the caller's own
data scope. Metrics below are from a full training run (3,000 synthetic rows, seed 7, 20% held out) on
2026-11-15. Every gate passed.

| Task | Role card | Predicts | Algorithm | Held-out result | Baseline | Gate |
| --- | --- | --- | --- | --- | --- | --- |
| `deadline_miss` | Student | Chance of missing each upcoming assessment | Histogram gradient boosting | ROC-AUC 0.885 | rule "hours left > 2 × days left": 0.774 | AUC ≥ 0.75 and beats baseline |
| `grading` | Instructor, TA | Minutes to mark each submission | Gradient boosting regressor | MAE 3.64 min, R² 0.82 | type median: MAE 5.92 | R² ≥ 0.40 and lower MAE |
| `clash_day` | Coordinator | Chance each of the next 14 days becomes a clash day | Logistic regression | ROC-AUC 0.864 | weighted majors/exams rule: 0.837 | AUC ≥ 0.75 and beats baseline |
| `course_performance` | Department head | End-of-term course average | Linear regression | MAE 2.82, R² 0.81 | current average carried forward: MAE 7.95 | R² ≥ 0.40 and lower MAE |
| `risk` | Advisor | Advisee risk level and success chance | Logistic regression (3 classes) | macro F1 0.723, ROC-AUC 0.911 | — | F1 ≥ 0.60 and AUC ≥ 0.75 |
| `week_pressure` | Parent / guardian | Chance the coming week is high-pressure (guardian-visible fields only) | Logistic regression | ROC-AUC 0.917 | "> 20 scheduled hours": 0.813 | AUC ≥ 0.75 and beats baseline |
| `exam_slot` | Registrar | Conflict risk of each scheduled exam | Logistic regression | ROC-AUC 0.816 | weighted overlap rule: 0.795 | AUC ≥ 0.75 and beats baseline |
| `ticket_load` | Administrator | Support tickets per day for the next 7 days | Linear regression | MAE 3.06, R² 0.41 | same weekday last week: MAE 5.30 | R² ≥ 0.20 and lower MAE |
| `resolution_time` | Support | Hours to resolve each open ticket | Random forest regressor | MAE 7.37 h, R² 0.74 | category median: MAE 10.84 | R² ≥ 0.30 and lower MAE |
| `triage` | Support | Category and priority of each ticket from its text | TF-IDF + logistic regression | category macro F1 0.964, priority 0.932 | — | F1 ≥ 0.70 and ≥ 0.55 |

`exam_slot` beats its rule only modestly. The rule is already sensible; the model adds the interaction
between overlap and an already-crowded week.

## Lifecycle

1. **Train.** An administrator presses *Retrain* (`POST /api/v1/app/ml/retrain`, capability `ml.manage`).
   That queues one `train_model` job per task in `job_runs`. The worker (`python -m app.worker`) claims them
   one at a time and trains each on fresh synthetic data. Training all 10 takes about 100 seconds.
2. **Candidate.** Each run stores a `model_versions` row with status `candidate`, its metrics, cross-
   validation results, permutation importances and gate results, and writes the estimator with joblib into
   `LMS_MODEL_DIR`. The file's SHA-256 is stored, and every load re-checks it and that the path stays inside
   the model directory.
3. **Activate.** The operator runs `python -m app.seed activate-models [TASK ...]`. It activates the newest
   candidate per task **only if its gates passed and its artifact verifies**, and retires the previous active
   version. A partial unique index allows one active version per task. The frontend has no activation
   button, so this is a deliberate operator step.
4. **Serve.** With an active version the card says `method: "ml"` and shows the version. Without one, or if
   the artifact fails its check, a documented rule answers and the card says it is a rule fallback.

The ML models page (`GET /api/v1/app/ml/models`, `ml.read`) lists each task's active version, latest
candidate and gate failures.

## Model chat

`/api/v1/app/ml/{role}/chat` answers questions about that role's card only. The card's data goes to a local
open-source model through Ollama (`LMS_CHAT_PROVIDER=ollama`, default model `qwen2.5:3b`) with instructions
to answer only from that data. If Ollama is off or fails, built-in answers are generated from the same data.
Requests are rate-limited (`LMS_CHAT_PER_MINUTE`, default 20 per user).

Suggested questions are different for each of the 11 roles (`CHAT_QUESTIONS` in `controller_helpers.py`); the
teaching assistant and the super administrator have their own even though they read the instructor's and the
administrator's forecasts. The first suggestion names the person's own top item ("How risky is Lab report?",
"How is Nabila doing?"), and the built-in answers recognise a question about one named item.

## Reproducing the metrics

```bash
cd backend && LMS_ENV=test python - <<'PY'
from app.controllers import ml
for task in ml.TRAINERS:
    r = ml.TRAINERS[task](ml.SYNTHETIC_FRAMES[task](3000, 7), seed=7, fast=False)
    print(task, r.algorithm, ml.gate_failures(task, r.metrics) or "PASS")
PY
```

## Governance and limits

- Synthetic data only. Before any real use, retrain on institutional data under the institution's data
  governance, check results per subgroup for fairness, and pilot with advisors.
- Models trained on synthetic data can extrapolate badly on real-looking data. Example seen on the demo data:
  the department-head card forecast a 30% course average for a course currently at 70%.
- Guardians never see risk; department heads see aggregates; features exclude protected attributes.
- Removed in the rebuild because no screen used them: nightly risk scoring into the database, personal
  (per-user) models, drift monitoring pages, and five other models.
