# DeadlineX faculty deployment

This setup is for a personal, noncommercial presentation with synthetic records. Keep real student data out. Use only free plans and stop if a provider asks for a paid upgrade or overages.

| Deployment record | Status |
| --- | --- |
| Vercel production address | Pending first deployment |
| Render service address | Pending first deployment |
| Render database creation and expiry dates | Pending creation. Copy the exact dates from Render, then set an export reminder a week before expiry. |
| Public probe | Append `/health` to the Render address. GET returns only process status. HEAD works for monitoring. |
| Database probe | Append `/api/ready` to the Render address. Check separately before presenting. |

## The site is online, but every registration key is refused

Each database has its own keys, and a new one has no institution, users or keys. Earlier versions of the README listed keys for a local demo database. They are public, so never add them to an online site.

These steps work for the Docker service and for the Blueprint:

1. In Render, open the API service → Environment. Check that `ENV` is `production` and that `DEMO_MODE` is `false` or not set.
2. Add `BOOTSTRAP_ADMIN_EMAIL` (your own address) and `BOOTSTRAP_ADMIN_PASSWORD` (at least 20 characters, 10 of them different). Save and deploy. This creates the institution "DeadlineX" and the first administrator, only if the database is empty. Anyone can then create a student account there without a key. To change this, or to allow it on a site that was set up earlier, sign in as the administrator, open **Administration** → **Configuration**, find **All settings** and use the switch `signup.student_key_required`.
3. For staff accounts, sign in on the website with that address and password. Open **Registration keys**, choose a role and press **Generate key**. Copy the key at once: it is shown one time. It works for 14 days, for as many sign-ups as the **Limit** box says (100 unless you change it). Use 1 for an administrator key.
4. Remove both settings from Render again.

New users must confirm their email address before they can sign in, so email has to work. Free Render services can't use SMTP. Choose one:

- **Resend:** set `RESEND_API_KEY` and `EMAIL_FROM`. Writing to anyone but yourself needs your own domain, as in step 1 of the setup below.
- **No email, only for a presentation with invented accounts:** set `REQUIRE_EMAIL_VERIFICATION` to `false`. Anyone can then sign up with an address that isn't theirs, and password reset emails don't arrive. Also set `MFA_EMAIL_OTP_ENABLED` to `false`, so that roles with two-step verification go straight to setting up an authenticator app.

## The institution exists, but it has no administrator

`python -m app.recover_admin` creates one administrator for an existing institution. It keeps all data: it only adds that account, its role and two audit entries. It refuses if the institution already has an administrator, even a disabled one, and it never changes an existing account. It asks for the password without showing it.

Have a new password ready, with at least 20 characters, 10 of them different, and an email address that has no account yet. Deploy the version with this command first. Then run it once:

**On a paid Render service:** open the backend service → **Shell** and run:

```bash
python -m app.recover_admin
```

**On a free Render service:** [free services have no Shell](https://render.com/docs/ssh), so run it on your own computer. In Render, open the database and copy its **External Database URL**. It contains the database password: don't send it to anyone or save it in a file. In a new macOS terminal (zsh):

```bash
cd ~/LMS_Workload_Deadline_Planner/backend
source ../.venv/bin/activate
export PGSSLMODE=require
read -rs "DATABASE_URL?Paste the External Database URL and press Enter: " && export DATABASE_URL
python -m app.recover_admin
unset DATABASE_URL PGSSLMODE
```

Check the first line it prints: `Database:` must show a name ending in `render.com`, not `localhost`. If it can't connect, allow your IP address in the database's access control settings and remove it again afterwards.

To verify:

1. The command ends with `Done. DeadlineX has an administrator.`
2. Sign in on the website with that email and password. The menu shows **Administration**.
3. In **Administration** → **Audit Logs**, find the entry "Administrator created on the server's command line".
4. Run the command again. It must say that the institution already has an administrator.

## Setup

1. In Resend Free, add a sending subdomain of your domain. Copy the DNS records Resend gives you into your DNS provider and wait for verification. Create a sending-only key restricted to that domain. Put it directly into Render. Use a sender address on the verified domain. [Resend domain guide](https://resend.com/docs/dashboard/domains/introduction)
2. Connect the repository in Render under New → Blueprint. Select main and the root render.yaml. Review the free Singapore web service and free internal PostgreSQL database. The API uses Python 3.14.7 (project minimum 3.12), a single Uvicorn process and both dependency files. No Redis service or worker is provisioned. [Blueprint reference](https://render.com/docs/blueprint-spec) and [Python version](https://render.com/docs/python-version)
3. Fill the prompted fields below. Use https://pending.invalid for both public addresses until the frontend exists. Use your own working email for the first administrator. Generate independent random passwords of 32 letters and digits in a password manager. Save them there before deploying. Never enter credentials into chat, code, screenshots or build logs.
4. For the administrator alone, enter an empty JSON object in the faculty field. For a faculty presentation, enter one JSON object with the role names below as quoted keys and a different generated password as each quoted value. Use commas between entries. Include all eleven. This creates privileged accounts including a superadministrator, so use only on a disposable database you control.
5. After the first successful start, remove all three first-run fields from Render and deploy again. Setup runs only on an empty installation. It never resets accounts or adds roles to existing users. PostgreSQL serializes migrations and setup under one transaction. Failure rolls back the transaction. Check field names and password uniqueness before retrying. Never run the development seeder in production.
6. Import the repository in Vercel Hobby as Next.js. Choose frontend/ as Root Directory, Node 26.x (project minimum 20) and the default npm build. Set the backend origin in Production to the Render HTTPS address with no trailing slash or path. Deploy, then copy the stable Vercel production origin into both public address fields on Render. Save and redeploy. Avoid preview URLs for authentication. [Node versions](https://vercel.com/docs/functions/runtimes/node-js/node-js-versions) and [Hobby eligibility](https://vercel.com/docs/plans/hobby)

The optional course has two overdue tasks, two nearby deadlines, an enrolled student, a linked parent and advisor, and a project board. Each username is the role key followed by `1@example.com`. The reserved addresses cannot receive recovery mail. Choose authenticator setup for roles requiring MFA and store recovery codes privately. Disable unused privileged accounts after the presentation.

```text
student  parent  advisor  instructor  teaching_assistant  coordinator
department_head  exam_controller  registrar  support  superadmin
```

## Variable inventory

| Where and when | Names only |
| --- | --- |
| Render required, supplied by platform or Blueprint | PORT, RENDER, PYTHON_VERSION, DATABASE_URL, ENV, DEMO_MODE, COOKIE_SECURE |
| Render generated independently at creation, keep stable | JWT_SECRET, ENCRYPTION_KEY, TOKEN_PEPPER |
| Render resource and chat settings supplied by Blueprint | OPENBLAS_NUM_THREADS, OMP_NUM_THREADS, CHAT_PROVIDER |
| Render required, both point to Vercel | PUBLIC_APP_URL, API_PUBLIC_URL |
| Render required for email, prompted during creation | RESEND_API_KEY, EMAIL_FROM |
| Render required on first start only | BOOTSTRAP_ADMIN_EMAIL, BOOTSTRAP_ADMIN_PASSWORD |
| Render optional samples, prompted at creation | FACULTY_PASSWORDS |
| Vercel required at build | BACKEND_ORIGIN |
| Leave unset for this deployment | COOKIE_DOMAIN, NEXT_PUBLIC_API_BASE_URL, NEXT_PUBLIC_FULL_LMS |
| Optional app and session controls | APP_NAME, JWT_AUDIENCE, JWT_ISSUER, PASSWORD_MIN_LENGTH, ACCESS_TOKEN_MINUTES, REFRESH_TOKEN_DAYS |
| Optional login controls | LOGIN_FREE_ATTEMPTS, LOGIN_MAX_DELAY_SECONDS, LOGIN_LOCKOUT_THRESHOLD, LOGIN_LOCKOUT_MINUTES, MFA_TOKEN_MINUTES, MFA_EMAIL_OTP_ENABLED, MFA_REQUIRED_ROLES, MFA_EXEMPT_ROLES |
| Optional verification and SSO controls | REQUIRE_EMAIL_VERIFICATION, EMAIL_VERIFICATION_HOURS, PASSWORD_RESET_MINUTES, SSO_SIGNUP_MINUTES |
| Only for real Google sign-in | GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET |
| Only for real Apple sign-in | APPLE_CLIENT_ID, APPLE_TEAM_ID, APPLE_KEY_ID, APPLE_PRIVATE_KEY |
| Optional storage and traffic controls | UPLOAD_DIR, MAX_UPLOAD_MB, MAX_REQUEST_MB, API_REQUESTS_PER_MINUTE, MODEL_DIR, RISK_MODEL_DIR |
| Optional external Ollama controls | CHAT_OLLAMA_URL, CHAT_MODEL, CHAT_TIMEOUT_SECONDS, CHAT_PER_MINUTE |
| SMTP elsewhere only, leave unset on Render | SMTP_HOST, SMTP_PORT, SMTP_USER, SMTP_PASSWORD, SMTP_STARTTLS |
| Local Compose only | POSTGRES_DB, POSTGRES_USER, POSTGRES_PASSWORD |

Render generates three independent 256-bit secrets. Keep the encryption key safe for encrypted data. The Blueprint sets production mode, disables demo sign-in and Ollama, and enables secure cookies. The existing admin MFA exemption remains in effect. Review it before any use beyond a presentation.

## Sign-in and redeployment

The browser calls /api/v1 on Vercel. Next.js forwards /api requests to Render. The refresh cookie is HttpOnly and scoped to /api/v1/auth. The readable CSRF cookie supplies the refresh and logout header. Both use Strict SameSite and stay on the frontend host. proxy.ts excludes the API and uses the CSRF cookie as a hint. The backend authorizes requests and allows credentialed CORS from the configured frontend. Production responses disable caching. [Vercel external rewrites](https://vercel.com/docs/routing/rewrites)

After an authorized push to main, check both deployment histories. For a retry use Render → Manual Deploy → Deploy latest commit and Vercel → Deployments → Redeploy. Rebuild Vercel whenever the backend origin changes. Verify the migrations succeeded and never restore bootstrap variables to change a password.

1. Warm the API with the public probe, then check database readiness. Sign in, reload a protected page, refresh the session and sign out. Verify sign-out blocks further access.
2. Check every role's home page and one denied action for a student. Check F1 login and F2 role permissions, F12 weekly workload, F13 a clash scan, F19 moving a card and F22 student and advisor risk views.
3. Verify no role buttons, GET /api/v1/auth/demo-mode disabled with no roles, POST /api/v1/auth/demo-token returning 404 for a student role, and simulated SSO start and callback returning 501. Use sanitized status codes and exception names only when sharing logs.

## Free plan limits and monitoring

- [Render Free](https://render.com/docs/free) sleeps after 15 idle minutes. Waking can take about a minute. The workspace shares 750 free instance hours per month. Monitor bandwidth and build usage. Free Postgres holds 1 GB, has no managed backups and expires **30 days after creation**. Export before expiry. Access stops at expiry and Render deletes the database after a further 14 days without an upgrade. A monitor cannot extend this deadline.
- In [UptimeRobot Free](https://uptimerobot.com/pricing/), add an HTTP(S) monitor for the final Render HTTPS address ending in /health. Select five minutes, leave the [default HEAD method](https://uptimerobot.com/knowledge-hub/monitoring/which-urls-should-you-monitor/), choose an alert contact and save. Verify a successful check. Monitoring consumes service hours and cannot guarantee uptime or run scheduled jobs.
- Free Render blocks SMTP ports 25, 465 and 587. [Resend HTTPS](https://resend.com/docs/api-reference/emails/send-email) has a four-second network timeout per operation. Errors return a delivery failure without SMTP retry. Verification and reset links require working delivery. [Free quota](https://resend.com/docs/knowledge-base/resend-sending-limits) covers 100 emails daily and 3,000 monthly.
- No free worker runs here. Queued deliveries, scheduled assessments, interrupted report recovery and model training wait. Five-minute reminders and announcements, hourly escalations, daily clash checks, digests, retention cleanup, nightly term scans and weekly advisor risk reviews do not run automatically. Use the signed-in manual clash scan for the presentation. A future option is one trusted always-on machine running `python -m app.worker` from backend/ with the same release and secure settings. This requires separately approved TLS access restricted to that machine's IP and shared storage for files. The database currently blocks external access. Never expose a public job endpoint.
- Render disk files disappear on sleep, restart or deploy. Submission uploads, evidence, generated report files and locally trained models can vanish while metadata remains. Board attachments live in PostgreSQL. The bundled risk_policy.ubj and workload_policy.ubj return with each build. Predictions can fall back to rules. Memory is limited, so avoid concurrent heavy training and load tests. No local Ollama server is available.
