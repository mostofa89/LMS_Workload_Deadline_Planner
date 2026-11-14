# Deployment and operations guide

> **Status.** `docker-compose.yml` is validated (`docker compose config`), and its exact services and commands
> were run as native processes in production mode with all checks passing (`evidence/compose-smoke.txt`). The
> **images themselves were not built in the build environment** (Docker Hub is blocked there). The CI
> `compose` job builds and boots them; treat the first build on your infrastructure as a test.

## Topology (single host)

```
Internet ──TLS──▶ proxy:8080 (Caddy) ──▶ web:3000 (Next.js standalone; proxies /api/* to api:8000)
                                     └── /api/v1/ws ──▶ api:8000 (not published)
worker (default queue) · worker-ml (ml queue) · beat (1 instance) · migrate (one-shot)
db (PostgreSQL 16) · redis (Redis 7, AOF) · volumes: pg_data, redis_data, lms_files (uploads, reports, models)
```

Hardening in Compose: non-root images, read-only root filesystems with `tmpfs` for `/tmp`,
`no-new-privileges`, all capabilities dropped, only `web` publishes a port.

## First deployment

```bash
cp .env.example .env              # replace every placeholder; never commit .env
chmod 600 .env
docker compose up -d --build
docker compose ps                 # migrate exited(0); api, worker, worker-ml healthy; beat, web up
curl -fsS http://localhost:8080/api/v1/ready
```

Then create the first (super) administrator (`installation.md` → *First administrator*):
`docker compose run --rm api python -m app.seed bootstrap --slug my-uni --name "My University"`.

For TLS put your hostname in `ops/caddy/Caddyfile` (Caddy obtains certificates), or terminate TLS in front of `proxy:8080` (HSTS is sent by the API in production). Keep `LMS_COOKIE_SECURE=true`.

### Client IP and proxies (security)

Per-IP throttling, lockouts, rate limits and audit IPs depend on the client address. Caddy sets
`X-Forwarded-For` to the client address, and the API is reachable only from inside the Compose network (it trusts forwarded headers
because no one else can reach it). If you add a load balancer in front of Caddy, configure Caddy's `trusted_proxies` so the real client address
is forwarded, and never publish the `api` port. The web image bakes the API origin in at build time
(`BACKEND_ORIGIN`, default `http://api:8000`).

## Upgrades

```bash
git pull && docker compose build
docker compose up -d migrate      # runs alembic upgrade head + role sync; app services wait for it
docker compose up -d
```

Migrations are backwards-compatible within a release where possible; take a backup first (below). Rollback:
redeploy the previous images and, only if the release notes say so, `alembic downgrade <rev>`.

## Scaling

| Service | How |
|---|---|
| api | `docker compose up -d --scale api=N` behind Caddy (add a `reverse_proxy` upstream list); stateless (sessions in DB, events via Redis) |
| worker | scale freely; deliveries use `SKIP LOCKED`, periodic jobs use the ledger |
| worker-ml | keep concurrency 1 per container; scale only for many institutions |
| beat | **exactly one** instance |

### Database connection budget

`total = (api + worker + worker-ml + beat processes) × (LMS_DB_POOL_SIZE + LMS_DB_MAX_OVERFLOW) + headroom`
must stay below PostgreSQL `max_connections` (default 100). Defaults are 5 + 5. Beyond that, use PgBouncer in
transaction mode.

## Backup and restore (drilled)

```bash
DATABASE_URL=postgresql://USER:PASS@HOST:5432/lms ops/backup.sh /backups      # custom-format dump + sha256
createdb lms_restore
TARGET_URL=postgresql://USER:PASS@HOST:5432/lms_restore ops/restore.sh /backups/lms-<stamp>.dump
```

`restore.sh` verifies the checksum, restores, and prints the Alembic revision and key row counts. Drill on this
build: revision 0006, identical counts (`evidence/backup-restore-drill.txt`). Also back up the `lms_files`
volume (uploads, reports, **model artifacts**; a restored model version is refused unless its artifact's
SHA-256 matches). Recommended: nightly dumps kept 30 days, PITR (WAL archiving), quarterly restore drill.

## Monitoring

- `GET /health` liveness; `GET /ready` database + Redis (503 when degraded).
- `GET /metrics` Prometheus text per process (`lms_http_requests_total`, `lms_http_request_seconds_sum`);
  restrict it at the proxy.
- Celery: `docker compose exec worker celery -A app.controllers.tasks inspect ping`; alert on failed tasks and on
  missing `send_reminders` runs for > 15 min (Administration → System settings → Background jobs shows the `job_runs` ledger).
- Logs: JSON lines with `request_id` (returned as `X-Request-ID`); passwords, OTPs, tokens and Authorization
  headers are never logged.
- ML: Administration → ML models shows prediction volume, fallback share and drift per active version.
- Suggested alerts: `/ready` non-200; 5xx > 1 %; p95 over target; Redis memory/queue length; failed deliveries
  (`notification_deliveries.status = 'failed'`); 429 spikes (possible abuse).

## Retention and privacy

`retention_cleanup` (daily) removes expired sessions, OTP challenges, reset and verification tokens after 30 days
and scrubs simulated message bodies after 7 days. Audit retention follows institution policy (Assumption A-20).
Account anonymisation is not implemented (disable accounts instead).

## Performance

Target (A-19): p95 < 1 s for dashboard reads at 50 concurrent users on 2 vCPU. The last measurement
(previous build, `evidence/loadtest.txt`) did not meet it; the load test was **not re-run** for this build.
Tools: `ops/load_seed.py`, `ops/loadtest.py`. Next steps: a maintained per-student-day load table (ADR-0003),
response caching keyed by user + data version, query-plan review of calendar and due-items queries.

## Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| API exits "Refusing to start in production" | Placeholder/weak secret, insecure cookie, `*` origin | Set the variables named in the message |
| `migrate` fails, app never starts | DB unreachable or migration error | `docker compose logs migrate` |
| Signed out on every reload | Refresh cookie not stored (plain HTTP on a non-localhost host) | Serve over HTTPS |
| `403 ORIGIN_REJECTED` | Origin not in `LMS_ALLOWED_ORIGINS` | Add the exact scheme + host + port |
| `403 EMAIL_NOT_VERIFIED` | New account not confirmed | Use the link, or "Send a new confirmation link" on the sign-in page |
| `429 TOO_MANY_REQUESTS` | Rate limit or lockout | Wait for `Retry-After`; adjust `LMS_RATE_LIMIT_*` for large NATs |
| Notifications appear but emails don't | `LMS_EMAIL_PROVIDER=simulated`, worker down, or quiet hours | Check worker ping; deliveries show `deferred` during quiet hours |
| No live notification badge | WebSocket blocked by a proxy | Allow `Upgrade` on `/api/v1/ws` |
| "Insufficient data" for drift | < 30 predictions for that version | Expected early on |
| `OperationalError: too many clients` | Connection budget exceeded | Lower pool or add PgBouncer |
| Lost authenticator | 2FA enrolled | Another admin uses Users → "Reset 2FA" (reason required, audited) |
