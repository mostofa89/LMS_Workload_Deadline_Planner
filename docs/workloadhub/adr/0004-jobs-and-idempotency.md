# ADR-0004: Jobs, scheduling and idempotency

Status: Superseded in part by ADR-0010 (RQ + custom scheduler replaced by Celery + Beat; the ledger and idempotency rules below still apply)

**Decision.** RQ workers on Redis. A scheduler process ticks each minute and enqueues periodic jobs; a Redis `SET NX EX` leader lock means only one replica enqueues, and deterministic RQ job ids dedupe in Redis. Every job body runs under the `job_runs` ledger with a unique `(job_name, run_key)` (e.g. `send_reminders/20261104T1005`): a run succeeds at most once, a failed run may be retried. Business steps are idempotent too: unique keys on notifications (`reminder:{assessment}:{student}:{effective_due}:{offset}`), deliveries, escalation alerts, clash records and calendar sync records. Deliveries retry with exponential backoff (60 s × 2^(n-1), 5 attempts by default) and then fail visibly.

**Consequences.** Jobs never coordinate through process memory. Losing Redis loses queued work, not state: the next scheduler tick recomputes what is due from the database. Report generation re-checks authorization inside the job.
