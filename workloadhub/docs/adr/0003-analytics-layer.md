# ADR-0003: One analytics layer; no pre-aggregation yet

Status: Accepted

**Decision.** `analytics/metrics.py` defines each metric (formula, numerator, denominator, period, cohort, exclusions, time zone, comparison). `analytics/service.py` computes every figure from one scoped row set (`due_items`), and dashboards, exports and the risk list call the same functions. Scope is applied in SQL. Small cohorts (<10 by default) are suppressed; low volume (<5 items) is flagged; skewed measures report median and p90; change is shown against the preceding equal-length period.

**Pre-aggregation.** Not introduced: the brief says only where measured. The load test (docs/evidence/loadtest.txt) shows student read paths are the bottleneck, not analytics. If analytics becomes a measured hotspot: a `student_day_load` table maintained on assessment/extension/submission change plus nightly rebuild, with freshness shown as "as of" (the API already returns `as_of` and `freshness`).

**Consequences.** Figures are live (`freshness: "live"`). Cost grows with scope × period; bounded by a 400-day range and 200k-row cap.
