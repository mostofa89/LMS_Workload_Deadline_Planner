# ADR-0013: One worker process and a PostgreSQL job ledger instead of Celery and Redis

Status: Accepted (2026-11-15). Supersedes the Celery and WebSocket parts of ADR-0010.

## Context

The previous backend ran Celery workers (default and ml queues), Celery Beat and Redis (broker, results,
rate limits, pub/sub for a WebSocket). The frontend never opened the WebSocket. The jobs are small and few:
reminders, deliveries, scheduled publishing, digests, escalations, report exports and occasional training.

## Decision

- `python -m app.worker` runs every job. Periodic jobs claim a period by inserting `(job_name, run_key)` into
  `job_runs` (unique), so they run once per period however many workers run. Queued work (deliveries,
  training) is claimed with `SELECT … FOR UPDATE SKIP LOCKED`.
- Report exports start right after the request through FastAPI `BackgroundTasks`; the worker sweeps any
  left behind.
- Rate limits are counted in memory per API process.
- The WebSocket endpoint is removed.

## Consequences

- Two fewer services (Redis, Beat) and three fewer dependencies; one database to back up.
- Training shares the worker with deliveries. Training all 10 models takes about 100 seconds on a development laptop, during which
  deliveries wait. Acceptable at this scale; run a second worker if it matters.
- With several API processes, the effective rate limit is the per-process limit times the process count.
  Put limits at the proxy (Caddy) if that matters.
