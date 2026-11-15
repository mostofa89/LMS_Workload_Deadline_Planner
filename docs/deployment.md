# Deployment and operations guide

> **Status.** `docker-compose.yml` is validated (`docker compose config`), and its exact services and commands
> were run as native processes in production mode with all checks passing (`evidence/compose-smoke.txt`). The
> **images themselves were not built in the build environment** (Docker Hub is blocked there). The CI
> `compose` job builds and boots them; treat the first build on your infrastructure as a test.

## Topology (single host)

```text
Internet ──TLS──▶ proxy:8080 (Caddy) ──▶ web:3000 (Next.js standalone; proxies /api/* to api:8000)
worker (python -m app.worker) · migrate (one-shot)
db (PostgreSQL 16, also the job ledger) · volumes: pg_data, lms_files (uploads, reports, models)
```

Hardening in Compose: non-root images, read-only root filesystems with `tmpfs` for `/tmp`,
`no-new-privileges`, all capabilities dropped, only `web` publishes a port.

## First deployment

```bash
cp .env.example .env              # replace every placeholder; never commit .env
chmod 600 .env
docker compose up -d --build
docker compose ps                 # migrate exited(0); api healthy; worker, web, proxy up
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
| --- | --- |
| api | `docker compose up -d --scale api=N` behind Caddy (add a `reverse_proxy` upstream list). Stateless (sessions in the database), but rate limits are counted per process, so N processes allow N times the limit; enforce limits at the proxy if that matters |
| worker | Safe to run more than one: periodic jobs claim each period in `job_runs`, deliveries and training jobs are claimed with `SKIP LOCKED`. A second worker mainly helps when training would otherwise delay emails |

### Database connection budget

`total = (api + worker processes) × (LMS_DB_POOL_SIZE + LMS_DB_MAX_OVERFLOW) + headroom`
must stay below PostgreSQL `max_connections` (default 100). Defaults are 5 + 5. Beyond that, use PgBouncer in
transaction mode.

## Backup and restore (drilled)

```bash
DATABASE_URL=postgresql://USER:PASS@HOST:5432/lms ops/backup.sh /backups      # custom-format dump + sha256
createdb lms_restore
TARGET_URL=postgresql://USER:PASS@HOST:5432/lms_restore ops/restore.sh /backups/lms-<stamp>.dump
```

`restore.sh` verifies the checksum, restores, and prints the Alembic revision and key row counts. The last drill
(previous build) restored revision 0006 with identical counts (`evidence/backup-restore-drill.txt`); the
schema is now at 0012 and the drill was not repeated for the rebuild. Also back up the `lms_files`
volume (uploads, reports, **model artifacts**; a restored model version is refused unless its artifact's
SHA-256 matches). Recommended: nightly dumps kept 30 days, PITR (WAL archiving), quarterly restore drill.

## Monitoring

- `GET /health` liveness; `GET /ready` database check (503 when it fails).
- `GET /metrics` Prometheus text per process (`lms_http_requests_total`, `lms_http_request_seconds_sum`);
  restrict it at the proxy.
- Worker: `docker compose logs worker`; `docker compose exec worker python -m app.worker --once` runs one tick
  by hand. Alert when `job_runs` has no `deadline_reminders` row for more than 15 minutes, or on rows with
  `status = 'failed'`.
- Logs: JSON lines with `request_id` (returned as `X-Request-ID`); passwords, OTPs, tokens and Authorization
  headers are never logged.
- ML: Administration → ML models shows each task's active version, latest candidate and gate failures.
  Activate gate-passing candidates with `docker compose exec api python -m app.seed activate-models`.
- Suggested alerts: `/ready` non-200; 5xx > 1 %; p95 over target; failed deliveries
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
| --- | --- | --- |
| API exits "Refusing to start in production" | Placeholder/weak secret, insecure cookie, `*` origin | Set the variables named in the message |
| `migrate` fails, app never starts | DB unreachable or migration error | `docker compose logs migrate` |
| Signed out on every reload | Refresh cookie not stored (plain HTTP on a non-localhost host) | Serve over HTTPS |
| `403 ORIGIN_REJECTED` | Origin not in `LMS_ALLOWED_ORIGINS` | Add the exact scheme + host + port |
| `403 EMAIL_NOT_VERIFIED` | New account not confirmed | Use the link, or "Send a new confirmation link" on the sign-in page |
| `429 TOO_MANY_REQUESTS` | Rate limit or lockout | Wait for `Retry-After`; adjust `LMS_RATE_LIMIT_*` for large NATs |
| Notifications appear but emails don't | `LMS_EMAIL_PROVIDER=simulated`, worker down, or quiet hours | Check `docker compose logs worker`; deliveries show `deferred` during quiet hours |
| Cards say "rule fallback" | No active model version | Retrain, then `python -m app.seed activate-models` |
| `OperationalError: too many clients` | Connection budget exceeded | Lower pool or add PgBouncer |
| Lost authenticator | 2FA enrolled | Another admin uses Users → "Reset 2FA" (reason required, audited) |
