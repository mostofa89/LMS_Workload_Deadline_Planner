# ADR-0010: Celery + Beat, WebSocket push, and an in-process ML subsystem

Status: Superseded by ADR-0013 (2026-11-15) for Celery, Beat, Redis and WebSocket. Originally accepted 2026-11-04.

**Context.** The full-stack brief names Celery, Celery Beat, Redis and WebSockets, requires notifications to be
delivered asynchronously, and requires four scikit-learn models with versioning and monitoring.

**Decision.**
1. *Celery* on Redis (broker and result backend) replaces RQ; *Celery Beat* (exactly one instance) replaces the
   leader-locked scheduler. JSON serialization only (no pickle on the wire), `acks_late`, retries with backoff,
   eager execution in tests. Two queues: `default` and `ml` (training/scoring, concurrency 1) so CPU-heavy work
   never delays notifications. The `job_runs` ledger and business idempotency keys from ADR-0004 are kept.
2. *Post-commit enqueue*: controllers register tasks on the SQLAlchemy session; they are sent only after commit
   and dropped on rollback (`app/controllers/tasks.py: enqueue_after_commit`). Deliveries are woken immediately
   (`lms.deliver_now`); the per-minute Beat sweep remains the safety net for retries and quiet hours.
3. *WebSocket* push at `/api/v1/ws` with Redis pub/sub per user (`lms:user:<id>`), so any API replica can deliver
   any event. Events are queued on the session and published after commit. Auth by first message (no tokens in
   URLs), Origin allow-list, periodic session re-validation.
4. *ML* stays inside the monolith (`app/controllers/ml.py` framework + the ML sections of the MVC files; layout per ADR-0011) with artifacts on a volume,
   integrity-checked by SHA-256. No model server: the scikit-learn models (four at the time, ten since Sprint 14) load in milliseconds, and a
   separate service would add an attack surface and deployment unit without benefit at this scale.

**Consequences.** One more process type (`worker-ml`) and Beat must be a singleton. Celery's eager mode hides
broker behaviour, so a real-worker test (JOB-02) and a stack smoke test cover it. Real-time delivery is
best-effort; the notification list is the source of truth.
